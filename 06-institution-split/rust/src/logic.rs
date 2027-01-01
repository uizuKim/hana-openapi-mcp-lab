//! 기관별 매매 비교
//!
//! @source https://developers.hanaw.com/apis/domestic-stock/investor-flows/get-investor-flow  getDomesticStockInvestorFlow  (2026-12-28)
//! @field investor_flows[].pension_fund_net_buy_quantity (string)
//! @official 연기금 순매수 수량(주).
//! @field investor_flows[].financial_investment_net_buy_quantity (string)
//! @official 금융투자 순매수 수량(주).
//! @rule 기관계가 순매수한 날에 연기금과 금융투자도 함께 샀는지 확인합니다. 한쪽이라도 순매도한 날짜를 따로 표시합니다.
//! @edge 기관계 합계에 세부 주체의 매매량을 다시 더하지 않습니다. 0은 매수와 매도 어느 쪽에도 넣지 않습니다.
use super::{json, Quotes, R, V};
use chrono::{DateTime, FixedOffset};

use std::collections::BTreeMap;

pub(super) fn date_key(x: &str) -> R<&str> {
    if x.len() != 8
        || !x.bytes().all(|b| b.is_ascii_digit())
        || x.starts_with("0000")
        || chrono::NaiveDate::parse_from_str(x, "%Y%m%d").is_err()
    {
        return Err("invalid_date");
    }
    Ok(x)
}
fn by_date<'a>(rows: &'a V, cutoff: &str) -> R<BTreeMap<&'a str, &'a V>> {
    let mut out = BTreeMap::new();
    for row in rows.as_array().ok_or("invalid_data")? {
        let key = date_key(row["date"].as_str().ok_or("invalid_date")?)?;
        if cutoff != "AUTO" && key > cutoff {
            continue;
        }
        if out.insert(key, row).is_some() {
            return Err("duplicate_date");
        }
    }
    Ok(out)
}

fn number(v: &V) -> R<i64> {
    let s = v.as_str().ok_or("invalid_number")?;
    let digits = s.strip_prefix(['+', '-']).unwrap_or(s);
    if digits.len() > 15 || !digits.bytes().all(|b| b.is_ascii_digit()) {
        return Err("invalid_number");
    }
    s.parse().map_err(|_| "invalid_number")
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
pub fn collect(opts: &V, api: &mut Quotes, now: DateTime<FixedOffset>) -> R<V> {
    let end = cutoff_date(opts, now)?;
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
            let flows = api.rows(
                "flows",
                json!({"symbol":sym,"exchange":opts["exchange"],"end_date":end}),
                "investor_flows",
                opts["days"].as_u64().unwrap() as usize,
            )?;
            Ok(json!({"flows":flows}))
        };
        out[sym] = one().unwrap_or_else(|e| json!({"error":e}));
    }
    Ok(out)
}

fn one(o: &V, item: &V) -> R<V> {
    let m = by_date(&item["flows"], o["as_of"].as_str().unwrap())?;
    let days = o["days"].as_u64().unwrap() as usize;
    if m.len() < days {
        return Err("short_history");
    }
    let keys: Vec<_> = m.keys().copied().skip(m.len() - days).collect();
    let (mut count, mut both, mut diff) = (0, 0, Vec::new());
    for d in &keys {
        let row = m[d];
        let total = number(&row["institution_net_buy_quantity"])?;
        let pension = number(&row["pension_fund_net_buy_quantity"])?;
        let inv = number(&row["financial_investment_net_buy_quantity"])?;
        if total <= 0 {
            continue;
        }
        count += 1;
        if pension.min(inv) > 0 {
            both += 1
        }
        if pension.min(inv) < 0 {
            diff.push(json!({"date":d,"total":total,"pension":pension,"financial":inv}))
        }
    }
    Ok(
        json!({"start":keys[0],"end":keys[days-1],"institution_buy_days":count,"both_buy_days":both,"divergence":diff}),
    )
}
pub fn analyze(opts: &V, data: &V) -> R<V> {
    if opts["as_of"] != "AUTO" {
        date_key(opts["as_of"].as_str().unwrap())?;
    }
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

    Ok(json!({"exchange":opts["exchange"],"rows":rows,"excluded":excluded}))
}
