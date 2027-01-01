//! 지수와 종목 흐름 비교
//!
//! @source https://developers.hanaw.com/apis/domestic-market/indices/get-index-advance-decline  getDomesticIndexAdvanceDecline  (2026-12-28)
//! @field advance_declines[].time (string)
//! @official 시각(`HHMMSS`).
//! @field advance_declines[].advancing_count (string)
//! @official 상승 종목 수(정수).
//! @field advance_declines[].declining_count (string)
//! @official 하락 종목 수(정수).
//! @field advance_declines[].upper_limit_count (string)
//! @official 상한 종목 수(정수).
//! @field advance_declines[].lower_limit_count (string)
//! @official 하한 종목 수(정수).
//! @rule 지수는 올랐지만 하락 종목 수가 상승 종목 수보다 많았던 시간대를 묶고, 두 종목 수의 차이가 가장 컸던 시점을 찾습니다.
//! @edge 상·하한가 종목 수를 중복 합산하지 않습니다. 관측 간격이 허용값을 넘으면 구간을 나눕니다.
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
fn integer(v: &V) -> R<i64> {
    let s = v.as_str().ok_or("invalid_number")?;
    let digits = s.strip_prefix(['+', '-']).unwrap_or(s);
    if digits.len() > 15 || !digits.bytes().all(|b| b.is_ascii_digit()) {
        return Err("invalid_number");
    }
    s.parse().map_err(|_| "invalid_number")
}

pub fn collect(o: &V, api: &mut Quotes, _now: DateTime<FixedOffset>) -> R<V> {
    let rows = api.rows(
        "breadth",
        json!({"industry_code":o["industry_code"],"time_type":"REGULAR"}),
        "advance_declines",
        o["row_limit"].as_u64().unwrap() as usize,
    )?;
    let mut data = json!({});
    data[o["industry_code"].as_str().unwrap()] = rows;
    Ok(data)
}
fn qualify(row: &V, _o: &V) -> R<Option<i64>> {
    if !matches!(
        row["change_direction"].as_str(),
        Some("RISE" | "FALL" | "UPPER_LIMIT" | "LOWER_LIMIT" | "UNCHANGED")
    ) {
        return Err("invalid_data");
    }
    let up = integer(&row["advancing_count"])?;
    let down = integer(&row["declining_count"])?;
    if up < 0 || down < 0 {
        return Err("invalid_number");
    }
    Ok((matches!(
        row["change_direction"].as_str(),
        Some("RISE" | "UPPER_LIMIT")
    ) && down > up)
        .then_some(down - up))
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
            if seg["observations"] == 1 || value > seg["peak"].as_i64().unwrap() {
                seg["peak"] = json!(value);
                seg["peak_time"] = r["time"].clone();
                for k in [
                    "advancing_count",
                    "declining_count",
                    "upper_limit_count",
                    "lower_limit_count",
                ] {
                    let count = r.get(k).map(integer).transpose()?;
                    if count.is_some_and(|v| v < 0) {
                        return Err("invalid_number");
                    }
                    seg[k] = json!(count);
                }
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
