//! 해외선물 만기 조회
//!
//! @source https://developers.hanaw.com/apis/overseas-derivatives/products/get-symbol-by-exchange  getOverseasDerivativeSymbolByExchange  (2026-12-28)
//! @field symbols[].standard_symbol (string)
//! @official 표준종목코드(시세용 코드, 만기 연도 한 자리).
//! @source https://developers.hanaw.com/apis/overseas-derivatives/products/get-contract  getOverseasDerivativeContract  (2026-12-28)
//! @field contract.last_trading_date (string)
//! @official 최종거래일(`YYYYMMDD`).
//! @field contract.tick_value (string)
//! @official 틱 가치(`currency` 기준).
//! @field contract.start_time_2 (string)
//! @official 거래 시작 시각(`HHMMSS`, KST).
//! @rule CME 선물 목록의 시세용 표준종목코드로 거래조건을 찾아 최종거래일과 한국 거래시간, 틱 가치를 표시합니다.
//! @edge 주문용 코드에서 시세용 코드를 추정하지 않습니다. 목록 앞에서부터 정해진 수만큼 뽑은 후보만 만기순으로 정렬합니다.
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
fn seconds(v: &V) -> R<i64> {
    let s = v.as_str().ok_or("invalid_time")?;
    if s.len() != 6 || !s.bytes().all(|c| c.is_ascii_digit()) {
        return Err("invalid_time");
    }
    let t = s.parse::<i64>().map_err(|_| "invalid_time")?;
    let (h, m, z) = (t / 10000, t / 100 % 100, t % 100);
    if h > 23 || m > 59 || z > 59 {
        return Err("invalid_time");
    }
    Ok(h * 3600 + m * 60 + z)
}
fn integer(v: &V) -> R<i64> {
    let s = v.as_str().ok_or("invalid_number")?;
    let digits = s.strip_prefix(['+', '-']).unwrap_or(s);
    if digits.len() > 15 || !digits.bytes().all(|b| b.is_ascii_digit()) {
        return Err("invalid_number");
    }
    s.parse().map_err(|_| "invalid_number")
}

fn candidates<'a>(o: &V, rows: &'a V) -> R<Vec<&'a str>> {
    let prefix = o["prefix"].as_str().unwrap().to_uppercase();
    let mut seen = std::collections::HashSet::new();
    Ok(rows
        .as_array()
        .ok_or("invalid_data")?
        .iter()
        .filter_map(|r| r["standard_symbol"].as_str())
        .filter(|s| !s.is_empty() && (prefix == "*" || s.starts_with(&prefix)) && seen.insert(*s))
        .collect())
}
pub fn collect(o: &V, api: &mut Quotes, _now: DateTime<FixedOffset>) -> R<V> {
    let symbols = api.rows(
        "symbols",
        json!({"exchange":"FUTURES","product_group":"CME"}),
        "symbols",
        0,
    )?;
    let mut contracts = json!({});
    for code in candidates(o, &symbols)?
        .into_iter()
        .take(o["limit"].as_u64().unwrap() as usize)
    {
        if let Ok(v) = api.post("contract", &json!({"exchange":"FUTURES","symbol":code})) {
            if v["contract"].is_object() {
                contracts[code] = v["contract"].clone()
            }
        }
    }
    Ok(json!({"symbols":symbols,"contracts":contracts}))
}
pub fn analyze(o: &V, d: &V) -> R<V> {
    if !d["contracts"].is_object() {
        return Err("invalid_data");
    }
    let names = candidates(o, &d["symbols"])?;
    let n = o["limit"].as_u64().unwrap() as usize;
    let (mut records, mut missing) = (Vec::new(), Vec::new());
    for s in names.iter().take(n) {
        let c = &d["contracts"][*s];
        if c.as_object().is_none_or(|obj| obj.is_empty()) {
            missing.push(s);
            continue;
        }
        if ["currency", "tick_value"]
            .iter()
            .any(|k| c[*k].as_str().is_none_or(str::is_empty))
        {
            return Err("invalid_data");
        }
        let start = &c["start_time_2"];
        let end = &c["end_time_2"];
        records.push(json!({"standard_symbol":s,"last_trading_date":date_key(c["last_trading_date"].as_str().ok_or("invalid_date")?)?,"start_kst":start,"end_kst":end,"overnight":seconds(end)?<seconds(start)?,"tick_value":c["tick_value"],"currency":c["currency"],"days_left":integer(&c["remaining_days"])?}));
    }
    records.sort_by(|a, b| {
        a["last_trading_date"]
            .as_str()
            .cmp(&b["last_trading_date"].as_str())
            .then_with(|| {
                a["standard_symbol"]
                    .as_str()
                    .cmp(&b["standard_symbol"].as_str())
            })
    });
    Ok(json!({"contracts":records,"missing":missing,"omitted":names.len().saturating_sub(n)}))
}
