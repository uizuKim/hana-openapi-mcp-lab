//! 옵션 콜·풋 비교
//!
//! @source https://developers.hanaw.com/apis/domestic-derivatives/quotes/get-option-chain  getDomesticDerivativeOptionChain  (2026-12-28)
//! @field options[].strike_price (string)
//! @official 행사가(포인트 또는 원).
//! @field options[].atm_code (string)
//! @official ATM 구분 코드.
//! @field options[].implied_volatility (string)
//! @official 내재변동성.
//! @rule 같은 상품·월물의 콜과 풋을 행사가로 짝지어 등가격 주변의 내재변동성과 미결제약정을 비교합니다.
//! @edge 한쪽만 있는 행사가도 남깁니다. 등가격이 불명확하거나 행사가가 중복되면 계산을 중단합니다.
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

pub fn collect(o: &V, api: &mut Quotes, _now: DateTime<FixedOffset>) -> R<V> {
    let mut out = json!({});
    for side in ["CALL", "PUT"] {
        out[side]=api.rows("chain",json!({"exchange":o["exchange"],"contract_month_index":o["month"].to_string(),"sort_by":"STRIKE_PRICE_ASC","option_right":side}),"options",0)?;
    }
    Ok(out)
}
pub fn analyze(o: &V, data: &V) -> R<V> {
    let mut strikes = std::collections::BTreeMap::new();
    let mut atm = std::collections::BTreeSet::new();
    for (tag, side) in [("CALL", "call"), ("PUT", "put")] {
        for r in data[tag].as_array().ok_or("invalid_data")? {
            if r["atm_code"] == "FUTURES" {
                continue;
            }
            if !matches!(r["atm_code"].as_str(), Some("ATM" | "ITM" | "OTM"))
                || r["symbol"].as_str().is_none_or(str::is_empty)
            {
                return Err("invalid_data");
            }
            let x = decimal(&r["strike_price"])? * 100.;
            let p = x.round() as i64;
            if p <= 0 || (x - p as f64).abs() > 1e-6 {
                return Err("invalid_number");
            }
            if r["atm_code"] == "ATM" {
                atm.insert(p);
            }
            let pair = strikes
                .entry(p)
                .or_insert_with(|| json!({"strike":p as f64/100.0,"call":null,"put":null}));
            if !pair[side].is_null() {
                return Err("invalid_data");
            }
            pair[side] = json!({"symbol":r.get("symbol").ok_or("invalid_data")?,"iv":decimal(&r["implied_volatility"])?,"oi":integer(&r["open_interest_quantity"])?});
        }
    }
    if atm.len() != 1 {
        return Err("incomplete_session");
    }
    let middle = *atm.first().unwrap();
    let i = strikes.keys().position(|v| *v == middle).unwrap();
    let radius = o["radius"].as_u64().unwrap() as usize;
    let start = i.saturating_sub(radius);
    let pairs: Vec<_> = strikes
        .into_values()
        .skip(start)
        .take(i + radius + 1 - start)
        .collect();
    Ok(json!({"exchange":o["exchange"],"month":o["month"],"atm":middle as f64/100.0,"pairs":pairs}))
}
