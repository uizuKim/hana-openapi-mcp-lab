//! Read only through trading-openapi-secure. Raw account responses never become CLI output.
use crate::input::{
    day, number, parse, read_json, resolve, scaled, string, valid_time, Result, CATALOG, UNIT,
};
use crate::market_session::RULE;
use rusqlite::{Connection, OpenFlags};
use serde_json::{json, Value};
use std::{
    collections::{BTreeMap, BTreeSet},
    env,
    io::{Read, Write},
    path::{Path, PathBuf},
    process::{Command, Stdio},
    thread,
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};
use time::Date;

pub type Query = (String, Value);
type Key = (String, String);
type Bank = BTreeMap<Key, Value>;

pub fn text(n: i128) -> String {
    let sign = if n < 0 { "-" } else { "" };
    let v = n.abs();
    let s = format!("{sign}{}.{:018}", v / UNIT, v % UNIT);
    s.trim_end_matches('0').trim_end_matches('.').to_owned()
}
pub fn numeric(v: &Value) -> Option<i128> {
    if v.is_number() {
        return number(v).ok();
    }
    let s = v.as_str()?;
    if s.len() > 48 {
        return None;
    }
    let raw = s.strip_prefix('-').unwrap_or(s);
    let digits = |a: &str| !a.is_empty() && a.bytes().all(|x| x.is_ascii_digit());
    if !raw
        .split_once('.')
        .map_or_else(|| digits(raw), |(x, y)| digits(x) && digits(y))
    {
        return None;
    }
    scaled(s)
}
fn normalized(v: &Value) -> Result<String> {
    match v {
        Value::Number(_) => number(v).map(text).map_err(|_| "snapshot_invalid"),
        Value::Object(o) => {
            let parts = o
                .iter()
                .map(|(k, val)| Ok(format!("{}:{}", json!(k), normalized(val)?)))
                .collect::<Result<Vec<_>>>()?;
            Ok(format!("{{{}}}", parts.join(",")))
        }
        Value::Array(a) => Ok(format!(
            "[{}]",
            a.iter()
                .map(normalized)
                .collect::<Result<Vec<_>>>()?
                .join(",")
        )),
        _ => Ok(v.to_string()),
    }
}
fn key(q: &Query) -> Result<Key> {
    Ok((q.0.clone(), normalized(&q.1)?))
}
pub type Master = BTreeMap<(String, String), Value>;
fn symbol_code(v: &str) -> bool {
    !v.is_empty() && v.len() <= 20 && v.bytes().all(|x| x.is_ascii_alphanumeric())
}
// @source https://developers.hanaw.com/apis/symbol-master
// @rule 우선주와 해외선물은 주문코드 일부를 잘라 시세코드로 쓸 수 없다.
fn master_index<'a>(rows: impl Iterator<Item = &'a Value>) -> Result<Master> {
    let mut index = Master::new();
    let err = "snapshot_invalid";
    for row in rows {
        let order = string(&row["order_symbol"]);
        let quote = string(&row["quote_symbol"]);
        let spec = &RULE["master_assets"][string(&row["asset"])];
        let length = spec[1].as_u64().ok_or(err)? as usize;
        let venues = row["venues"].as_array().ok_or(err)?;
        if !symbol_code(order)
            || !symbol_code(quote)
            || length > 0 && quote.len() != length
            || venues.is_empty()
            || venues.iter().any(|v| string(v).is_empty())
        {
            return Err(err);
        }
        let key = (string(&spec[0]).to_owned(), order.to_owned());
        if index.insert(key, row.clone()).is_some() {
            return Err(err);
        }
    }
    Ok(index)
}
pub fn local_symbols<'a>(symbols: impl Iterator<Item = &'a str>) -> Master {
    let mut index = Master::new();
    let names = symbols
        .filter(|s| symbol_code(s))
        .collect::<BTreeSet<_>>()
        .into_iter()
        .collect::<Vec<_>>();
    if names.is_empty() {
        return index;
    }
    let Some(exe) = executable("trading-openapi-symbol") else {
        return index;
    };
    for batch in names.chunks(100) {
        let payload = format!("{}\n", batch.join("\n")).into_bytes();
        let Some(raw) = exchange(
            &exe,
            &["--no-config", "preview", "--offline", "--json"],
            payload,
        ) else {
            continue;
        };
        let Ok(data) = std::str::from_utf8(&raw) else {
            continue;
        };
        let Ok(replies) = data.lines().map(parse).collect::<Result<Vec<_>>>() else {
            continue;
        };
        if replies.len() != batch.len() {
            continue;
        }
        for (item, &sym) in replies.iter().zip(batch) {
            if item["ok"] != true || item["query"] != sym || item["cache"]["stale"] != false {
                continue;
            }
            let Some(rows) = item["results"].as_array() else {
                continue;
            };
            // @edge 유사도 검색의 나머지 결과는 매핑에서 제외한다.
            if let Ok(refs) = master_index(rows.iter().filter(|r| r["order_symbol"] == sym)) {
                index.extend(refs);
            }
        }
    }
    index
}
fn domestic_symbol(s: &str) -> bool {
    s.len() == 12
        && s.bytes()
            .all(|v| v.is_ascii_uppercase() || v.is_ascii_digit())
}

// @source https://developers.hanaw.com/apis/symbol-master
// @rule trading-openapi-symbol v1 색인의 갱신 시각과 표준코드를 같은 읽기 전용 트랜잭션에서 확인한다.
fn cached_stocks(path: &Path, codes: &BTreeSet<&str>) -> rusqlite::Result<Master> {
    let db = Connection::open_with_flags(
        path,
        OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NOFOLLOW,
    )?;
    db.busy_timeout(Duration::from_millis(250))?;
    db.execute_batch("PRAGMA trusted_schema=OFF; PRAGMA temp_store=MEMORY; BEGIN")?;
    let mut index = Master::new();
    let checked: i64 = db.query_row("SELECT checked FROM stamp WHERE id=1", [], |r| r.get(0))?;
    let Ok(now) = SystemTime::now().duration_since(UNIX_EPOCH) else {
        return Ok(index);
    };
    if !(0..86400).contains(&(now.as_secs() as i64).saturating_sub(checked)) {
        return Ok(index);
    }
    let mut stmt = db.prepare(
        "SELECT i.asset, i.payload FROM terms t JOIN instrument i ON i.id=t.id
         WHERE t.term=?1 AND i.asset IN ('kr-stock','kr-etf') LIMIT 2",
    )?;
    for &sym in codes {
        let mut matches = stmt.query([sym])?;
        let Some(first) = matches.next()? else {
            continue;
        };
        let asset: String = first.get(0)?;
        let Ok(raw) = first.get::<_, String>(1) else {
            continue;
        };
        if raw.len() > 8192 || matches.next()?.is_some() {
            continue;
        }
        let Ok(row) = parse(&raw) else {
            continue;
        };
        if row["order_symbol"] == sym && row["asset"] == asset {
            if let Ok(found) = master_index(std::iter::once(&row)) {
                index.extend(found);
            }
        }
    }
    Ok(index)
}

// @source https://developers.hanaw.com/apis/symbol-master
// @field order_symbol (string)
// @official 표준종목코드
// @rule 조회에 필요한 국내주식 표준코드만 종목 검색 CLI로 보낸다.
pub fn stock_master(jobs: &[Value]) -> Option<Master> {
    let codes = jobs
        .iter()
        .filter_map(|job| {
            let (path, _, valid) = resolve(string(&job["url"]), false)?;
            let sym = string(&job["body"]["symbol"]);
            (valid && CATALOG[path]["asset"] == "kr-stock" && domestic_symbol(sym)).then_some(sym)
        })
        .collect::<BTreeSet<_>>();
    if codes.is_empty() {
        return Some(Master::new());
    }
    let path = env::home_dir()
        .filter(|x| x.is_absolute())?
        .join(".hana-symbol");
    // A present but unreadable cache must never become an ordinary cache miss.
    match crate::cache_guard::prepare_cache(&path, false) {
        Ok(db) => cached_stocks(&db, &codes).ok(),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
            Some(local_symbols(codes.into_iter()))
        }
        _ => None,
    }
}

pub fn stock_type(master: &Master, symbol: &str) -> Option<&'static str> {
    // @edge KR7은 일반 주식과 ETF가 함께 쓴다. 마스터의 ETF 분류를 우선한다.
    if !domestic_symbol(symbol) {
        return None;
    }
    let info = master.get(&("KS".into(), symbol.into()))?;
    match string(&info["asset"]) {
        "kr-etf" => Some("ETF"),
        "kr-stock" => RULE["stock_classes"][&symbol[..3]].as_str(),
        _ => None,
    }
}

pub fn snapshot(filename: &str) -> Result<(Date, String, Bank, Master)> {
    let o = read_json(filename)?;
    let err = "snapshot_invalid";
    if o.as_object()
        .is_none_or(|x| x.len() != 3 + usize::from(x.contains_key("symbols")))
        || !valid_time(string(&o["as_of_time"]))
    {
        return Err(err);
    }
    let d = day(string(&o["as_of_date"])).ok_or(err)?;
    let rows = o["responses"]
        .as_array()
        .filter(|v| v.len() <= 3000)
        .ok_or(err)?;
    let mut bank = Bank::new();
    for row in rows {
        let url = string(&row["url"]);
        if row.as_object().is_none_or(|x| x.len() != 3)
            || !RULE["reads"][url].is_object()
            || !row["body"].is_object()
            || !row["data"].is_object()
        {
            return Err(err);
        }
        if bank
            .insert(
                (url.to_owned(), normalized(&row["body"])?),
                row["data"].clone(),
            )
            .is_some()
        {
            return Err(err);
        }
    }
    let master = if let Some(s) = o.get("symbols") {
        master_index(
            s.as_array()
                .filter(|rows| rows.len() <= 500)
                .ok_or(err)?
                .iter(),
        )?
    } else {
        Master::new()
    };
    Ok((d, string(&o["as_of_time"]).to_owned(), bank, master))
}

fn executable(name: &str) -> Option<PathBuf> {
    if !matches!(name, "trading-openapi-secure" | "trading-openapi-symbol") {
        return None;
    }
    // Use a sibling of this installed binary or one explicitly pinned directory.
    let dir = match env::var_os("TRADING_OPENAPI_HELPER_DIR") {
        Some(dir) => PathBuf::from(dir),
        None => env::current_exe().ok()?.parent()?.to_owned(),
    };
    if !dir.is_absolute() {
        return None;
    }
    let dir = crate::cache_guard::trusted_dir(&dir, false, true).ok()?;
    if dir.canonicalize().ok()? == env::current_dir().ok()?.canonicalize().ok()? {
        return None;
    }
    let exe = dir.join(format!("{name}{}", env::consts::EXE_SUFFIX));
    crate::cache_guard::check_node(&exe, false, true).ok()?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        if exe.metadata().ok()?.permissions().mode() & 0o111 == 0 {
            return None;
        }
    }
    Some(exe)
}

fn exchange(exe: &Path, args: &[&str], payload: Vec<u8>) -> Option<Vec<u8>> {
    let deadline = Instant::now() + Duration::from_secs(45);
    let mut command = Command::new(exe);
    command.args(args).current_dir(exe.parent()?).env_clear();
    for key in [
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "SYSTEMROOT",
        "WINDIR",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "XDG_RUNTIME_DIR",
        "DBUS_SESSION_BUS_ADDRESS",
    ] {
        if let Some(value) = env::var_os(key) {
            command.env(key, value);
        }
    }
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        command.process_group(0).env("PATH", "/usr/bin:/bin");
    }
    #[cfg(windows)]
    command.env(
        "PATH",
        PathBuf::from(env::var_os("SYSTEMROOT")?).join("System32"),
    );
    let mut child = command
        .env("PYTHONUTF8", "1")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .ok()?;
    let reply = (|| {
        let mut input = child.stdin.take()?;
        let output = child.stdout.take()?;
        let (tx, rx) = std::sync::mpsc::sync_channel(2);
        let sent = tx.clone();
        thread::Builder::new()
            .spawn(move || {
                let done = input.write_all(&payload);
                drop(input);
                let _ = sent.send(done.ok().map(|_| Vec::new()));
            })
            .ok()?;
        thread::Builder::new()
            .spawn(move || {
                let mut buf = Vec::new();
                let read = output.take(crate::input::LIMIT + 1).read_to_end(&mut buf);
                let _ = tx.send(
                    read.ok()
                        .filter(|&n| n as u64 <= crate::input::LIMIT)
                        .map(|_| buf),
                );
            })
            .ok()?;
        let mut data = Vec::new();
        for _ in 0..2 {
            let buf = rx
                .recv_timeout(deadline.saturating_duration_since(Instant::now()))
                .ok()??;
            if !buf.is_empty() {
                data = buf;
            }
        }
        while Instant::now() < deadline {
            if let Some(status) = child.try_wait().ok()? {
                return Some((status.code(), data));
            }
            thread::sleep(Duration::from_millis(5));
        }
        None
    })();
    match reply {
        Some((Some(0 | 1), data)) => Some(data),
        Some(_) => None, // already reaped
        None => {
            // The child remains unreaped, so its process group ID cannot be recycled.
            #[cfg(unix)]
            unsafe {
                libc::kill(-(child.id() as i32), libc::SIGKILL);
            }
            let _ = child.kill();
            let _ = child.wait();
            None
        }
    }
}

fn request(exe: &Path, profile: &str, batch: &[Value]) -> Option<Value> {
    let args = [
        "--no-config",
        "--profile",
        profile,
        "request",
        "--batch",
        "-",
        "--format",
        "json",
        "--mode",
        "async",
        "--jobs",
        "4",
        "--sign",
        "all",
    ];
    let raw = exchange(exe, &args, serde_json::to_vec(batch).ok()?)?;
    let value = parse(std::str::from_utf8(&raw).ok()?).ok()?;
    if value.as_array()?.len() == batch.len() {
        Some(value)
    } else {
        None
    }
}

pub struct Reader {
    profile: String,
    bank: Option<Bank>,
    cache: BTreeMap<Key, Result<Value>>,
    pub count: usize,
    start: Instant,
    failure: Option<&'static str>,
}
impl Reader {
    pub fn new(profile: &str, bank: Option<Bank>, start: Instant) -> Self {
        Self {
            profile: profile.to_owned(),
            bank,
            start,
            cache: BTreeMap::new(),
            count: 0,
            failure: None,
        }
    }
    pub fn get(&self, q: &Query) -> Result<&Value> {
        self.cache
            .get(&key(q)?)
            .ok_or("secure_failed")?
            .as_ref()
            .map_err(|s| *s)
    }
    pub fn fetch<'a>(&mut self, queries: impl IntoIterator<Item = &'a Query>) -> Result<()> {
        let mut seen = BTreeSet::new();
        let mut pending = vec![];
        for q in queries {
            if !RULE["reads"][&q.0].is_object() || q.0.contains("orders/") {
                return Err("usage");
            }
            let k = key(q)?;
            if self.cache.contains_key(&k) || !seen.insert(k.clone()) {
                continue;
            }
            if let Some(bank) = &self.bank {
                let result = bank
                    .get(&k)
                    .ok_or("snapshot_missing")
                    .and_then(|data| approved(&q.0, data));
                self.cache.insert(k, result);
            } else {
                pending.push((k, q));
            }
        }
        if pending.is_empty() {
            return Ok(());
        }
        let exe = executable("trading-openapi-secure");
        if exe.is_none() && self.failure.is_none() {
            self.failure = Some("secure_missing");
        }
        for chunk in pending.chunks(12) {
            if self.start.elapsed() > Duration::from_secs(60) {
                self.failure = Some("observation_expired");
            }
            let mut response = Value::Null;
            if self.failure.is_none() {
                let batch = chunk
                    .iter()
                    .enumerate()
                    .map(|(i, (_, q))| json!({"id":format!("r{i}"),"url":q.0,"body":q.1}))
                    .collect::<Vec<_>>();
                if let Some(value) = request(
                    exe.as_deref().ok_or("secure_missing")?,
                    &self.profile,
                    &batch,
                ) {
                    self.count += value
                        .as_array()
                        .unwrap()
                        .iter()
                        .filter_map(|row| row["attempts"].as_u64())
                        .filter(|n| (1..=2).contains(n))
                        .sum::<u64>() as usize;
                    response = value;
                } else {
                    self.failure = Some("secure_failed");
                }
            }
            for (i, (k, q)) in chunk.iter().enumerate() {
                let row = &response[i];
                let result = if let Some(e) = self.failure {
                    Err(e)
                } else if row["id"] != format!("r{i}")
                    || row["index"].as_u64() != Some(i as u64)
                    || row["product"] != RULE["reads"][&q.0]["product"]
                {
                    Err("secure_failed")
                } else if row["error"] == "product_not_configured" {
                    Err("profile_missing")
                } else if !matches!(row["attempts"].as_u64(), Some(1 | 2))
                    || row["ok"] != true
                    || row["http_status"].as_u64() != Some(200)
                    || !row["error"].is_null()
                    || !row["data"].is_object()
                    || row["code"] != row["data"]["code"]
                {
                    Err("api_rejected")
                } else {
                    approved(&q.0, &row["data"])
                };
                self.cache.insert(k.clone(), result);
            }
        }
        Ok(())
    }
}
fn approved(url: &str, data: &Value) -> Result<Value> {
    if data["code"] == RULE["reads"][url]["code"] {
        return Ok(data.clone());
    }
    Err(match string(&data["code"]) {
        "XB2167" => "XB2167",
        "XB2162" => "XB2162",
        "TS0520" => "TS0520",
        "TS1023" => "TS1023",
        _ => "api_rejected",
    })
}
