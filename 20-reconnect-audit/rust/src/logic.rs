//! 재접속 후 수신 공백 진단
//!
//! @source https://developers.hanaw.com/apis/websocket-guide    (2026-12-28)
//! @source https://developers.hanaw.com/apis/domestic-stock/websocket/trades/krx  domestic.stocks.trades.krx  (2026-12-28)
//! @field data.trade_date (string)
//! @official 체결 일자(`YYYYMMDD`, KST).
//! @field data.accumulated_volume (string)
//! @official 당일 누적 거래량(주).
//! @field data.volume (string)
//! @official 체결 수량(주).
//! @source https://developers.hanaw.com/apis/domestic-stock/quotes/get-trade  getDomesticStockTrade  (2026-12-29)
//! @field time_type (string)
//! @official 시간 구분. 체결 내역을 어느 장 운영 구간까지 포함해 조회할지 지정하는 값입니다.
//! @field trades[].time (string)
//! @official 시각(`HHMMSS`).
//! @field trades[].accumulated_volume (string)
//! @official 누적거래량(주).
//! @source https://developers.hanaw.com/guides/order-policy    (2026-12-29)
//! @rule 연결이 끊긴 뒤 재구독까지 걸린 시간과 첫 체결을 받기까지 걸린 시간을 나눠 봅니다. KRX 당일 체결의 누적 거래량으로 두 기록 사이를 대조합니다.
//! @edge 재접속 뒤 처음 받은 체결은 중간 거래량에서 뺍니다. 날짜가 다르거나 앞뒤 체결 또는 중간 이력이 부족하면 미확인으로 둡니다.
use super::{json, Quotes, R, V};
use chrono::{DateTime, Datelike, FixedOffset, Timelike};
use std::collections::BTreeMap;
use std::ops::Bound::{Excluded, Included};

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

type Index = BTreeMap<i64, Option<(i64, i64)>>;

fn symbol_key(s: &V) -> R<&str> {
    let sym = s.as_str().ok_or("invalid_symbol")?;
    if sym.len() != 6 || !sym.bytes().all(|b| b.is_ascii_digit()) {
        return Err("invalid_symbol");
    }
    Ok(sym)
}

/// @rule 단절 기록이 있으면 양쪽 체결 시각을, 없으면 조회 시작 시각(KST)을 쓴다.
fn history_time_type(now: DateTime<FixedOffset>, day: &str, gaps: &[V]) -> R<&'static str> {
    if now.weekday().number_from_monday() > 5 {
        return Ok("ALL_EXCEPT_EXPECTED");
    }
    // @edge 15시 30분 정각에 체결된 종가도 정규장에 포함한다.
    let regular = |sec: i64| (9 * 3600..=15 * 3600 + 30 * 60).contains(&sec);
    if gaps.is_empty() {
        return Ok(if regular(now.num_seconds_from_midnight().into()) {
            "REGULAR"
        } else {
            "ALL_EXCEPT_EXPECTED"
        });
    }
    // @edge 한 번의 연속 조회에 같은 조건을 쓴다. 경계가 불분명하면 조회 범위를 좁히지 않는다.
    for gap in gaps {
        if !gap.is_object() {
            return Err("invalid_data");
        }
        for side in ["before", "after"] {
            let point = &gap[side];
            if point["trade_date"] != day
                || point.get("trade_time").is_none()
                || !regular(seconds(&point["trade_time"])?)
            {
                return Ok("ALL_EXCEPT_EXPECTED");
            }
        }
    }
    Ok("REGULAR")
}

pub fn collect(opts: &V, api: &mut Quotes, now: DateTime<FixedOffset>) -> R<V> {
    let symbol = symbol_key(&opts["symbol"])?;
    let day = now.format("%Y%m%d").to_string();
    let observation = opts["observation"].as_object().ok_or("invalid_data")?;
    let gaps = if observation.is_empty() {
        json!([])
    } else {
        if observation.get("date").ok_or("invalid_data")? != &day {
            return Err("invalid_date");
        }
        if observation.get("symbol").ok_or("invalid_data")? != symbol {
            return Err("inconsistent_symbol");
        }
        if observation.get("exchange").ok_or("invalid_data")? != "KRX"
            || !observation.get("gaps").is_some_and(|g| g.is_array())
        {
            return Err("invalid_data");
        }
        observation["gaps"].clone()
    };
    let time_type = history_time_type(now, &day, gaps.as_array().ok_or("invalid_data")?)?;
    let body = json!({"exchange":"KRX","symbol":symbol,"time_type":time_type});
    let rows = api.rows(
        "trades",
        body,
        "trades",
        opts["row_limit"].as_u64().ok_or("invalid_data")? as usize,
    )?;
    let mut data = json!({"date":day,"symbol":symbol,"exchange":"KRX","gaps":gaps});
    data["trades"] = rows;
    Ok(data)
}

fn diagnose(gap: &V, day: &str, index: &Index) -> R<V> {
    let off = seconds(gap.get("disconnected_at").ok_or("invalid_data")?)?;
    let sub = seconds(gap.get("resubscribed_at").ok_or("invalid_data")?)?;
    if off > sub {
        return Err("invalid_time");
    }
    let mut out = json!({"resubscribe_delay_seconds":sub-off,"first_frame_delay_seconds":null,"status":"unverified"});
    fn unresolved(mut out: V, reason: &str) -> V {
        out["reason"] = json!(reason);
        out
    }
    if gap["after"].is_null() || gap["after"] == json!({}) || gap["received_at"].is_null() {
        return Ok(unresolved(out, "awaiting_frame"));
    }
    let recv = seconds(&gap["received_at"])?;
    if recv < sub {
        return Err("invalid_time");
    }
    out["first_frame_delay_seconds"] = json!(recv - sub);
    let before = &gap["before"];
    let after = &gap["after"];
    if before.get("trade_date").ok_or("invalid_data")? != day
        || after.get("trade_date").ok_or("invalid_data")? != day
    {
        return Ok(unresolved(out, "date_mismatch"));
    }
    let t0 = seconds(before.get("trade_time").ok_or("invalid_data")?)?;
    let t1 = seconds(after.get("trade_time").ok_or("invalid_data")?)?;
    if t0 > t1 || t1 > recv || t0 > off {
        return Ok(unresolved(out, "clock_mismatch"));
    }
    let a = integer(before.get("accumulated_volume").ok_or("invalid_data")?)?;
    let b = integer(after.get("accumulated_volume").ok_or("invalid_data")?)?;
    let size = integer(after.get("volume").ok_or("invalid_data")?)?;
    if a.min(b).min(size) <= 0 {
        return Err("invalid_number");
    }
    // @rule 재접속 직후 실제로 받은 첫 체결은 확인 대상에서 뺀다.
    let expected = b - size - a;
    if expected < 0 {
        return Ok(unresolved(out, "counter_reset_or_duplicate"));
    }
    out["candidate_volume"] = json!(expected);
    if !matches!(index.get(&a),Some(Some((t,_))) if *t==t0)
        || index.get(&b) != Some(&Some((t1, size)))
    {
        return Ok(unresolved(out, "missing_or_conflicting_boundary"));
    }
    let (mut previous, mut prev_time, mut matched) = (a, t0, 0);
    for (&key, row) in index.range((Excluded(a), Included(b - size))) {
        let Some((time, qty)) = row else {
            return Ok(unresolved(out, "inconsistent_history"));
        };
        if key - previous != *qty || *time < prev_time || *time > t1 {
            return Ok(unresolved(out, "inconsistent_history"));
        }
        previous = key;
        prev_time = *time;
        matched += 1;
    }
    if previous != b - size
        || index
            .range((Excluded(b - size), Excluded(b)))
            .next()
            .is_some()
    {
        return Ok(unresolved(out, "incomplete_history"));
    }
    out["status"] = json!(if expected > 0 {
        "volume_reconciled"
    } else {
        "no_intervening_volume"
    });
    out["matched_trades"] = json!(matched);
    Ok(out)
}

pub fn analyze(opts: &V, data: &V) -> R<V> {
    if data.get("symbol").ok_or("invalid_data")? != symbol_key(&opts["symbol"])? {
        return Err("inconsistent_symbol");
    }
    if data["exchange"] != "KRX" {
        return Err("invalid_data");
    }
    let day = date_key(data["date"].as_str().ok_or("invalid_date")?)?;
    let gaps = data["gaps"].as_array().ok_or("invalid_data")?;
    if gaps.len() > 1000 {
        return Err("invalid_data");
    }
    let mut index = Index::new();
    let (mut duplicate, mut conflicts) = (0, 0);
    for row in data["trades"].as_array().ok_or("invalid_data")? {
        if row["trade_exchange"] != "KRX" {
            return Err("invalid_data");
        }
        let key = integer(row.get("accumulated_volume").ok_or("invalid_data")?)?;
        let size = integer(row.get("volume").ok_or("invalid_data")?)?;
        if size <= 0 || size > key {
            return Err("invalid_number");
        }
        let value = Some((seconds(row.get("time").ok_or("invalid_data")?)?, size));
        if let Some(old) = index.get_mut(&key) {
            if *old == value {
                duplicate += 1
            } else {
                conflicts += 1;
                *old = None
            }
        } else {
            index.insert(key, value);
        }
    }
    let reports = gaps
        .iter()
        .map(|g| diagnose(g, day, &index))
        .collect::<R<Vec<_>>>()?;
    Ok(
        json!({"date":day,"symbol":data["symbol"],"history_rows":index.len(),"duplicates":duplicate,"conflicts":conflicts,
        "needs_gap_log":reports.is_empty(),"unverified":reports.iter().filter(|r|r["status"]=="unverified").count(),"reports":reports}),
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    fn check(clock: &str, gaps: &[V], expected: &str) {
        let now = DateTime::parse_from_rfc3339(&format!("2026-12-29T{clock}+09:00")).unwrap();
        assert_eq!(history_time_type(now, "20261229", gaps), Ok(expected));
    }

    fn gap(before: &str, after: &str) -> V {
        json!({"before":{"trade_date":"20261229","trade_time":before},
               "after":{"trade_date":"20261229","trade_time":after}})
    }

    #[test]
    fn no_gaps_use_the_kst_clock() {
        for clock in ["09:00:00", "12:00:00", "15:30:00"] {
            check(clock, &[], "REGULAR");
        }
        for clock in ["08:59:59", "15:30:01"] {
            check(clock, &[], "ALL_EXCEPT_EXPECTED");
        }
        let saturday = DateTime::parse_from_rfc3339("2027-01-02T12:00:00+09:00").unwrap();
        assert_eq!(
            history_time_type(saturday, "20270102", &[]),
            Ok("ALL_EXCEPT_EXPECTED")
        );
    }

    #[test]
    fn all_boundaries_must_be_regular_on_the_same_day() {
        check(
            "16:00:00",
            &[gap("090000", "153000"), gap("101510", "101513")],
            "REGULAR",
        );
        check(
            "10:00:00",
            &[gap("083500", "090001")],
            "ALL_EXCEPT_EXPECTED",
        );
        check(
            "16:00:00",
            &[gap("090000", "153000"), gap("152959", "154001")],
            "ALL_EXCEPT_EXPECTED",
        );
        let mut pending = gap("095501", "095505");
        pending["after"] = V::Null;
        check("10:00:00", &[pending], "ALL_EXCEPT_EXPECTED");
        let mut stale = gap("095501", "095505");
        stale["before"]["trade_date"] = json!("20261228");
        check("10:00:00", &[stale], "ALL_EXCEPT_EXPECTED");
    }
}
