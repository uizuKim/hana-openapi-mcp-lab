mod build_info;
mod cache;
mod cache_guard;
mod instruments;
mod preferences;
mod search;
#[cfg(test)]
mod tests;

use crossterm::{
    cursor::{MoveDown, MoveToColumn, MoveUp},
    event::{self, Event, KeyCode, KeyEventKind, KeyModifiers},
    queue,
    terminal::{self, Clear, ClearType},
};
use instruments::ASSETS;
use search::{normalize, search, Filter};
use serde_json::{json, Value};
use std::{
    collections::BTreeMap,
    env,
    io::{self, BufRead, IsTerminal, Write},
    path::PathBuf,
    process::ExitCode,
};
use time::{
    macros::{format_description, offset},
    OffsetDateTime,
};
use unicode_width::{UnicodeWidthChar, UnicodeWidthStr};

const HELP: &str =
    "trading-openapi-symbol search QUERY [--limit 1..100] [--exact] [--asset TYPE] [--market CODE]
trading-openapi-symbol preview [--asset TYPE] [--market CODE]
trading-openapi-symbol update
trading-openapi-symbol status
trading-openapi-symbol config [show [--json]]    검색 조건과 출력 형식 설정
trading-openapi-symbol --version | -V [--json]  버전과 빌드 기준일(KST) 표시
trading-openapi-symbol --no-config COMMAND       저장한 기본값 건너뛰기
Options: --json --offline --cache-dir PATH
Assets: kr-stock kr-etf kr-index kr-future kr-option global-stock global-future fx indicator
Examples: trading-openapi-symbol search 삼성전자 | trading-openapi-symbol search AAPL --market NS
Preview shows up to four hits. For JSON Lines, pipe one query per line.
Update checks at most once per 24 hours. Status reads only the local cache.";

#[derive(Debug)]
pub struct Problem {
    code: &'static str,
    source: Option<String>,
}
impl Problem {
    fn at(code: &'static str, source: &str) -> Self {
        Self {
            code,
            source: Some(source.into()),
        }
    }
}
impl From<&'static str> for Problem {
    fn from(code: &'static str) -> Self {
        Self { code, source: None }
    }
}
impl From<io::Error> for Problem {
    fn from(e: io::Error) -> Self {
        if e.kind() == io::ErrorKind::BrokenPipe {
            "broken_pipe"
        } else {
            "cache_or_input_error"
        }
        .into()
    }
}
impl From<rusqlite::Error> for Problem {
    fn from(_: rusqlite::Error) -> Self {
        "cache_or_input_error".into()
    }
}
pub type Result<T> = std::result::Result<T, Problem>;
type Options = BTreeMap<String, String>;

fn args(argv: &[String]) -> Result<(&str, Options, Filter)> {
    let op = argv.first().ok_or("usage")?.as_str();
    if !matches!(op, "search" | "preview" | "update" | "status") {
        return Err("usage".into());
    }
    let mut opts = Options::new();
    let mut iter = argv.iter().skip(1);
    while let Some(s) = iter.next() {
        if !s.starts_with("--") && op == "search" && !opts.contains_key("query") {
            opts.insert("query".into(), s.clone());
            continue;
        }
        let k = s.strip_prefix("--").ok_or("usage")?;
        if opts.contains_key(k) {
            return Err("usage".into());
        }
        let v = if matches!(k, "json" | "offline") || (k == "exact" && op == "search") {
            "1".into()
        } else if k == "cache-dir"
            || (matches!(op, "search" | "preview") && matches!(k, "asset" | "market"))
            || (op == "search" && k == "limit")
        {
            iter.next()
                .filter(|v| !v.is_empty() && !v.starts_with("--"))
                .ok_or("usage")?
                .clone()
        } else {
            return Err("usage".into());
        };
        opts.insert(k.into(), v);
    }
    if op == "search"
        && opts.get("query").is_none_or(|v| {
            normalize(v).is_empty() || normalize(v).chars().count() > 64 || v.chars().count() > 128
        })
    {
        return Err("invalid_query".into());
    }
    if opts
        .get("asset")
        .is_some_and(|s| !ASSETS.contains(&s.as_str()))
    {
        return Err("invalid_asset".into());
    }
    let market = opts.get("market").map(|s| s.to_ascii_uppercase());
    if market
        .as_ref()
        .is_some_and(|s| s.len() > 12 || !s.bytes().all(|c| c.is_ascii_alphanumeric()))
    {
        return Err("invalid_market".into());
    }
    let raw = opts.get("limit").map_or("4", String::as_str);
    let limit = raw
        .parse::<usize>()
        .ok()
        .filter(|n| (1..=100).contains(n) && n.to_string() == raw)
        .ok_or("invalid_limit")?;
    if op == "update" && opts.contains_key("offline") {
        return Err("usage".into());
    }
    let filter = Filter {
        asset: opts.get("asset").cloned(),
        market,
        limit,
        exact: opts.contains_key("exact"),
    };
    Ok((op, opts, filter))
}

fn stamp(v: &Value) -> String {
    OffsetDateTime::from_unix_timestamp(v.as_i64().unwrap_or(0))
        .ok()
        .and_then(|t| t.checked_to_offset(offset!(+9)))
        .and_then(|t| {
            t.format(format_description!(
                "[year]-[month]-[day] [hour]:[minute]:[second] KST"
            ))
            .ok()
        })
        .unwrap_or_else(|| "?".into())
}

fn match_label(r: &Value) -> &'static str {
    match r["match"].as_str() {
        Some("exact") => "일치",
        Some("prefix") => "앞부분",
        Some("contains") => "포함",
        _ => "유사",
    }
}

fn human(r: &Value) -> String {
    let get = |key: &str| r[key].as_str().unwrap_or("");
    let key = get("asset");
    let asset = match key {
        "kr-stock" => "국내주식",
        "global-stock" => "해외주식",
        "kr-etf" => "ETF",
        "kr-index" => "업종지수",
        "kr-future" => "국내선물",
        "kr-option" => "국내옵션",
        "global-future" => "해외선물",
        "fx" => "환율",
        _ => "지표",
    };
    let market = if key == "global-stock" {
        get("market_name").to_owned()
    } else {
        r["venues"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(Value::as_str)
            .collect::<Vec<_>>()
            .join("/")
    };
    let mut label = get("name").to_string();
    if key == "global-future" {
        label.push(' ');
        label.push_str(get("name_en"))
    }
    let mut parts = vec![
        label,
        format!("{asset} {market}"),
        format!("시세 {}", get("quote_symbol")),
    ];
    if key == "global-stock" {
        parts.push(format!("구독 {}", get("stream_key")))
    }
    if let Some(order) = r["order_symbol"].as_str() {
        parts.push(format!("주문 {order}"))
    }
    parts.push(match_label(r).to_string());
    parts.join(" · ")
}

fn fit(line: &str, w: usize) -> String {
    let mut n = 0;
    line.chars()
        .take_while(|c| {
            n += c.width().unwrap_or(0);
            n <= w
        })
        .collect()
}
/// @edge 폭이 좁으면 주문용 코드를 생략하고, 시세용 코드와 시장을 남긴 채 종목명만 줄인다.
fn preview_line(n: usize, r: &Value, width: usize) -> String {
    let prefix = format!("{n}. ");
    let full = format!("{prefix}{}", human(r));
    if full.width() <= width {
        return full;
    }
    let market = r["venues"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .collect::<Vec<_>>()
        .join("/");
    let code = r["quote_symbol"].as_str().unwrap_or_default();
    let name = r["name"].as_str().unwrap_or_default();
    let key = format!("{market} {code}");
    for tail in [
        format!(" · {key} · {}", match_label(r)),
        format!(" · {key}"),
    ] {
        let room = width.saturating_sub(prefix.len() + tail.width());
        if name.width() <= room {
            return format!("{prefix}{name}{tail}");
        }
        if room >= 8 {
            return format!("{prefix}{}…{tail}", fit(name, room - 1));
        }
    }
    for line in [format!("{prefix}{key}"), key, code.to_owned()] {
        if line.len() <= width {
            return line;
        }
    }
    fit("…", width)
}

fn interactive(lookup: impl Fn(&str) -> Result<Vec<Value>>) -> Result<u8> {
    let mut out = io::stdout().lock();
    writeln!(
        out,
        "종목명·초성·코드로 검색합니다. Enter 또는 Esc로 닫습니다."
    )?;
    terminal::enable_raw_mode().map_err(|_| "terminal_unavailable")?;
    struct Restore;
    impl Drop for Restore {
        fn drop(&mut self) {
            let _ = terminal::disable_raw_mode();
        }
    }
    let _reset = Restore;
    let mut q = String::new();
    write!(out, "\r\n\r\n\r\n\r\n")?;
    queue!(out, MoveUp(4))?;
    let mut code = 0;
    loop {
        let w = usize::from(terminal::size()?.0.saturating_sub(2)).max(1);
        let rows = if normalize(&q).is_empty() {
            vec![]
        } else {
            lookup(&q)?
        };
        let prompt = fit(&format!("> {q}"), w);
        queue!(out, MoveToColumn(0), Clear(ClearType::CurrentLine))?;
        write!(out, "{prompt}")?;
        for i in 0..4 {
            write!(out, "\r\n")?;
            queue!(out, Clear(ClearType::CurrentLine))?;
            if let Some(r) = rows.get(i) {
                write!(out, "{}", preview_line(i + 1, r, w))?;
            } else if i == 0 && !q.is_empty() {
                write!(out, "{}", fit("일치하는 종목이 없습니다.", w))?;
            }
        }
        queue!(out, MoveUp(4), MoveToColumn(0))?;
        write!(out, "{prompt}")?;
        out.flush()?;
        if let Event::Key(k) = event::read()? {
            if k.kind == KeyEventKind::Release {
                continue;
            }
            match k.code {
                KeyCode::Enter | KeyCode::Esc => break,
                KeyCode::Backspace => {
                    q.pop();
                }
                KeyCode::Char('c' | 'd') if k.modifiers.contains(KeyModifiers::CONTROL) => {
                    code = 130;
                    break;
                }
                KeyCode::Char(c) if !c.is_control() && q.chars().count() < 64 => {
                    q.push(c);
                }
                _ => (),
            }
        }
    }
    queue!(out, MoveDown(4), MoveToColumn(0))?;
    write!(out, "\r\n")?;
    Ok(code)
}

fn run() -> Result<u8> {
    let argv: Vec<String> = env::args_os()
        .skip(1)
        .map(|s| s.into_string().map_err(|_| "usage"))
        .collect::<std::result::Result<_, _>>()?;
    if let Some(output) = build_info::version(&argv)? {
        writeln!(io::stdout(), "{output}")?;
        return Ok(0);
    }
    if argv.is_empty() || argv == ["--help"] || argv == ["-h"] {
        writeln!(io::stdout(), "{HELP}")?;
        return Ok(0);
    }
    let Some(argv) = preferences::prepare(argv, None, None)? else {
        return Ok(0);
    };
    let (op, opts, filter) = args(&argv)?;
    let offline = opts.contains_key("offline") || op == "status";
    let as_json = opts.contains_key("json");
    let dir = if let Some(s) = opts.get("cache-dir") {
        PathBuf::from(s)
    } else {
        env::home_dir().ok_or("cache_missing")?.join(".hana-symbol")
    };
    let mut db = cache::connect(&dir, offline)?;
    let mut info = cache::refresh(&mut db, offline, &mut cache::Remote::default(), || {
        OffsetDateTime::now_utc().unix_timestamp()
    })?;
    if info["stale"] == true {
        writeln!(
            io::stderr(),
            "이전 마스터를 사용합니다. 마지막 확인 {} ({})",
            stamp(&info["checked_at"]),
            info["warning"].as_str().unwrap_or("stale")
        )?;
    }
    if matches!(op, "update" | "status") {
        let ok = info.get("warning").is_none();
        if as_json {
            if op == "status" {
                let mut stmt = db
                    .prepare("SELECT source,modified,checked,size FROM archives ORDER BY source")?;
                let sources = stmt
                    .query_map([], |row| {
                        Ok(json!({
                            "file":format!("{}.cod.zip",row.get::<_,String>(0)?),
                            "last_modified":row.get::<_,String>(1)?,
                            "checked_at":row.get::<_,i64>(2)?,
                            "zip_bytes":row.get::<_,usize>(3)?
                        }))
                    })?
                    .collect::<rusqlite::Result<Vec<_>>>()?;
                info["sources"] = json!(sources);
            }
            writeln!(io::stdout(), "{}", json!({"ok":ok,"cache":info}))?;
        } else {
            let total = info["total"].to_string();
            let label = total
                .chars()
                .enumerate()
                .fold(String::new(), |mut acc, (i, c)| {
                    if i > 0 && (total.len() - i).is_multiple_of(3) {
                        acc.push(',')
                    }
                    acc.push(c);
                    acc
                });
            writeln!(
                io::stdout(),
                "{label}개 종목·지표  ·  파일 {}개  ·  다운로드 {}개",
                info["files"],
                info["downloads"]
            )?;
            writeln!(
                io::stdout(),
                "마지막 확인 {} \n다음 확인 {}",
                stamp(&info["checked_at"]),
                stamp(&info["next_check_at"])
            )?;
        }
        return Ok(u8::from(!ok));
    }
    let lookup = |query: &str| -> Result<Vec<Value>> {
        let tx = db.unchecked_transaction()?;
        let result = search(&tx, query, &filter)?;
        tx.rollback()?;
        Ok(result)
    };
    let answer = |q: &str| -> Result<()> {
        let rows = lookup(q)?;
        if as_json || op == "preview" {
            writeln!(
                io::stdout(),
                "{}",
                json!({"ok":true,"query":q,"results":rows,"cache":info})
            )?;
        } else {
            writeln!(
                io::stdout(),
                "마스터 확인 {}  ·  {}건",
                stamp(&info["checked_at"]),
                rows.len()
            )?;
            for (i, r) in rows.iter().enumerate() {
                writeln!(io::stdout(), "{}. {}", i + 1, human(r))?;
            }
            if rows.is_empty() {
                writeln!(io::stdout(), "일치하는 종목이 없습니다.")?;
            }
        }
        io::stdout().flush()?;
        Ok(())
    };
    if op == "search" {
        answer(&opts["query"])?
    } else if io::stdin().is_terminal() && io::stdout().is_terminal() && !as_json {
        return interactive(lookup);
    } else {
        for line in io::stdin().lock().lines() {
            let line = line?;
            if line.trim().is_empty() {
                continue;
            }
            if let Err(e) = answer(&line) {
                if e.code != "invalid_query" {
                    return Err(e);
                }
                writeln!(io::stdout(), "{}", json!({"ok":false,"error":e.code}))?;
            }
        }
    }
    Ok(0)
}
fn main() -> ExitCode {
    match run() {
        Ok(code) => ExitCode::from(code),
        Err(e) if e.code == "interrupted" => ExitCode::from(130),
        Err(e) if e.code == "broken_pipe" => ExitCode::FAILURE,
        Err(e) => {
            let _ = writeln!(
                io::stderr(),
                "{}",
                json!({"ok":false,"error":e.code,"source":e.source})
            );
            ExitCode::from(2)
        }
    }
}
