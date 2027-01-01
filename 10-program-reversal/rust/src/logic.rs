//! 프로그램매매 전환
//!
//! @source https://developers.hanaw.com/apis/domestic-stock/quotes/get-program-trade-intraday  getDomesticStockProgramTradeIntraday  (2026-12-28)
//! @field program_trades[].time (string)
//! @official 시각(`HHMMSS`).
//! @field program_trades[].total_net_buy_amount (string)
//! @official 순매수 거래대금 합계(원).
//! @rule 종목별 누적 프로그램 순매수 대금이 양수에서 음수로 바뀐 시점과 전후 금액을 찾습니다.
//! @edge 0은 건너뛰고 누적 대금을 다시 더하지 않습니다. 같은 초에 여러 건이 있으면 순서를 추정하지 않습니다.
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
        "program",
        json!({"symbol":o["symbol"],"exchange":o["exchange"]}),
        "program_trades",
        o["row_limit"].as_u64().unwrap() as usize,
    )?;
    let mut data = json!({});
    data[o["symbol"].as_str().unwrap()] = rows;
    Ok(data)
}
pub fn analyze(o: &V, data: &V) -> R<V> {
    let mut rows = Vec::new();
    for (key, value) in data.as_object().ok_or("invalid_data")? {
        let mut records: Vec<_> = value.as_array().ok_or("invalid_data")?.iter().collect();
        records.sort_by_key(|r| r["time"].as_str());
        let (mut previous, mut count, mut events) = (None, 0, Vec::new());
        let (mut usable, mut ambiguous, mut skipped) = (0, 0, 0usize);
        for batch in records.chunk_by(|a, b| a["time"] == b["time"]) {
            let r = batch[0];
            seconds(&r["time"])?;
            // @edge 같은 초 안에서 순서를 정할 수 없으므로 그 앞뒤를 하나의 전환으로 세지 않는다.
            if batch.len() > 1 {
                if o["same_second"] == "reject" {
                    return Err("invalid_time");
                }
                ambiguous += 1;
                skipped += batch.len();
                previous = None;
                continue;
            }
            usable += 1;
            let val = integer(&r["total_net_buy_amount"])?;
            if val == 0 {
                continue;
            }
            if let Some((stamp, prev)) = previous {
                if prev > 0 && val < 0 {
                    count += 1;
                    if events.len() < o["limit"].as_u64().unwrap() as usize {
                        events.push(json!({"previous_time":stamp,"before_krw":prev,"time":r["time"],"after_krw":val}));
                    }
                }
            }
            previous = Some((&r["time"], val));
        }
        rows.push(json!({"symbol":key,"count":count,"events":events,"usable_seconds":usable,"ambiguous_seconds":ambiguous,"skipped_rows":skipped}));
    }
    Ok(json!({"rows":rows}))
}
