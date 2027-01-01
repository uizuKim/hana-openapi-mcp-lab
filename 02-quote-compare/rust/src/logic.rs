//! 여러 종목의 시세 시각 비교
//!
//! @source https://developers.hanaw.com/apis/domestic-stock/quotes/get-quote-full  getDomesticStockQuoteFull  (2026-12-28)
//! @field quote.time (string)
//! @official 시각(`HHMMSS`).
//! @field quote.is_intraday_traded (string)
//! @official 장중 체결 생성 여부.
//! @field quote.accumulated_trade_amount (string)
//! @official 누적거래대금(원).
//! @rule 같은 시장에서 가장 최근 시세를 기준으로, 시각 차이가 허용 범위를 넘는 종목을 표시합니다.
//! @edge 당일 체결이 없거나 조회에 실패한 종목은 비교에서 뺍니다. 시각 차이만으로 서버가 얼마나 지연됐는지는 알 수 없습니다.
use super::{json, Quotes, R, V};
use chrono::{DateTime, FixedOffset};
fn integer(v: &V) -> R<i64> {
    let s = v.as_str().ok_or("invalid_number")?;
    let digits = s.strip_prefix(['+', '-']).unwrap_or(s);
    if digits.len() > 15 || !digits.bytes().all(|b| b.is_ascii_digit()) {
        return Err("invalid_number");
    }
    s.parse().map_err(|_| "invalid_number")
}
fn decimal(v: &V) -> R<f64> {
    let s = v.as_str().ok_or("invalid_number")?;
    let digits = s.strip_prefix(['+', '-']).unwrap_or(s);
    if s.len() > 22
        || digits.split('.').count() > 2
        || digits
            .split('.')
            .any(|x| x.is_empty() || !x.bytes().all(|b| b.is_ascii_digit()))
    {
        return Err("invalid_number");
    }
    s.parse().map_err(|_| "invalid_number")
}

pub fn collect(opts: &V, api: &mut Quotes, _now: DateTime<FixedOffset>) -> R<V> {
    let mut out = json!({});
    for v in opts["symbols"].as_array().unwrap() {
        let sym = v.as_str().unwrap();
        if out.get(sym).is_some() {
            continue;
        }
        let mut one = || -> R<V> {
            if sym.len() != 6 || !sym.bytes().all(|b| b.is_ascii_alphanumeric()) {
                return Err("invalid_symbol");
            }
            api.post("quote", &json!({"symbol":sym,"exchange":opts["exchange"]}))
        };
        out[sym] = one().unwrap_or_else(|e| json!({"error":e}));
    }
    Ok(out)
}

fn one(_opts: &V, item: &V) -> R<V> {
    let q = &item["quote"];
    match q["is_intraday_traded"].as_str() {
        Some("N") => return Err("no_trades"),
        Some("Y") => (),
        _ => return Err("invalid_data"),
    }
    let val = format!(
        "{}{}",
        q["date"].as_str().ok_or("invalid_time")?,
        q["time"].as_str().ok_or("invalid_time")?
    );
    if val.len() != 14
        || q["date"].as_str().is_none_or(|s| s.len() != 8)
        || !val.bytes().all(|b| b.is_ascii_digit())
        || val.starts_with("0000")
        || &val[12..] == "60"
    {
        return Err("invalid_time");
    }
    let dt =
        chrono::NaiveDateTime::parse_from_str(&val, "%Y%m%d%H%M%S").map_err(|_| "invalid_time")?;
    Ok(
        json!({"as_of_kst":val,"_time":dt.and_utc().timestamp(),"price_krw":integer(&q["current_price"])?,"change_pct":decimal(&q["change_rate"])?,"turnover_krw":integer(&q["accumulated_trade_amount"])?}),
    )
}
pub fn analyze(opts: &V, data: &V) -> R<V> {
    let mut rows = Vec::new();
    let mut excluded = Vec::new();
    let mut seen = std::collections::HashSet::new();
    for sym in opts["symbols"].as_array().unwrap() {
        let key = sym.as_str().unwrap();
        if !seen.insert(key) {
            continue;
        }
        let item = &data[key];
        let r = if item.get("error").is_some() || !item.is_object() {
            // @edge 지정한 오류 식별자만 내보내고 원문은 반환하지 않는다.
            Err(match item["error"].as_str() {
                Some("invalid_symbol") => "invalid_symbol",
                Some("http_400") => "http_400",
                Some("http_401") => "http_401",
                Some("http_403") => "http_403",
                Some("http_404") => "http_404",
                Some("http_429") => "http_429",
                Some("transport_error") => "transport_error",
                Some("invalid_response") => "invalid_response",
                Some("cursor_cycle") => "cursor_cycle",
                Some("missing_rows") => "missing_rows",
                Some("page_limit") => "page_limit",
                _ => "unavailable",
            })
        } else if item["quote"].get("symbol").is_some_and(|v| v != sym) {
            Err("inconsistent_symbol")
        } else {
            one(opts, item)
        };
        match r {
            Ok(mut row) => {
                row["symbol"] = sym.clone();
                rows.push(row);
            }
            Err(reason) => excluded.push(json!({"symbol":sym,"reason":reason})),
        }
    }

    let latest = rows
        .iter()
        .max_by_key(|v| v["_time"].as_i64())
        .cloned()
        .unwrap_or(V::Null);
    for row in &mut rows {
        let lag = latest["_time"].as_i64().unwrap() - row["_time"].as_i64().unwrap();
        row.as_object_mut().unwrap().remove("_time");
        row["lag_seconds"] = json!(lag);
        row["stale"] = json!(lag > opts["tolerance"].as_i64().unwrap());
    }
    Ok(
        json!({"exchange":opts["exchange"],"latest_kst":latest["as_of_kst"],"rows":rows,"excluded":excluded}),
    )
}
