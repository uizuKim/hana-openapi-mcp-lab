//! 체결로 만든 1분봉 검증
//!
//! @source https://developers.hanaw.com/apis/domestic-stock/websocket/trades/krx  domestic.stocks.trades.krx  (2026-12-28)
//! @field data.trade_time (string)
//! @official 체결 시각(`HHMMSS`, KST).
//! @field data.current_price (string)
//! @official 현재가(원).
//! @field data.volume (string)
//! @official 체결 수량(주).
//! @source https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-minute  getDomesticStockCandleMinute  (2026-12-28)
//! @field candles[].time (string)
//! @official 시각(`HHMMSS`).
//! @field candles[].volume (string)
//! @official 거래량(주).
//! @source https://developers.hanaw.com/apis/websocket-guide    (2026-12-28)
//! @rule KRX 체결로 1분봉을 만들고 원주가 분봉의 시가·고가·저가·종가·거래량과 비교해 차이가 난 항목만 표시합니다.
//! @edge 온전히 수집한 분만 비교하고 같은 초의 체결 순서를 유지합니다. 분봉 시각이 시작인지 종료인지 구별하기 어려우면 판정을 보류합니다.
use super::{json, Quotes, R, V};
use chrono::{DateTime, FixedOffset};
pub(super) fn check_symbol(symbol: &str) -> R<()> {
    if symbol.len() != 6 || !symbol.bytes().all(|b| b.is_ascii_digit()) {
        return Err("invalid_symbol");
    }
    Ok(())
}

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

use std::collections::{BTreeMap, HashSet};

const FIELDS: [&str; 5] = [
    "open_price",
    "high_price",
    "low_price",
    "close_price",
    "volume",
];

fn minute_window(start: i64, end: i64, partial: bool, shift: i64) -> R<(i64, i64)> {
    // @rule 00초의 귀속과 REST 봉의 시각 표기는 서로 독립적이다. 체결과 관측 경계에 같은 기준을 적용한다.
    let first = start - shift;
    let left = first.div_euclid(60) + i64::from(first.rem_euclid(60) != 0 || partial);
    let right = (end - shift).div_euclid(60);
    if left >= right {
        return Err("incomplete_session");
    }
    Ok((left, right))
}

/// @rule 비교에 필요한 당일 분봉을 모으면 연속 조회를 끝낸다.
fn minute_rows(
    mut body: V,
    day: &str,
    first: i64,
    last: i64,
    mut post: impl FnMut(&V) -> R<V>,
) -> R<V> {
    let mut rows = Vec::new();
    let mut minutes = HashSet::new();
    let mut cursors = HashSet::new();
    for _ in 0..65 {
        let mut page = post(&body)?;
        let mut past = false;
        for row in page["candles"].as_array_mut().ok_or("missing_rows")? {
            if !row.is_object() {
                return Err("invalid_data");
            }
            let date_value = date_key(row["date"].as_str().ok_or("invalid_date")?)?;
            // @edge TODAY 응답에도 직전 거래일이 섞일 수 있다. 같은 페이지의 당일 행은 끝까지 확인한다.
            if date_value < day {
                past = true;
                continue;
            }
            if date_value > day {
                return Err("invalid_date");
            }
            let sec = seconds(&row["time"])?;
            if sec % 60 != 0 {
                return Err("invalid_time");
            }
            let minute = sec / 60;
            if (first..=last).contains(&minute) {
                if !minutes.insert(minute) {
                    return Err("duplicate_date");
                }
                rows.push(row.take());
            }
        }
        let cursor = &page["next_cursor"];
        if minutes.len() as i64 == last - first + 1 || past || cursor.is_null() || cursor == "" {
            return Ok(V::Array(rows));
        }
        if !cursor.is_string() || !cursors.insert(cursor.clone()) {
            return Err("cursor_cycle");
        }
        body["cursor"] = cursor.clone();
    }
    Err("page_limit")
}

pub fn collect(opts: &V, api: &mut Quotes, now: DateTime<FixedOffset>) -> R<V> {
    let mut frames = api.capture(
        opts["symbol"].as_str().ok_or("invalid_symbol")?,
        &["domestic.stocks.trades.krx"],
        opts["capture_seconds"].as_u64().ok_or("invalid_data")?,
    )?;
    let trades: Vec<V> = frames.iter_mut().map(|v| v["data"].take()).collect();
    let day = now.format("%Y%m%d").to_string();
    if trades.iter().any(|t| t["trade_date"] != day) {
        return Err("invalid_date");
    }
    let start = &trades.first().ok_or("no_frames")?["trade_time"];
    let end = &trades.last().ok_or("no_frames")?["trade_time"];
    // @edge 첫 체결과 마지막 체결이 포함된 분은 수집이 온전한지 알 수 없다.
    let (left, right) = minute_window(
        seconds(start)?,
        seconds(end)?,
        true,
        i64::from(opts["zero_second"] == "PREVIOUS"),
    )?;
    let body = json!({"symbol":opts["symbol"],"exchange":"KRX","price_adjustment_type":"ORIGINAL",
            "interval":"MINUTE_1","base_date":day,"date_range":"TODAY"});
    // @rule AUTO는 시작·종료 시각을 모두 대조하므로 양쪽 경계의 분봉이 필요하다.
    let bars = minute_rows(
        body,
        &day,
        left + i64::from(opts["time_label"] == "END"),
        right - i64::from(opts["time_label"] == "START"),
        |request| api.post("minutes", request),
    )?;
    let mut data = json!({"date":day,"symbol":opts["symbol"],"exchange":"KRX","price_adjustment_type":"ORIGINAL",
           "start":start,"end":end,"partial_first":true});
    data["trades"] = V::Array(trades);
    data["candles"] = bars;
    Ok(data)
}

fn hhmm(minute: i64) -> String {
    format!("{:02}{:02}00", minute / 60, minute % 60)
}

pub fn analyze(opts: &V, data: &V) -> R<V> {
    check_symbol(opts["symbol"].as_str().ok_or("invalid_symbol")?)?;
    if data.get("symbol").ok_or("invalid_data")? != &opts["symbol"] {
        return Err("inconsistent_symbol");
    }
    if data["exchange"] != "KRX" || data["price_adjustment_type"] != "ORIGINAL" {
        return Err("invalid_data");
    }
    let day = date_key(data["date"].as_str().ok_or("invalid_date")?)?;
    let (start, end) = (
        seconds(data.get("start").ok_or("invalid_data")?)?,
        seconds(data.get("end").ok_or("invalid_data")?)?,
    );
    let partial = data
        .get("partial_first")
        .unwrap_or(&V::Bool(false))
        .as_bool()
        .ok_or("invalid_data")?;
    let shift = i64::from(opts["zero_second"] == "PREVIOUS");
    let (left, right) = minute_window(start, end, partial, shift)?;
    let trades = data["trades"].as_array().ok_or("invalid_data")?;
    let mut ticks: BTreeMap<i64, [i64; 5]> = BTreeMap::new();
    let mut prev = -1;
    let mut included = 0;
    for trade in trades {
        if trade.get("trade_date").is_some_and(|d| d != day) {
            return Err("invalid_date");
        }
        let sec = seconds(trade.get("trade_time").ok_or("invalid_data")?)?;
        if sec < prev {
            return Err("invalid_time");
        }
        prev = sec;
        let key = (sec - shift).div_euclid(60);
        if !(left..right).contains(&key) {
            continue;
        }
        let price = integer(trade.get("current_price").ok_or("invalid_data")?)?;
        let volume = integer(trade.get("volume").ok_or("invalid_data")?)?;
        if price <= 0 || volume <= 0 {
            return Err("invalid_number");
        }
        included += 1;
        // @rule 동초 체결의 원래 순서가 시가와 종가를 결정한다.
        let a = ticks.entry(key).or_insert([price, price, price, price, 0]);
        a[1] = a[1].max(price);
        a[2] = a[2].min(price);
        a[3] = price;
        a[4] = a[4].checked_add(volume).ok_or("invalid_number")?;
    }
    let mut bars = BTreeMap::new();
    for row in data["candles"].as_array().ok_or("invalid_data")? {
        if row.get("date").ok_or("invalid_data")? != day {
            return Err("invalid_date");
        }
        let sec = seconds(row.get("time").ok_or("invalid_data")?)?;
        if sec % 60 != 0 {
            return Err("invalid_time");
        }
        let key = sec / 60;
        if bars.contains_key(&key) {
            return Err("duplicate_date");
        }
        let mut b = [0; 5];
        for (i, k) in FIELDS.iter().enumerate() {
            b[i] = integer(row.get(*k).ok_or("invalid_data")?)?
        }
        bars.insert(key, b);
    }
    // @rule AUTO는 OHLCV가 모두 같은 분의 수를 비교한다. 동점이면 추정하지 않는다.
    let score = |offset: i64| {
        ticks
            .iter()
            .filter(|(k, bar)| bars.get(&(**k + offset)) == Some(*bar))
            .count()
    };
    let (start_score, end_score) = (score(0), score(1));
    let mut label = opts["time_label"].as_str().ok_or("invalid_argument")?;
    if label == "AUTO" {
        label = match start_score.cmp(&end_score) {
            std::cmp::Ordering::Greater => "START",
            std::cmp::Ordering::Less => "END",
            _ => "UNRESOLVED",
        };
    }
    let mut out = json!({"symbol":opts["symbol"],"date":day,"time_label":label,"exact_matches":{"START":start_score,"END":end_score},
        "included_trades":included,"ignored_trades":trades.len()-included,"complete_minutes":right-left,
        "compared":0,"empty_minutes":0,"differences":[]});
    if shift != 0 {
        out["zero_second"] = json!("PREVIOUS");
    }
    if label == "UNRESOLVED" {
        return Ok(out);
    }
    let (mut compared, mut empty) = (0, 0);
    let mut differences = vec![];
    for key in left..right {
        let a = ticks.get(&key);
        let b = bars.get(&(key + i64::from(label == "END")));
        match (a,b){
            (None,None)=>empty+=1,
            (Some(x),Some(y))=>{
                compared+=1;
                if x==y{continue}
                let mut fields=json!({});
                for (i,k) in FIELDS.iter().enumerate(){
                    if x[i]!=y[i]{fields[*k]=json!({"ticks":x[i],"candle":y[i]})}
                }
                differences.push(json!({"minute":hhmm(key),"fields":fields}));
            },
            _=>differences.push(json!({"minute":hhmm(key),"reason":if a.is_none(){"missing_trades"}else{"missing_candle"}}))
        }
    }
    out["compared"] = json!(compared);
    out["empty_minutes"] = json!(empty);
    out["differences"] = V::Array(differences);
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    const DAY: &str = "20261208";

    #[test]
    fn stop_when_complete_or_past_day() {
        let first = json!({"date":DAY,"time":"090100"});
        let last = json!({"date":DAY,"time":"090200"});
        let past = json!({"date":"20261207","time":"090100"});
        let mut pages = [
            (
                json!({}),
                json!({"candles":[last,first],"next_cursor":"more"}),
            ),
            (
                json!({}),
                json!({"candles":[{"date":DAY,"time":"090300"}],"next_cursor":"a"}),
            ),
            (
                json!({"cursor":"a"}),
                json!({"candles":[past,first],"next_cursor":"b"}),
            ),
            (json!({}), json!({"candles":[last]})),
        ]
        .into_iter();
        for expected in [json!([last, first]), json!([first]), json!([last])] {
            let bars = minute_rows(json!({}), DAY, 541, 542, |body| {
                let (request, response) = pages.next().unwrap();
                assert_eq!(body, &request);
                Ok(response)
            })
            .unwrap();
            assert_eq!(bars, expected);
        }
        assert!(pages.next().is_none());
    }

    #[test]
    fn reject_invalid_pages() {
        let first = json!({"date":DAY,"time":"090100"});
        for (page, error) in [
            (json!({"candles":[first,first]}), "duplicate_date"),
            (
                json!({"candles":[{"date":"20261209","time":"090100"}]}),
                "invalid_date",
            ),
            (
                json!({"candles":[{"date":"20261301","time":"090100"}]}),
                "invalid_date",
            ),
            (
                json!({"candles":[{"date":DAY,"time":"090101"}]}),
                "invalid_time",
            ),
            (json!({"candles":[],"next_cursor":false}), "cursor_cycle"),
            (json!({"candles":[],"next_cursor":"a"}), "cursor_cycle"),
            (json!({}), "missing_rows"),
        ] {
            assert_eq!(
                minute_rows(json!({}), DAY, 541, 542, |_| Ok(page.clone())),
                Err(error)
            );
        }
        let mut calls = 0;
        let result = minute_rows(json!({}), DAY, 541, 542, |_| {
            calls += 1;
            Ok(json!({"candles":[],"next_cursor":calls.to_string()}))
        });
        assert_eq!(result, Err("page_limit"));
        assert_eq!(calls, 65);
    }
}
