//! 미국 주식 거래일별 집계
//!
//! @source https://developers.hanaw.com/apis/overseas-stock/quotes/get-candle-minute  getOverseasStockCandleMinute  (2026-12-28)
//! @field candles[].local_trade_date (string)
//! @official 현지 영업일(`YYYYMMDD`, 현지 시각).
//! @field candles[].kst_time (string)
//! @official 시각(`HHMMSS`, KST).
//! @field candles[].volume (string)
//! @official 거래량(주).
//! @rule 미국 주식 분봉의 거래량을 현지 영업일별로 합산하고 첫 봉과 마지막 봉의 한국 시각을 표시합니다.
//! @edge 한국에서 자정이 지나도 현지 영업일이 같으면 함께 묶습니다. 받은 봉만 집계하며 같은 한국 시각을 중복 합산하지 않습니다.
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

pub fn collect(o: &V, api: &mut Quotes, now: DateTime<FixedOffset>) -> R<V> {
    let day = if o["base_date"] == "AUTO" {
        now.format("%Y%m%d").to_string()
    } else {
        date_key(o["base_date"].as_str().unwrap())?.to_string()
    };
    let bars=api.rows("bars",json!({"market_code":o["market_code"],"symbol":o["symbol"],"base_date":day,"interval":"MINUTE_1"}),"candles",o["bars"].as_u64().unwrap() as usize)?;
    Ok(json!({"bars":bars}))
}
pub fn analyze(o: &V, data: &V) -> R<V> {
    let mut seen = std::collections::HashSet::new();
    let mut groups = std::collections::BTreeMap::new();
    for row in data["bars"].as_array().ok_or("invalid_data")? {
        let local = date_key(row["local_trade_date"].as_str().ok_or("invalid_date")?)?;
        seconds(&row["kst_time"])?;
        let stamp = format!(
            "{}{}",
            date_key(row["kst_date"].as_str().ok_or("invalid_date")?)?,
            row["kst_time"].as_str().unwrap()
        );
        if !seen.insert(stamp.clone()) {
            return Err("invalid_time");
        }
        let volume = integer(&row["volume"])?;
        if volume < 0 {
            return Err("invalid_number");
        }
        let e = groups
            .entry(local)
            .or_insert_with(|| (0, 0i64, stamp.clone(), stamp.clone()));
        e.0 += 1;
        e.1 = e.1.checked_add(volume).ok_or("invalid_number")?;
        if stamp < e.2 {
            e.2 = stamp.clone()
        }
        if stamp > e.3 {
            e.3 = stamp
        }
    }
    let days:Vec<_>=groups.into_iter().map(|(d,(n,v,a,b))|json!({"local_trade_date":d,"bars":n,"volume":v,"kst_first":a,"kst_last":b})).collect();
    Ok(json!({"symbol":o["symbol"],"market_code":o["market_code"],"days":days}))
}
