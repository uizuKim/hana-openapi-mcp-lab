//! 연속조회 검사
//!
//! @source https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-daily  getDomesticStockCandleDaily  (2026-12-28)
//! @field next_cursor (string)
//! @official 다음 페이지 요청 키.
//! @field candles[].close_price (string)
//! @official 종가(원).
//! @source https://developers.hanaw.com/apis/rest-api-guide    (2026-12-28)
//! @rule 일봉을 여러 페이지로 받을 때 조회 키가 끊기거나 반복되는지 확인합니다. 날짜 순서와 중복, 같은 날짜의 값 차이도 검사합니다.
//! @edge 응답에 조회 키가 남아 있으면 미완료로 표시합니다. 빈 날짜만으로 거래일 누락을 단정하지 않습니다.
use super::{json, Quotes, R, V};
use chrono::{DateTime, FixedOffset};

fn date_key(x: &str) -> R<&str> {
    if x.len() != 8
        || !x.bytes().all(|b| b.is_ascii_digit())
        || x.starts_with("0000")
        || chrono::NaiveDate::parse_from_str(x, "%Y%m%d").is_err()
    {
        return Err("invalid_date");
    }
    Ok(x)
}
fn cutoff_date(opts: &V, now: DateTime<FixedOffset>) -> R<String> {
    let latest = (now.date_naive() - chrono::Duration::days(1))
        .format("%Y%m%d")
        .to_string();
    let user = opts["as_of"].as_str().unwrap();
    if user == "AUTO" {
        Ok(latest)
    } else {
        Ok(date_key(user)?.min(latest.as_str()).to_string())
    }
}
pub fn collect(o: &V, api: &mut Quotes, now: DateTime<FixedOffset>) -> R<V> {
    let end = cutoff_date(o, now)?;
    let mut seen = std::collections::HashSet::new();
    let mut pages = Vec::new();
    let mut cursor = String::new();
    for _ in 0..o["pages"].as_u64().unwrap() {
        // @rule 첫 요청은 조회 키를 생략하고 이후에는 직전 응답의 키를 그대로 쓴다.
        let mut body = json!({"symbol":o["symbol"],"exchange":"KRX","base_date":end});
        if !cursor.is_empty() {
            body["cursor"] = json!(cursor)
        }
        let p = api.post("daily", &body)?;
        if !p["next_cursor"].is_null() && !p["next_cursor"].is_string() {
            return Err("invalid_response");
        }
        pages.push(json!({"cursor":cursor,"next_cursor":p["next_cursor"],"candles":p.get("candles").ok_or("missing_rows")?}));
        cursor = p["next_cursor"].as_str().unwrap_or("").to_string();
        if cursor.is_empty() || !seen.insert(cursor.clone()) {
            break;
        }
    }
    Ok(json!({"pages":pages}))
}
const FIELDS: [&str; 8] = [
    "open_price",
    "high_price",
    "low_price",
    "close_price",
    "accumulated_volume",
    "accumulated_trade_amount",
    "change_direction",
    "ex_rights_type",
];
pub fn analyze(_o: &V, d: &V) -> R<V> {
    let mut seen: std::collections::HashMap<&str, (usize, &V)> = std::collections::HashMap::new();
    let mut changes = vec![];
    let mut requested = std::collections::HashSet::new();
    let (mut cycles, mut broken, mut duplicates, mut conflicts, mut order) =
        (Vec::new(), Vec::new(), Vec::new(), Vec::new(), Vec::new());
    let (mut last, mut expected, mut count, mut stop) = ("", "", 0, "empty");
    for (i, page) in d["pages"]
        .as_array()
        .ok_or("invalid_data")?
        .iter()
        .enumerate()
    {
        if ["cursor", "next_cursor"]
            .iter()
            .any(|k| !page[*k].is_null() && !page[*k].is_string())
        {
            return Err("invalid_data");
        }
        let cursor = page["cursor"].as_str().unwrap_or("");
        let next = page["next_cursor"].as_str().unwrap_or("");
        if cursor != expected || (i > 0 && expected.is_empty()) {
            broken.push(i + 1)
        }
        requested.insert(cursor);
        for row in page["candles"].as_array().ok_or("invalid_data")? {
            let day = date_key(row["date"].as_str().ok_or("invalid_date")?)?;
            count += 1;
            if day > last && !last.is_empty() {
                order.push(day)
            }
            if let Some((first, old)) = seen.get(day) {
                if *old == row {
                    duplicates.push(day)
                } else {
                    conflicts.push(day);
                    let mut fields = json!({});
                    for k in FIELDS {
                        if old[k] != row[k] {
                            fields[k] = json!({"first":old[k],"later":row[k]})
                        }
                    }
                    changes.push(
                        json!({"date":day,"first_page":first,"later_page":i+1,"fields":fields}),
                    );
                }
            } else {
                seen.insert(day, (i + 1, row));
            }
            last = day;
        }
        expected = next;
        stop = if next.is_empty() { "end" } else { "more" };
        if !next.is_empty() && requested.contains(next) {
            cycles.push(i + 1);
            stop = "cycle";
            break;
        }
    }
    Ok(
        json!({"changes":changes,"cycles":cycles,"broken_links":broken,"duplicates":duplicates,"conflicts":conflicts,"out_of_order":order,"stop":stop,"rows":count,"unique_dates":seen.len()}),
    )
}
