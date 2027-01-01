//! 장중 거래량 급증
//!
//! @source https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-minute  getDomesticStockCandleMinute  (2026-12-28)
//! @field candles[].time (string)
//! @official 시각(`HHMMSS`).
//! @field candles[].volume (string)
//! @official 거래량(주).
//! @rule 최근 N분의 KRX 거래량을 직전 N분과 비교해 설정한 배율 이상이면 표시합니다.
//! @edge 중간에 분봉이 빠지거나 직전 거래량이 0이면 계산을 보류합니다. 서버 조회에는 기준 시각에서 1분이 지난 봉만 씁니다.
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

pub fn collect(opts: &V, api: &mut Quotes, now: DateTime<FixedOffset>) -> R<V> {
    let today = now.format("%Y%m%d").to_string();
    let clock = seconds(&json!(now.format("%H%M%S").to_string()))?;
    let mut out = json!({});
    for v in opts["symbols"].as_array().unwrap() {
        let sym = v.as_str().unwrap();
        if out.get(sym).is_some() {
            continue;
        }
        let mut one = || -> R<V> {
            if sym.len() != 6 || !sym.bytes().all(|b| b.is_ascii_alphanumeric()) {
                return Err("invalid_symbol");
            }
            let rows=api.rows("bars",json!({"symbol":sym,"base_date":today,"exchange":"KRX","interval":"MINUTE_1","date_range":"TODAY","price_adjustment_type":"ORIGINAL"}),"candles",opts["minutes"].as_u64().unwrap() as usize*2+2)?;
            let mut bars = Vec::new();
            for r in rows.as_array().unwrap() {
                if r["date"] == today && seconds(&r["time"])? + 60 <= clock {
                    bars.push(r)
                }
            }
            Ok(json!({"bars":bars}))
        };
        out[sym] = one().unwrap_or_else(|e| json!({"error":e}));
    }
    Ok(out)
}

fn one(opts: &V, item: &V) -> R<V> {
    let n = opts["minutes"].as_u64().unwrap() as usize;
    let mut all: Vec<&V> = item["bars"]
        .as_array()
        .ok_or("invalid_data")?
        .iter()
        .collect();
    if all.len() < 2 * n {
        return Err("short_history");
    }
    all.sort_by_key(|r| (r["date"].as_str(), r["time"].as_str()));
    let bars = &all[all.len() - 2 * n..];
    let mut sums = [0i64; 2];
    for (i, r) in bars.iter().enumerate() {
        let t = seconds(&r["time"])?;
        if r["date"].as_str().is_none_or(str::is_empty) {
            return Err("missing_interval");
        }
        if i > 0 && (r["date"] != bars[0]["date"] || t - seconds(&bars[i - 1]["time"])? != 60) {
            return Err("missing_interval");
        }
        let vol = integer(&r["volume"])?;
        if vol < 0 {
            return Err("invalid_number");
        }
        sums[i / n] += vol
    }
    let [a, b] = sums;
    if a == 0 {
        return Err("zero_baseline");
    }
    let ratio = b as f64 / a as f64;
    Ok(
        json!({"date":bars[0]["date"],"end":bars[2*n-1]["time"],"previous_start":bars[0]["time"],"previous_end":bars[n-1]["time"],"recent_start":bars[n]["time"],"previous":a,"recent":b,"ratio":(ratio*1e6).round_ties_even()/1e6,"spike":ratio>=opts["multiple"].as_f64().unwrap()}),
    )
}
pub fn analyze(opts: &V, data: &V) -> R<V> {
    let mut rows = Vec::new();
    let mut excluded = Vec::new();
    let mut seen = std::collections::HashSet::new();
    for sym in opts["symbols"].as_array().unwrap() {
        let key = sym.as_str().unwrap();
        if !seen.insert(key) {
            continue;
        }
        let item = &data[key];
        let r = if item.get("error").is_some() || !item.is_object() {
            // @edge 지정한 오류 식별자만 내보내고 원문은 반환하지 않는다.
            Err(match item["error"].as_str() {
                Some("invalid_symbol") => "invalid_symbol",
                Some("http_400") => "http_400",
                Some("http_401") => "http_401",
                Some("http_403") => "http_403",
                Some("http_404") => "http_404",
                Some("http_429") => "http_429",
                Some("transport_error") => "transport_error",
                Some("invalid_response") => "invalid_response",
                Some("cursor_cycle") => "cursor_cycle",
                Some("missing_rows") => "missing_rows",
                Some("page_limit") => "page_limit",
                _ => "unavailable",
            })
        } else {
            one(opts, item)
        };
        match r {
            Ok(mut row) => {
                row["symbol"] = sym.clone();
                rows.push(row);
            }
            Err(reason) => excluded.push(json!({"symbol":sym,"reason":reason})),
        }
    }

    Ok(json!({"rows":rows,"excluded":excluded}))
}
