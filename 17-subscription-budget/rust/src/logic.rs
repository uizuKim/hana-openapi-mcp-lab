//! 구독 한도 계산
//!
//! @source https://developers.hanaw.com/apis/rate-limit    (2026-12-28)
//! @source https://developers.hanaw.com/apis/websocket-guide    (2026-12-28)
//! @source https://developers.hanaw.com/apis/domestic-stock/websocket/trades/krx  domestic.stocks.trades.krx  (2026-12-28)
//! @field body.subscribe.symbols (array[string])
//! @official 종목코드 목록(단축코드, 6자리).
//! @source https://developers.hanaw.com/apis/domestic-stock/websocket/orderbook/krx  domestic.stocks.orderbook.krx  (2026-12-28)
//! @field body.subscribe.channel (string)
//! @official 채널 식별자(고정값).
//! @source https://developers.hanaw.com/apis/domestic-stock/websocket/orderbook/nxt  domestic.stocks.orderbook.nxt  (2026-12-28)
//! @rule 종목과 채널의 중복을 제거한 뒤 연결당 30건씩 배치합니다. 같은 연결에서는 구독 요청 사이에 550ms를 두도록 제안합니다.
//! @edge 이미 쓰는 연결 수를 반영하고 남은 용량을 넘는 조합은 미배정으로 집계합니다. 네트워크 연결은 열지 않습니다.
use super::{json, R, V};
use std::collections::HashSet;
const CHANNELS: [&str; 3] = [
    "domestic.stocks.trades.krx",
    "domestic.stocks.orderbook.krx",
    "domestic.stocks.orderbook.nxt",
];
const CAPACITY: usize = 30;
const INTERVAL_MS: usize = 550;

fn plan(req: &V, available: usize) -> R<V> {
    let syms = req["symbols"].as_array().ok_or("invalid_data")?;
    let chans = req["channels"].as_array().ok_or("invalid_data")?;
    if !(1..=120).contains(&syms.len()) || !(1..=12).contains(&chans.len()) {
        return Err("invalid_data");
    }
    let raw = syms.len() * chans.len();
    let mut seen = HashSet::new();
    let mut symbols = vec![];
    for v in syms {
        let s = v.as_str().ok_or("invalid_symbol")?;
        if s.len() != 6 || !s.bytes().all(|b| b.is_ascii_digit()) {
            return Err("invalid_symbol");
        }
        if seen.insert(s) {
            symbols.push(s)
        }
    }
    let mut channels = vec![];
    for v in chans {
        let ch = v.as_str().ok_or("invalid_argument")?;
        if !CHANNELS.contains(&ch) {
            return Err("invalid_argument");
        }
        if !channels.contains(&ch) {
            channels.push(ch)
        }
    }
    let count = symbols.len() * channels.len();
    let mut assigned = 0;
    let mut connections: Vec<V> = vec![];
    // @rule 한 연결에서 같은 채널을 구독하는 종목은 메시지 하나로 묶는다.
    for ch in channels {
        let mut at = 0;
        while at < symbols.len() && assigned < available * CAPACITY {
            let used = assigned % CAPACITY;
            if used == 0 {
                connections.push(json!({"connection":connections.len()+1,"messages":[]}))
            }
            let item = connections.last_mut().ok_or("invalid_data")?;
            let take = (CAPACITY - used).min(symbols.len() - at);
            let msgs = item["messages"].as_array_mut().ok_or("invalid_data")?;
            msgs.push(json!({"send_after_ms":msgs.len()*INTERVAL_MS,"channel":ch,"symbols":&symbols[at..at+take]}));
            item["used"] = json!(used + take);
            assigned += take;
            at += take;
        }
    }
    Ok(
        json!({"subscriptions":count,"deduplicated":raw-count,"required_connections":count.div_ceil(CAPACITY),
        "fits":assigned==count,"unassigned":count-assigned,"connections":connections}),
    )
}

pub fn analyze(opts: &V, data: &V) -> R<V> {
    let requests = match data.get("plans") {
        None => std::slice::from_ref(opts),
        Some(x) => x.as_array().ok_or("invalid_data")?.as_slice(),
    };
    if !(1..=10000).contains(&requests.len()) {
        return Err("invalid_data");
    }
    let available = opts["available_connections"]
        .as_u64()
        .ok_or("invalid_data")? as usize;
    let show = opts["show"].as_u64().ok_or("invalid_data")? as usize;
    let mut overflow = 0;
    let mut plans = vec![];
    for request in requests {
        let result = plan(request, available)?;
        if result["fits"] == false {
            overflow += 1
        }
        if plans.len() < show {
            plans.push(result)
        }
    }
    Ok(json!({"checked":requests.len(),"overflow":overflow,"plans":plans}))
}
