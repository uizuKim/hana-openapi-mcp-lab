//! ETF 괴리 구간
//!
//! @source https://developers.hanaw.com/apis/domestic-stock/etf-etn-elw/get-etf-nav-intraday  getDomesticStockEtfNavIntraday  (2026-12-28)
//! @field nav_intraday[].time (string)
//! @official 시각(`HHMMSS`).
//! @field nav_intraday[].premium_discount_rate (string)
//! @official 괴리율(%).
//! @field nav_intraday[].nav (string)
//! @official NAV(원).
//! @rule ETF의 NAV 대비 할증률이 기준 이상인 구간을 찾고 구간별 최대 할증률을 표시합니다.
//! @edge 음수인 할인율은 할증으로 세지 않습니다. 관측 간격이 허용값을 넘으면 구간을 나눕니다.
use super::{json, Quotes, R, V};
use chrono::{DateTime, FixedOffset};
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
    let rows = api.rows(
        "nav",
        json!({"symbol":o["symbol"]}),
        "nav_intraday",
        o["row_limit"].as_u64().unwrap() as usize,
    )?;
    let mut data = json!({});
    data[o["symbol"].as_str().unwrap()] = rows;
    Ok(data)
}
fn qualify(row: &V, o: &V) -> R<Option<f64>> {
    let v = decimal(&row["premium_discount_rate"])?;
    Ok((v >= o["threshold"].as_f64().unwrap()).then_some(v))
}
fn timed(row: &V) -> bool {
    !matches!(row["time"].as_str(), Some("888888" | "999999"))
}
fn intervals(records: &[V], o: &V) -> R<Vec<V>> {
    // @edge 888888과 999999는 시각 집계에서 제외한다. 그 밖의 잘못된 시각은 오류로 처리한다.
    let mut input: Vec<_> = records.iter().filter(|row| timed(row)).collect();
    input.sort_by_key(|r| r["time"].as_str());
    let mut result = Vec::new();
    let mut active: Option<V> = None;
    let mut last = -1;
    for r in input {
        let clock = seconds(&r["time"])?;
        if clock == last {
            return Err("invalid_time");
        }
        let evidence = qualify(r, o)?;
        if evidence.is_none() || clock - last > o["max_gap"].as_i64().unwrap() {
            if let Some(seg) = active.take() {
                result.push(seg)
            }
        }
        if let Some(value) = evidence {
            let seg = active.get_or_insert_with(
                || json!({"start":r["time"],"observations":0,"peak":value,"peak_time":r["time"]}),
            );
            seg["end"] = r["time"].clone();
            seg["observations"] = json!(seg["observations"].as_u64().unwrap() + 1);
            if value > seg["peak"].as_f64().unwrap() {
                seg["peak"] = json!(value);
                seg["peak_time"] = r["time"].clone();
            }
        }
        last = clock;
    }
    if let Some(seg) = active {
        result.push(seg)
    }
    Ok(result)
}

pub fn analyze(o: &V, d: &V) -> R<V> {
    let mut rows = Vec::new();
    for (key, value) in d.as_object().ok_or("invalid_data")? {
        let records = value.as_array().ok_or("invalid_data")?;
        let count = records.iter().filter(|row| timed(row)).count();
        rows.push(json!({"code":key,"count":count,"ignored_times":records.len()-count,"intervals":intervals(records,o)?}))
    }
    Ok(json!({"rows":rows}))
}
