use crate::{
    auth::{Manager, Session},
    client::Https,
    limits::Limits,
    protocol::{decode, PRODUCTS},
    socket::{self, Socket},
    subscriptions::{catalog, Link},
    vault::Native,
    Options, Result,
};
use ring::rand::{SecureRandom, SystemRandom};
use serde_json::{json, Value};
use std::{
    collections::{BTreeMap, BTreeSet},
    io::{self, Write},
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc, Mutex,
    },
    thread,
    time::{Duration, Instant},
};

const SPACING: Duration = Duration::from_millis(550);
const CHECK_TOKEN: Duration = Duration::from_secs(30);
const STABLE: Duration = Duration::from_secs(60);
type Pair = (String, String);
type Active = BTreeMap<String, BTreeSet<String>>;
fn millis() -> i64 {
    (time::OffsetDateTime::now_utc().unix_timestamp_nanos() / 1_000_000) as i64
}

fn extend(mut base: Value, info: Value) -> Value {
    if let (Some(fields), Value::Object(extra)) = (base.as_object_mut(), info) {
        fields.extend(extra)
    }
    base
}

/// @source https://developers.hanaw.com/apis/websocket-guide
/// @field header.authorization (string)
/// @rule 메시지마다 Bearer 토큰을 넣는다. 토큰만 교체할 때는 body를 비운다.
fn envelope(session: &Session, body: Value) -> String {
    json!({"header":{"authorization":format!("Bearer {}",session.token.access_token)},"body":body})
        .to_string()
}

struct Tick {
    row: Value,
    pair: Pair,
    field: &'static str,
}
fn message(raw: &str) -> Result<Option<Value>> {
    if raw.len() > 1024 * 1024 {
        return Err("invalid_frame".into());
    }
    let msg = decode(raw.as_bytes()).map_err(|_| "invalid_frame")?;
    if !msg.is_object() {
        return Err("invalid_frame".into());
    }
    match msg["type"].as_str() {
        Some("error") => {
            let e = &msg["error"]["code"];
            let code = match e.as_str() {
                Some("EGW00121") => "EGW00121",
                Some("10011") => "10011",
                _ if e.as_u64() == Some(10011) => "10011",
                Some("EGW00311") => "EGW00311",
                Some("EWS10003") => "EWS10003",
                Some("ESW10003") => "ESW10003",
                Some("EWS10005") => "EWS10005",
                _ => "stream_rejected",
            };
            return Err(code.into());
        }
        Some("message") => (),
        _ => return Ok(None),
    }
    Ok(Some(msg))
}

fn parse_frame(msg: &Value, active: &Active, session: &Session) -> Result<Option<Tick>> {
    // @rule 현재 연결에서 요청한 종목과 채널만 받는다. 시세 필드의 소수점과 선행 0을 보존한다.
    let Some(name) = msg["channel"].as_str() else {
        return Ok(None);
    };
    let Some(keys) = active.get(name) else {
        return Ok(None);
    };
    let Some(rule) = catalog().channels.get(name) else {
        return Ok(None);
    };
    let field = rule.field();
    let Some(key) = msg[field].as_str().filter(|v| keys.contains(*v)) else {
        return Ok(None);
    };
    let data = select_fields(
        msg,
        session,
        catalog().schemas[rule.schema].iter().map(String::as_str),
    )?;
    Ok(Some(Tick {
        row: json!({"type":"message","channel":name,(field):key,"data":data}),
        field,
        pair: (name.into(), key.into()),
    }))
}

pub(crate) fn select_fields<'a>(
    msg: &Value,
    session: &Session,
    fields: impl Iterator<Item = &'a str>,
) -> Result<serde_json::Map<String, Value>> {
    let body = msg["data"].as_object().ok_or("invalid_frame")?;
    let mut data = serde_json::Map::new();
    for label in fields {
        if let Some(value) = body.get(label) {
            let text = value.as_str().ok_or("invalid_frame")?;
            if text.chars().count() > 256 || text.bytes().any(|b| b.is_ascii_control()) {
                return Err("invalid_frame".into());
            }
            if text.to_ascii_lowercase().contains("bearer ")
                || [
                    &session.token.access_token,
                    &session.cred.client_id,
                    &session.cred.client_secret,
                ]
                .iter()
                .any(|s| text.contains(s.as_str()))
            {
                return Err("sensitive_frame".into());
            }
            data.insert(label.to_owned(), value.clone());
        }
    }
    if data.is_empty() {
        return Err("invalid_frame".into());
    }
    Ok(data)
}

struct Sinks {
    out: Box<dyn Write + Send>,
    err: Box<dyn Write + Send>,
    count: u64,
}
impl Sinks {
    fn write(to: &mut dyn Write, row: Value) -> Result<()> {
        writeln!(to, "{row}")
            .and_then(|_| to.flush())
            .map_err(|_| "output_failed".into())
    }
}

pub struct Feed {
    sinks: Mutex<Sinks>,
    stop: AtomicBool,
    interrupted: Arc<AtomicBool>,
    failed: AtomicBool,
    end: Option<Instant>,
    limit: u64,
    retry: bool,
}
impl Feed {
    pub fn new(opts: &Options, out: Box<dyn Write + Send>, err: Box<dyn Write + Send>) -> Self {
        let seconds = opts.get("--seconds").and_then(|v| v.parse::<u64>().ok());
        Self {
            sinks: Mutex::new(Sinks { out, err, count: 0 }),
            stop: AtomicBool::new(false),
            interrupted: Arc::new(AtomicBool::new(false)),
            failed: AtomicBool::new(false),
            end: seconds.map(|s| Instant::now() + Duration::from_secs(s)),
            limit: opts
                .get("--max-events")
                .and_then(|v| v.parse().ok())
                .unwrap_or(0),
            retry: !opts.contains_key("--no-reconnect"),
        }
    }
    fn remaining(&self) -> Duration {
        self.end.map_or(Duration::MAX, |t| {
            t.saturating_duration_since(Instant::now())
        })
    }
    fn stopped(&self) -> bool {
        self.stop.load(Ordering::SeqCst) || self.interrupted.load(Ordering::SeqCst)
    }
    fn done(&self) -> bool {
        self.stopped() || self.remaining().is_zero()
    }
    fn report(&self, event: &str, info: Value) -> Result<()> {
        if event == "error" {
            self.failed.store(true, Ordering::SeqCst)
        }
        let row = extend(json!({"event":event,"at_ms":millis()}), info);
        let mut sinks = self.sinks.lock().map_err(|_| "lock_failed")?;
        Sinks::write(&mut sinks.err, row)
    }
    fn emit(&self, row: Value, first: Option<Value>) -> Result<bool> {
        let mut sinks = self.sinks.lock().map_err(|_| "lock_failed")?;
        if self.done() {
            return Ok(false);
        }
        if let Some(v) = first {
            Sinks::write(&mut sinks.err, v)?
        }
        Sinks::write(&mut sinks.out, row)?;
        sinks.count += 1;
        if self.limit > 0 && sinks.count >= self.limit {
            self.stop.store(true, Ordering::SeqCst)
        }
        Ok(true)
    }
    pub fn finish(&self) -> Result<u8> {
        let messages = self.sinks.lock().map_err(|_| "lock_failed")?.count;
        let code = if self.interrupted.load(Ordering::SeqCst) {
            130
        } else {
            u8::from(self.failed.load(Ordering::SeqCst))
        };
        self.report("summary", json!({"messages":messages,"ok":code==0}))?;
        Ok(code)
    }
}

/// Account streams have no symbol key. Only their live receiver set determines
/// the required channels, including when restoring a connection.
pub(crate) trait FillSink: Sync {
    fn wanted(&self) -> Vec<&'static str>;
    fn notice(&self, event: &str, info: Value);
    fn deliver(&self, channel: &str, msg: &Value, session: &Session) -> Result<()>;
}

#[derive(Clone, Copy)]
enum Target<'a> {
    Quotes(&'a Feed, &'a Link),
    Fills(&'a dyn FillSink),
}
impl Target<'_> {
    fn done(self) -> bool {
        match self {
            Self::Quotes(f, _) => f.done(),
            Self::Fills(f) => f.wanted().is_empty(),
        }
    }
    fn retry(self) -> bool {
        match self {
            Self::Quotes(f, _) => f.retry,
            Self::Fills(_) => true,
        }
    }
    fn remaining(self) -> Duration {
        match self {
            Self::Quotes(f, _) => f.remaining(),
            Self::Fills(_) => Duration::MAX,
        }
    }
    fn wait(self, delay: Duration) {
        let until = Instant::now() + delay;
        while !self.done() && Instant::now() < until {
            thread::sleep(
                until
                    .saturating_duration_since(Instant::now())
                    .min(Duration::from_millis(50))
                    .min(self.remaining()),
            );
        }
    }
}

pub struct Worker<'a> {
    target: Target<'a>,
    manager: &'a Manager<'a>,
    generation: usize,
    attempts: usize,
    opened: Option<Instant>,
    sent: usize,
    check_token: Duration,
    lost: BTreeMap<Pair, i64>,
    seen: BTreeSet<Pair>,
    last: BTreeMap<Pair, i64>,
}
impl<'a> Worker<'a> {
    pub fn new(feed: &'a Feed, link: &'a Link, manager: &'a Manager<'a>) -> Self {
        Self::with_target(Target::Quotes(feed, link), manager)
    }
    pub(crate) fn fills(sink: &'a dyn FillSink, manager: &'a Manager<'a>) -> Self {
        Self::with_target(Target::Fills(sink), manager)
    }
    fn with_target(target: Target<'a>, manager: &'a Manager<'a>) -> Self {
        Self {
            target,
            manager,
            generation: 0,
            attempts: 0,
            opened: None,
            sent: 0,
            check_token: CHECK_TOKEN,
            lost: BTreeMap::new(),
            seen: BTreeSet::new(),
            last: BTreeMap::new(),
        }
    }
    fn ident(&self) -> Value {
        let connection = match self.target {
            Target::Quotes(_, link) => link.connection,
            Target::Fills(_) => 1,
        };
        json!({"product":self.manager.product,"connection":connection,"generation":self.generation})
    }
    fn report(&self, event: &str, info: Value) -> Result<()> {
        let info = extend(self.ident(), info);
        match self.target {
            Target::Quotes(feed, _) => feed.report(event, info),
            Target::Fills(sink) => {
                sink.notice(event, info);
                Ok(())
            }
        }
    }

    fn handle(&mut self, feed: &Feed, tick: Tick, stamp: i64) -> Result<()> {
        let first=(!self.seen.contains(&tick.pair)).then(||{
            let mut info=extend(self.ident(),json!({"event":"first_message","at_ms":stamp,"channel":tick.pair.0,(tick.field):tick.pair.1}));
            if let Some(prev)=self.last.get(&tick.pair){
                info=extend(info,json!({"event":"resumed","last_received_at_ms":prev,"disconnected_at_ms":self.lost.get(&tick.pair)}));
            }
            info
        });
        let row = extend(
            extend(tick.row, self.ident()),
            json!({"received_at_ms":stamp}),
        );
        if feed.emit(row, first)? {
            self.lost.remove(&tick.pair);
            self.last.insert(tick.pair.clone(), stamp);
            self.seen.insert(tick.pair);
        }
        Ok(())
    }

    fn connected(&mut self, mut socket: impl Socket, session: &mut Session) -> Result<()> {
        self.generation += 1;
        self.opened = Some(Instant::now());
        self.report("connected", json!({}))?;
        let mut active = Active::new();
        let mut next_send = Instant::now();
        let mut check_at = next_send + self.check_token;
        let mut check_registration_at = next_send;
        loop {
            let wanted = match self.target {
                Target::Quotes(f, _) if f.done() => break,
                Target::Quotes(_, _) => vec![],
                Target::Fills(sink) => {
                    if Instant::now() >= check_registration_at {
                        self.manager.check_registration(&session.identity)?;
                        check_registration_at = Instant::now() + Duration::from_millis(500);
                    }
                    let names = sink.wanted();
                    if names.is_empty() && active.is_empty() {
                        break;
                    }
                    names
                }
            };
            let now = Instant::now();
            if now >= next_send {
                let remove = matches!(self.target, Target::Fills(_))
                    .then(|| {
                        active
                            .keys()
                            .find(|k| !wanted.contains(&k.as_str()))
                            .cloned()
                    })
                    .flatten();
                if let Some(name) = remove {
                    socket.send(envelope(session, json!({"unsubscribe":{"channel":name}})))?;
                    next_send = Instant::now() + SPACING;
                    active.remove(&name);
                    self.report("unsubscribe_sent", json!({"channel":name}))?;
                    continue;
                } else if now >= check_at {
                    let fresh = self.manager.session(false, None)?;
                    check_at = Instant::now() + self.check_token;
                    if self.target.done() {
                        break;
                    }
                    if fresh.token.access_token != session.token.access_token {
                        socket.send(envelope(&fresh, json!({})))?;
                        *session = fresh;
                        next_send = Instant::now() + SPACING;
                        self.report("token_updated", json!({}))?;
                    }
                } else if let Target::Fills(_) = self.target {
                    if let Some(name) = wanted.iter().find(|n| !active.contains_key(**n)) {
                        let sub = json!({"channel":name});
                        socket.send(envelope(session, json!({"subscribe":sub})))?;
                        next_send = Instant::now() + SPACING;
                        active.insert((*name).to_owned(), BTreeSet::new());
                        self.report("subscription_sent", sub)?;
                    }
                } else if let Some(sub) = match self.target {
                    Target::Quotes(_, link) => link.subscriptions.get(self.sent),
                    Target::Fills(_) => None,
                } {
                    socket.send(envelope(session, json!({"subscribe":sub})))?;
                    next_send = Instant::now() + SPACING;
                    self.sent += 1;
                    let channel = sub["channel"].as_str().ok_or("invalid_subscription")?;
                    let key = &catalog().channels[channel].key;
                    let values = sub[key]
                        .as_array()
                        .ok_or("invalid_subscription")?
                        .iter()
                        .filter_map(Value::as_str)
                        .map(str::to_owned)
                        .collect();
                    active.insert(channel.to_owned(), values);
                    self.report("subscription_sent", sub.clone())?;
                }
            }
            let due = match self.target {
                Target::Quotes(_, link) if self.sent < link.subscriptions.len() => next_send,
                Target::Fills(_) if now < next_send => next_send,
                _ => check_at,
            };
            let timeout = self.target.remaining().min(Duration::from_millis(100)).min(
                due.saturating_duration_since(Instant::now())
                    .max(Duration::from_millis(1)),
            );
            if timeout.is_zero() {
                continue;
            }
            if let Some(raw) = socket.poll(timeout)? {
                let stamp = millis();
                let Some(msg) = message(&raw)? else { continue };
                match self.target {
                    Target::Quotes(feed, _) => {
                        if let Some(tick) = parse_frame(&msg, &active, session)? {
                            self.handle(feed, tick, stamp)?;
                        }
                    }
                    Target::Fills(sink) => {
                        if let Some(name) = msg["channel"]
                            .as_str()
                            .filter(|name| active.contains_key(*name))
                        {
                            sink.deliver(name, &msg, session)?;
                        }
                    }
                }
            }
        }
        Ok(())
    }
    #[cfg(test)]
    pub fn check_every(&mut self, interval: Duration) {
        self.check_token = interval;
    }

    pub fn work<S: Socket>(&mut self, mut dial: impl FnMut(Duration) -> Result<S>) -> Result<()> {
        let mut short = 0;
        let mut renewed = false;
        let mut completed = false;
        let mut delay = 1u64;
        while !self.target.done() {
            self.opened = None;
            self.seen.clear();
            self.sent = 0;
            let mut session = self.manager.session(false, None)?;
            if self.target.done() {
                break;
            }
            self.attempts += 1;
            let result = dial(self.target.remaining().min(Duration::from_secs(8)))
                .and_then(|s| self.connected(s, &mut session));
            let reason = match result {
                Ok(()) => {
                    completed = true;
                    break;
                }
                Err(_) if matches!(self.target, Target::Fills(_)) && self.target.done() => break,
                Err(e) if matches!(e.code, "disconnected" | "EGW00121") => e.code,
                Err(e) => return Err(e),
            };
            let stable = self.opened.is_some_and(|t| t.elapsed() >= STABLE);
            if stable {
                renewed = false;
            }
            if self.opened.is_some() {
                let lost = millis();
                for pair in self.last.keys() {
                    self.lost.entry(pair.clone()).or_insert(lost);
                }
                self.report(
                    "disconnected",
                    json!({"reason":reason,"disconnected_at_ms":lost}),
                )?;
            }
            if reason == "EGW00121" {
                let stop = renewed || !self.target.retry();
                self.manager.invalidate(&session.token.access_token, stop)?;
                if stop {
                    return Err("token_rejected".into());
                }
                renewed = true;
            }
            if !self.target.retry() {
                return Err("disconnected".into());
            }
            if stable || !self.seen.is_empty() {
                delay = 1;
                short = 0;
            } else if self.opened.is_some() {
                short += 1;
                if short >= 10 {
                    return Err("reconnect_limit".into());
                }
            }
            let mut bytes = [0; 2];
            SystemRandom::new()
                .fill(&mut bytes)
                .map_err(|_| "random_unavailable")?;
            let wait_ms = delay * 1000 + u64::from(u16::from_le_bytes(bytes)) % 1000;
            self.report("reconnecting", json!({"reason":reason,"wait_ms":wait_ms}))?;
            self.target.wait(Duration::from_millis(wait_ms));
            delay = (delay * 2).min(30);
        }
        if let Target::Quotes(feed, link) = self.target {
            if !feed.stopped() && (!completed || self.sent < link.subscriptions.len()) {
                return Err("stream_incomplete".into());
            }
        }
        Ok(())
    }

    fn run(&mut self) {
        let Target::Quotes(feed, _) = self.target else {
            return;
        };
        if let Err(e) = self.work(socket::open) {
            if e.code == "output_failed"
                || self
                    .report("error", json!({"error":e.code,"attempts":self.attempts}))
                    .is_err()
            {
                feed.failed.store(true, Ordering::SeqCst);
                feed.stop.store(true, Ordering::SeqCst);
            }
        }
    }
}

pub fn run(profile: &str, opts: &Options, links: &[Link]) -> Result<u8> {
    let limits = Limits::new()?;
    let http = Https::new()?;
    let feed = Feed::new(opts, Box::new(io::stdout()), Box::new(io::stderr()));
    let signal = feed.interrupted.clone();
    ctrlc::set_handler(move || signal.store(true, Ordering::SeqCst))
        .map_err(|_| "signal_unavailable")?;
    let mut managers = BTreeMap::new();
    let mut jobs = Vec::new();
    for p in PRODUCTS {
        let group: Vec<_> = links.iter().filter(|link| link.product == p).collect();
        if group.is_empty() {
            continue;
        }
        let m = Manager::for_product(profile, p, &Native, &limits, &http)?;
        match m.stream_key().and_then(|k| limits.streams(&k, group.len())) {
            Ok(slots) => {
                jobs.extend(group.into_iter().zip(slots));
                managers.insert(p, m);
            }
            Err(e) => {
                let error = if e.code == "not_configured" {
                    "product_not_configured"
                } else {
                    e.code
                };
                for link in group {
                    feed.report(
                        "error",
                        extend(json!(link), json!({"attempts":0,"error":error})),
                    )?;
                }
            }
        }
    }
    thread::scope(|scope| {
        for (link, slot) in jobs {
            if let Some(m) = managers.get(link.product) {
                let mut worker = Worker::new(&feed, link, m);
                scope.spawn(move || {
                    let _slot = slot;
                    worker.run()
                });
            }
        }
    });
    feed.finish()
}
