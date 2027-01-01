//! AI 답변 검산
//!
//! @source https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-daily  getDomesticStockCandleDaily  (2026-12-28)
//! @field candles[].date (string)
//! @official 일자(`YYYYMMDD`).
//! @field candles[].close_price (string)
//! @official 종가(원).
//! @rule 최근 N거래일 연속으로 주가가 올랐다는 주장을 KRX 수정 종가 N+1개로 검산합니다.
//! @edge 보합과 하락은 반례로 표시합니다. 종가가 부족하면 판정을 보류합니다.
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
pub fn collect(o: &V, api: &mut Quotes, now: DateTime<FixedOffset>) -> R<V> {
    let rows=api.rows("daily",json!({"symbol":o["symbol"],"base_date":cutoff_date(o,now)?,"exchange":"KRX","price_adjustment_type":"ADJUSTED"}),"candles",o["days"].as_u64().unwrap() as usize+1)?;
    Ok(json!({"daily":rows}))
}
pub fn analyze(o: &V, d: &V) -> R<V> {
    let cutoff = o["as_of"].as_str().unwrap();
    if cutoff != "AUTO" {
        date_key(cutoff)?;
    }
    let m = by_date(&d["daily"], cutoff)?;
    let n = o["days"].as_u64().unwrap() as usize;
    let dates: Vec<_> = m
        .keys()
        .copied()
        .skip(m.len().saturating_sub(n + 1))
        .collect();
    let mut out = json!({"symbol":o["symbol"],"days":n,"observations":dates.len(),"verdict":"insufficient","counterexamples":[]});
    if dates.len() <= n {
        return Ok(out);
    }
    let mut bad = Vec::new();
    for pair in dates.windows(2) {
        let a = number(&m[pair[0]]["close_price"])?;
        let b = number(&m[pair[1]]["close_price"])?;
        if a <= 0 || b <= 0 {
            return Err("invalid_number");
        }
        if b <= a {
            bad.push(
                json!({"date":pair[1],"previous":a,"close":b,"kind":if a==b{"flat"}else{"down"}}),
            );
        }
    }
    out["verdict"] = json!(bad.is_empty());
    out["baseline"] = json!(dates[0]);
    out["end"] = json!(dates[n]);
    out["counterexamples"] = json!(bad);
    Ok(out)
}
