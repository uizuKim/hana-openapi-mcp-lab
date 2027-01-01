//! 수급·주가 교차 검색
//!
//! @source https://developers.hanaw.com/apis/domestic-stock/investor-flows/get-investor-flow  getDomesticStockInvestorFlow  (2026-12-28)
//! @field investor_flows[].foreign_net_buy_quantity (string)
//! @official 외국인계 순매수 수량(주).
//! @field investor_flows[].institution_net_buy_quantity (string)
//! @official 기관계 순매수 수량(주).
//! @source https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-daily  getDomesticStockCandleDaily  (2026-12-28)
//! @field candles[].close_price (string)
//! @official 종가(원).
//! @rule 최근 N거래일 동안 외국인계와 기관계가 각각 순매수했는데도 수정 종가가 기간 직전보다 낮아진 종목을 찾습니다.
//! @edge 외국인계에 기타 외국인을 다시 더하지 않습니다. 날짜가 빠지거나 숫자에 부호가 두 번 붙으면 해당 종목은 판정을 보류합니다.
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
    let days = opts["days"].as_u64().unwrap() as usize;
    let mut out = json!({});
    for v in opts["symbols"].as_array().unwrap() {
        let s = v.as_str().unwrap();
        if out.get(s).is_some() {
            continue;
        }
        let mut one = || -> R<V> {
            if s.len() != 6 || !s.bytes().all(|b| b.is_ascii_alphanumeric()) {
                return Err("invalid_symbol");
            }
            let daily=api.rows("daily",json!({"symbol":s,"exchange":opts["exchange"],"base_date":end,"price_adjustment_type":"ADJUSTED"}),"candles",days+1)?;
            let flows = api.rows(
                "flows",
                json!({"symbol":s,"exchange":opts["exchange"],"end_date":end}),
                "investor_flows",
                days,
            )?;
            Ok(json!({"daily":daily,"flows":flows}))
        };
        out[s] = one().unwrap_or_else(|e| json!({"error":e}));
    }
    Ok(out)
}

fn evaluate(item: &V, days: usize, cutoff: &str) -> R<(&'static str, V)> {
    if let Some(err) = item.get("error") {
        // @edge 지정한 오류 식별자만 내보내고 원문은 반환하지 않는다.
        let reason = err
            .as_str()
            .filter(|&e| {
                matches!(
                    e,
                    "invalid_number"
                        | "short_history"
                        | "invalid_date"
                        | "duplicate_date"
                        | "invalid_symbol"
                        | "http_400"
                        | "http_401"
                        | "http_403"
                        | "http_404"
                        | "http_429"
                        | "transport_error"
                        | "invalid_response"
                        | "cursor_cycle"
                        | "missing_rows"
                        | "page_limit"
                )
            })
            .unwrap_or("invalid_data");
        return Ok(("excluded", json!({"reason":reason})));
    }
    let prices = by_date(&item["daily"], cutoff)?;
    if prices.len() <= days {
        return Err("short_history");
    }
    let dates: Vec<_> = prices
        .keys()
        .skip(prices.len() - days - 1)
        .copied()
        .collect();
    let flows = by_date(&item["flows"], cutoff)?;
    let missing: Vec<_> = dates[1..]
        .iter()
        .filter(|d| !flows.contains_key(**d))
        .collect();
    if !missing.is_empty() {
        return Ok((
            "excluded",
            json!({"reason":"missing_flows","dates":missing}),
        ));
    }
    let before = number(&prices[dates[0]]["close_price"])?;
    let after = number(&prices[dates[days]]["close_price"])?;
    if before <= 0 || after <= 0 {
        return Err("invalid_number");
    }
    let (mut foreign, mut inst) = (0i64, 0i64);
    for day in &dates[1..] {
        foreign += number(&flows[day]["foreign_net_buy_quantity"])?;
        inst += number(&flows[day]["institution_net_buy_quantity"])?;
    }
    let group = if foreign > 0 && inst > 0 && after < before {
        "matches"
    } else {
        "other"
    };
    let pct = (((after - before) as f64 * 100. / before as f64) * 1e6).round_ties_even() / 1e6;
    Ok((
        group,
        json!({"start":dates[1],"end":dates[days],"baseline":dates[0],"foreign_shares":foreign,
                    "institution_shares":inst,"return_pct":pct}),
    ))
}
pub fn analyze(opts: &V, data: &V) -> R<V> {
    let cutoff = opts["as_of"].as_str().unwrap();
    if cutoff != "AUTO" {
        date_key(cutoff)?;
    }
    let mut out = json!({"exchange":opts["exchange"],"price_basis":"ADJUSTED","days":opts["days"],"matches":[],"other":[],"excluded":[]});
    let mut seen = std::collections::HashSet::new();
    for sym in opts["symbols"].as_array().unwrap() {
        let s = sym.as_str().unwrap();
        if !seen.insert(s) {
            continue;
        }
        let (group, mut item) = evaluate(&data[s], opts["days"].as_u64().unwrap() as usize, cutoff)
            .unwrap_or_else(|e| ("excluded", json!({"reason":e})));
        item["symbol"] = sym.clone();
        out[group].as_array_mut().unwrap().push(item)
    }
    Ok(out)
}
