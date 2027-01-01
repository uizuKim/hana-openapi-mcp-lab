//! KRX·NXT 호가 비교
//!
//! @source https://developers.hanaw.com/apis/domestic-stock/websocket/orderbook/krx  domestic.stocks.orderbook.krx  (2026-12-28)
//! @field data.quote_received_time (string)
//! @official 호가 접수 시각(`HHMMSS`, KST).
//! @field data.market_session (string)
//! @official 장 운영 구간 코드(2자리).
//! @field data.ask_price_1 (string)
//! @official 매도호가 1단계(원).
//! @source https://developers.hanaw.com/apis/domestic-stock/websocket/orderbook/nxt  domestic.stocks.orderbook.nxt  (2026-12-28)
//! @field data.ask_price_1 (string)
//! @official 매도호가 1단계(원).
//! @source https://developers.hanaw.com/apis/websocket-guide    (2026-12-28)
//! @rule 한 종목의 KRX·NXT 최우선 매도호가를 접수 시각에 맞춰 비교합니다. 장 운영 구간이 같고 시각 차이가 허용 범위 안에 있어야 합니다.
//! @edge 한쪽 호가가 없을 때, 시각이 거꾸로 갈 때, 허용 시차를 넘을 때를 구분합니다. 가격 차이로 체결 가능 여부나 수익을 판단하지 않습니다.
use super::{json, Quotes, R, V};
use chrono::{DateTime, FixedOffset};
pub(super) fn check_symbol(symbol: &str) -> R<()> {
    if symbol.len() != 6 || !symbol.bytes().all(|b| b.is_ascii_digit()) {
        return Err("invalid_symbol");
    }
    Ok(())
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

const CHANNELS: [&str; 2] = [
    "domestic.stocks.orderbook.krx",
    "domestic.stocks.orderbook.nxt",
];

pub fn collect(opts: &V, api: &mut Quotes, _now: DateTime<FixedOffset>) -> R<V> {
    let frames = api.capture(
        opts["symbol"].as_str().ok_or("invalid_symbol")?,
        &CHANNELS,
        opts["capture_seconds"].as_u64().ok_or("invalid_data")?,
    )?;
    let mut data = json!({});
    data["frames"] = V::Array(frames);
    Ok(data)
}

#[derive(Clone, Copy)]
struct Quote<'a> {
    time: i64,
    stamp: &'a str,
    session: &'a str,
    ask: i64,
}

fn status(books: [Option<Quote>; 2], tolerance: i64) -> &'static str {
    let Some(k) = books[0] else {
        return "missing_krx";
    };
    let Some(n) = books[1] else {
        return "missing_nxt";
    };
    if k.ask == 0 || n.ask == 0 {
        "no_ask"
    } else if k.session.is_empty() || n.session.is_empty() || k.session != n.session {
        "session_mismatch"
    } else if (k.time - n.time).abs() > tolerance {
        "stale"
    } else {
        "comparable"
    }
}

fn describe(books: [Option<Quote>; 2], state: &str) -> V {
    let [Some(k), Some(n)] = books else {
        return json!({"status":state});
    };
    let mut out = json!({"status":state,"krx_time":k.stamp,"nxt_time":n.stamp,"skew_seconds":(k.time-n.time).abs(),
                       "krx_ask":k.ask,"nxt_ask":n.ask,"krx_session":k.session,"nxt_session":n.session});
    if state == "comparable" {
        out["krx_minus_nxt_krw"] = json!(k.ask - n.ask)
    }
    out
}

pub fn analyze(opts: &V, data: &V) -> R<V> {
    check_symbol(opts["symbol"].as_str().ok_or("invalid_symbol")?)?;
    let tolerance = opts["max_skew_seconds"].as_i64().ok_or("invalid_data")?;
    let mut books: [Option<Quote>; 2] = [None, None];
    let mut last = None;
    let (mut reversals, mut stale, mut compared) = (0, 0, 0);
    for frame in data["frames"].as_array().ok_or("invalid_data")? {
        if !frame.is_object() {
            return Err("invalid_data");
        }
        if frame["type"] != "message" {
            continue;
        }
        let Some(venue) = CHANNELS.iter().position(|c| frame["channel"] == *c) else {
            continue;
        };
        if frame["symbol"] != opts["symbol"] {
            return Err("inconsistent_symbol");
        }
        let row = &frame["data"];
        if !row.is_object() {
            return Err("invalid_data");
        }
        let stamp = row["quote_received_time"].as_str().ok_or("invalid_time")?;
        let sec = seconds(&row["quote_received_time"])?;
        // @edge 같은 초의 후속 스냅샷은 유효하다. 이전 초로 돌아갈 때만 제외한다.
        if books[venue].is_some_and(|q| sec < q.time) {
            reversals += 1;
            continue;
        }
        let ask = integer(row.get("ask_price_1").ok_or("invalid_data")?)?;
        let session = row["market_session"].as_str().ok_or("invalid_data")?;
        if ask < 0
            || (!session.is_empty()
                && (session.len() != 2 || !session.bytes().all(|b| b.is_ascii_digit())))
        {
            return Err("invalid_data");
        }
        books[venue] = Some(Quote {
            time: sec,
            stamp,
            session,
            ask,
        });
        match status(books, tolerance) {
            "stale" => stale += 1,
            "comparable" => {
                last = Some(books);
                compared += 1
            }
            _ => {}
        }
    }
    if books.iter().all(Option::is_none) {
        return Err("no_frames");
    }
    Ok(
        json!({"symbol":opts["symbol"],"latest":describe(books,status(books,tolerance)),
        "last_comparable":last.map(|v|describe(v,"comparable")),"time_reversals":reversals,"outside_tolerance":stale,"comparable":compared}),
    )
}
