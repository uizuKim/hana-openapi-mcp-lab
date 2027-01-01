//! 신용·대차 잔고 비교
//!
//! @source https://developers.hanaw.com/apis/domestic-stock/credit/get-credit-balance-daily  getDomesticStockCreditBalanceDaily  (2026-12-28)
//! @field credit_balances[].settlement_date (string)
//! @official 결제일자(`YYYYMMDD`).
//! @field credit_balances[].margin_loan_balance_quantity (string)
//! @official 신용융자 잔고 수량(주).
//! @source https://developers.hanaw.com/apis/domestic-stock/credit/get-securities-lending-daily  getDomesticStockSecuritiesLendingDaily  (2026-12-28)
//! @field securities_lending[].date (string)
//! @official 일자(`YYYYMMDD`).
//! @field securities_lending[].balance_quantity (string)
//! @official 대차 잔고 수량(주).
//! @rule 최근 N개 관측값으로 신용융자 잔고와 대차 잔고의 변화량을 각각 계산하고, 두 잔고가 서로 반대로 움직였는지 확인합니다.
//! @edge 신용은 결제일, 대차는 집계일을 표시합니다. 대차 잔고를 공매도 수량으로 간주하지 않습니다.
use super::{json, Quotes, R, V};
use chrono::{DateTime, FixedOffset};

use std::collections::BTreeMap;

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
fn integer(v: &V) -> R<i64> {
    let s = v.as_str().ok_or("invalid_number")?;
    let digits = s.strip_prefix(['+', '-']).unwrap_or(s);
    if digits.len() > 15 || !digits.bytes().all(|b| b.is_ascii_digit()) {
        return Err("invalid_number");
    }
    s.parse().map_err(|_| "invalid_number")
}

pub fn collect(opts: &V, api: &mut Quotes, now: DateTime<FixedOffset>) -> R<V> {
    let n = opts["observations"].as_u64().unwrap() as usize;
    let end = now.format("%Y%m%d").to_string();
    let common = opts["date_mode"] == "common";
    let limit = if common { 200 } else { n };
    let start = (now - chrono::Duration::days(if common { 365 } else { n as i64 * 2 + 10 }))
        .format("%Y%m%d")
        .to_string();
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
            let credit = api.rows("credit", json!({"symbol":sym}), "credit_balances", limit)?;
            let lending = api.rows(
                "lending",
                json!({"symbol":sym,"start_date":start,"end_date":end}),
                "securities_lending",
                limit,
            )?;
            Ok(json!({"credit":credit,"lending":lending}))
        };
        out[sym] = one().unwrap_or_else(|e| json!({"error":e}));
    }
    Ok(out)
}

fn index<'a>(rows: &'a V, day: &str, field: &str) -> R<BTreeMap<&'a str, i64>> {
    let mut m = BTreeMap::new();
    for r in rows.as_array().ok_or("invalid_data")? {
        let k = date_key(r[day].as_str().ok_or("invalid_date")?)?;
        let amount = integer(&r[field])?;
        if amount < 0 {
            return Err("invalid_number");
        }
        if m.insert(k, amount).is_some() {
            return Err("duplicate_date");
        }
    }
    Ok(m)
}
fn change(m: &BTreeMap<&str, i64>, n: usize) -> R<V> {
    if m.len() < n {
        return Err("short_history");
    }
    let (start, a) = m.iter().nth(m.len() - n).unwrap();
    let (end, b) = m.last_key_value().unwrap();
    Ok(json!({"start":start,"end":end,"delta_shares":b-a}))
}
fn one(o: &V, item: &V) -> R<V> {
    let n = o["observations"].as_u64().unwrap() as usize;
    let mut credit = index(
        &item["credit"],
        "settlement_date",
        "margin_loan_balance_quantity",
    )?;
    let mut lending = index(&item["lending"], "date", "balance_quantity")?;
    // @rule 공통 날짜를 고르면 두 계열이 같은 시작일과 종료일을 쓰도록 먼저 날짜를 맞춘다.
    if o["date_mode"] == "common" {
        credit.retain(|k, _| lending.contains_key(k));
        lending.retain(|k, _| credit.contains_key(k));
    }
    let a = change(&credit, n)?;
    let b = change(&lending, n)?;
    let opposite = a["delta_shares"].as_i64().unwrap().signum()
        * b["delta_shares"].as_i64().unwrap().signum()
        < 0;
    Ok(json!({"date_mode":o["date_mode"],"credit":a,"lending":b,"opposite":opposite}))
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

    Ok(json!({"rows":rows,"excluded":excluded}))
}
