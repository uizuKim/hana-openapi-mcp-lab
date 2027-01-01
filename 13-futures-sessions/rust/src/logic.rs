//! 선물 주야간 비교
//!
//! @source https://developers.hanaw.com/apis/domestic-derivatives/quotes/get-candle-minute  getDomesticDerivativeCandleMinute  (2026-12-28)
//! @field candles[].volume (string)
//! @official 거래량(계약).
//! @field candles[].open_interest_quantity (string)
//! @official 미결제약정 수량(계약).
//! @source https://developers.hanaw.com/guides/order-policy    (2026-12-28)
//! @rule 코스피200 선물의 주간과 야간 분봉을 나눠 거래량을 합산하고, 마지막 미결제약정에서 첫 미결제약정을 뺍니다.
//! @edge 기본 설정에서는 API 날짜별로 자정 전후를 나눕니다. 관측값이 하나뿐이면 미결제약정 변화량을 구하지 않습니다.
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
    let mut out = json!({});
    for (k, ex) in [
        ("day", "KOSPI200_FUTURES"),
        ("night", "NIGHT_KOSPI200_FUTURES"),
    ] {
        out[k] = api.rows(
            "minutes",
            json!({"symbol":o["symbol"],"exchange":ex,"base_date":day,"interval":"MINUTE_1"}),
            "candles",
            o["bars"].as_u64().unwrap() as usize,
        )?;
    }
    Ok(out)
}
fn summarize(rows: &V, night: bool, mode: &V) -> R<Vec<V>> {
    let mut groups = std::collections::BTreeMap::new();
    let mut input: Vec<_> = rows.as_array().ok_or("invalid_data")?.iter().collect();
    input.sort_by_key(|r| (r["date"].as_str(), r["time"].as_str()));
    let mut previous = String::new();
    for r in input {
        let day = date_key(r["date"].as_str().ok_or("invalid_date")?)?;
        let t = seconds(&r["time"])?;
        let early = night && t <= 21600;
        let stamp = format!("{}{}", day, r["time"].as_str().unwrap());
        if previous == stamp {
            return Err("invalid_time");
        }
        previous = stamp.clone();
        let mut key = day.to_string();
        if night && mode == "separate" {
            key.push_str(if early { "-am" } else { "-pm" })
        } else if early {
            key = chrono::NaiveDate::parse_from_str(day, "%Y%m%d")
                .map_err(|_| "invalid_date")?
                .pred_opt()
                .ok_or("invalid_date")?
                .format("%Y%m%d")
                .to_string()
        }
        let volume = integer(&r["volume"])?;
        let oi = integer(&r["open_interest_quantity"])?;
        if volume < 0 || oi < 0 {
            return Err("invalid_number");
        }
        let g = groups
            .entry(key.clone())
            .or_insert_with(|| json!({"session_key":key,"first":stamp,"volume":0,"opening_oi":oi}));
        g["volume"] = json!(g["volume"]
            .as_i64()
            .unwrap()
            .checked_add(volume)
            .ok_or("invalid_number")?);
        g["last"] = json!(stamp);
        g["oi_delta"] = if g["first"] == stamp {
            V::Null
        } else {
            json!(oi - g["opening_oi"].as_i64().unwrap())
        };
    }
    Ok(groups.into_values().collect())
}
pub fn analyze(o: &V, data: &V) -> R<V> {
    Ok(
        json!({"symbol":o["symbol"],"date_mode":o["date_mode"],"day":summarize(&data["day"],false,&o["date_mode"])?,"night":summarize(&data["night"],true,&o["date_mode"])?}),
    )
}
