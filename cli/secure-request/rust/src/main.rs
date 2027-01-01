mod auth;
#[cfg(test)]
mod bench;
mod build_info;
mod client;
mod engine;
mod key_editor;
mod limits;
mod preferences;
mod protocol;
mod socket;
mod stream;
mod subscriptions;
#[cfg(test)]
mod tests;
mod vault;

use auth::{valid_profile, Manager};
#[cfg(test)]
use client::request;
use client::{execute, missing, Https, Post};
use limits::Limits;
#[cfg(test)]
use protocol::parse_jobs;
use protocol::{parse_jobs_for, product_code, Job, MAX_INPUT, PRODUCTS};
use ring::rand::{SecureRandom, SystemRandom};
use serde_json::{json, Value};
use std::{
    collections::BTreeMap,
    fs::File,
    io::{self, BufRead, IsTerminal, Read, Write},
    process::ExitCode,
};
use vault::{Native, Vault};

#[derive(Debug, Clone, Copy)]
pub struct ErrCode {
    code: &'static str,
    index: Option<usize>,
}
impl ErrCode {
    fn at(code: &'static str, index: usize) -> Self {
        Self {
            code,
            index: Some(index),
        }
    }
}
impl From<&'static str> for ErrCode {
    fn from(code: &'static str) -> Self {
        Self { code, index: None }
    }
}
type Result<T> = std::result::Result<T, ErrCode>;

const HELP: &str = "trading-openapi-secure [--profile NAME] COMMAND
  --version | -V [--json]               버전과 빌드 기준일(KST) 표시
  engine start [--grants-stdin] [--allow-order]   Read one grants JSON line. Default: status and preview only.
  engine status | engine stop --auth-stdin      Read the client token on its own stdin line
  fills --list
  fills --channel NAME [--auth-stdin] [--product CODE] [--seconds N] [--max-events N] [--dry-run]
                                        Receive only live fills via the engine (JSONL)
  config [show [--json]]                프로필별 요청 설정과 앱 키 관리
  --no-config COMMAND                   저장한 일반 설정 건너뛰기
  configure --product CODE [--replace]  Save credentials from a terminal
  status [--product CODE]               Inspect local accounts and token expiry
  token --product CODE [--force]        Reuse or issue a token, print metadata only
  forget --product CODE --yes           Remove one account and its cached token
  migrate --product CODE [--from-profile NAME] --yes  Assign a v0.1 key to a product
  stream --list [--product CODE]
  stream (--batch FILE | --channel NAME (--symbols A,B | --industry-codes A,B | --markets A,B))
         [--product CODE] [--seconds N] [--max-events N] [--no-reconnect] [--dry-run]
         Quote data on stdout, connection events on stderr. Both use JSON Lines.
  request (--url PATH --body FILE | --batch FILE)
          [--mode sync|async] [--jobs 1..10] [--format json|jsonl]
          [--product CODE] [--sign all|required] [--dry-run] [--allow-order] [--engine [--auth-stdin]]
Codes: 010 stocks, 210 domestic derivatives, 220 overseas derivatives.
Requests select the product by URL. The common account history route requires a code.
Use - for piped UTF-8 JSON. Defaults: profile default, sync, 4 async workers, json, all.
Orders require interactive confirmation. A successful HTTP response does not imply a fill.";

type Options<'a> = BTreeMap<&'a str, &'a str>;
fn parse_args(args: &[String]) -> Result<(&str, Options<'_>)> {
    let mut iter = args.iter().map(String::as_str);
    let cmd = iter.next().ok_or("usage")?;
    let allowed: &[&str] = match cmd {
        "configure" => &["--replace"],
        "token" => &["--force"],
        "forget" => &["--yes"],
        "migrate" => &["--yes", "--from-profile"],
        "status" => &[],
        "stream" => subscriptions::STREAM_OPTIONS,
        "fills" => &[
            "--auth-stdin",
            "--list",
            "--channel",
            "--seconds",
            "--max-events",
            "--dry-run",
        ],
        "request" => &[
            "--auth-stdin",
            "--engine",
            "--url",
            "--body",
            "--batch",
            "--mode",
            "--jobs",
            "--format",
            "--sign",
            "--dry-run",
            "--allow-order",
        ],
        _ => return Err("usage".into()),
    };
    let mut opts = Options::new();
    while let Some(k) = iter.next() {
        if (k != "--product" && !allowed.contains(&k)) || opts.contains_key(k) {
            return Err("usage".into());
        }
        let value = if matches!(
            k,
            "--replace"
                | "--engine"
                | "--auth-stdin"
                | "--yes"
                | "--force"
                | "--dry-run"
                | "--allow-order"
                | "--list"
                | "--no-reconnect"
        ) {
            "1"
        } else {
            iter.next()
                .filter(|v| !v.is_empty() && !v.starts_with("--"))
                .ok_or("usage")?
        };
        opts.insert(k, value);
    }
    if opts
        .get("--from-profile")
        .is_some_and(|s| !valid_profile(s))
    {
        return Err("invalid_profile".into());
    }
    if let Some(code) = opts.get("--product") {
        product_code(code)?;
    } else if !matches!(cmd, "status" | "request" | "stream" | "fills") {
        return Err("product_required".into());
    }
    if matches!(cmd, "forget" | "migrate") && !opts.contains_key("--yes") {
        return Err("confirmation_required".into());
    }
    if cmd == "request" {
        let source = (
            opts.contains_key("--url"),
            opts.contains_key("--body"),
            opts.contains_key("--batch"),
        );
        if !matches!(source, (true, true, false) | (false, false, true))
            || !matches!(opts.get("--mode").copied(), None | Some("sync" | "async"))
            || !matches!(opts.get("--format").copied(), None | Some("json" | "jsonl"))
            || !matches!(opts.get("--sign").copied(), None | Some("all" | "required"))
            || opts.get("--jobs").is_some_and(|v| {
                opts.get("--mode") != Some(&"async")
                    || !matches!(
                        *v,
                        "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "9" | "10"
                    )
            })
        {
            return Err("usage".into());
        }
    }
    Ok((cmd, opts))
}

fn read_input(path: &str) -> Result<Vec<u8>> {
    let input: Box<dyn Read> = if path == "-" {
        if io::stdin().is_terminal() {
            return Err("pipe_required".into());
        }
        Box::new(io::stdin())
    } else {
        Box::new(File::open(path).map_err(|_| "input_unavailable")?)
    };
    let mut raw = Vec::new();
    input
        .take(MAX_INPUT as u64 + 1)
        .read_to_end(&mut raw)
        .map_err(|_| "input_unavailable")?;
    Ok(raw)
}
fn read_jobs(opts: &Options) -> Result<(Vec<Job>, Vec<u8>)> {
    let path = opts
        .get("--batch")
        .or_else(|| opts.get("--body"))
        .copied()
        .ok_or("usage")?;
    let raw = read_input(path)?;
    let jobs = parse_jobs_for(
        &raw,
        opts.get("--url").copied(),
        opts.get("--product").copied(),
    )?;
    if path != "-"
        && jobs.iter().any(|j| {
            j.body["account_password"]
                .as_str()
                .is_some_and(|p| !p.is_empty())
        })
    {
        return Err("password_requires_pipe".into());
    }
    Ok((jobs, raw))
}

fn confirmation_body(job: &Job) -> Result<String> {
    // Parse the validated body again without rounding prices through f64.
    let mut fields: BTreeMap<String, &serde_json::value::RawValue> =
        serde_json::from_slice(&job.payload).map_err(|_| "invalid_field")?;
    fields.remove("account_password");
    let text = serde_json::to_string(&fields).map_err(|_| "invalid_field")?;
    Ok(text
        .chars()
        .map(|c| {
            if c.is_ascii() && !c.is_ascii_control() {
                c.to_string()
            } else {
                c.encode_utf16(&mut [0; 2])
                    .iter()
                    .map(|u| format!("\\u{u:04x}"))
                    .collect()
            }
        })
        .collect())
}

fn confirm(profile: &str, jobs: &[Job]) -> Result<()> {
    if !io::stderr().is_terminal() {
        return Err("terminal_required".into());
    }
    for job in jobs.iter().filter(|j| j.order) {
        let text = confirmation_body(job)?;
        eprintln!(
            "[{profile} / {} #{}] {} {text}",
            job.product, job.index, job.path
        );
    }
    confirm_phrase("Submit the orders above?")
}

fn confirm_phrase(prompt: &str) -> Result<()> {
    if !io::stderr().is_terminal() {
        return Err("terminal_required".into());
    }
    // @rule 확인 문구는 주문 본문과 독립적으로 매번 새로 만든다.
    let mut random = [0u8; 5];
    SystemRandom::new()
        .fill(&mut random)
        .map_err(|_| "random_unavailable")?;
    let phrase = format!(
        "SEND {}",
        random
            .iter()
            .map(|byte| format!("{byte:02x}"))
            .collect::<String>()
    );
    eprintln!("{prompt} Type {phrase} to proceed.");
    let path = if cfg!(windows) { "CONIN$" } else { "/dev/tty" };
    let tty = File::open(path).map_err(|_| "terminal_required")?;
    if !tty.is_terminal() {
        return Err("terminal_required".into());
    }
    let mut line = String::new();
    io::BufReader::new(tty.take(64))
        .read_line(&mut line)
        .map_err(|_| "terminal_required")?;
    if line.trim_end_matches(['\r', '\n']) != phrase {
        return Err("cancelled".into());
    }
    Ok(())
}

fn output(data: &[u8]) -> Result<()> {
    let mut out = io::stdout().lock();
    out.write_all(data)
        .and_then(|_| out.flush())
        .map_err(|_| "output_failed".into())
}

fn administer(
    profile: &str,
    cmd: &str,
    opts: &Options,
    vault: &dyn Vault,
    limits: &Limits,
    post: &dyn Post,
) -> Result<Value> {
    if cmd == "status" && !opts.contains_key("--product") {
        let mut accounts = Vec::new();
        for code in PRODUCTS {
            let manager = Manager::for_product(profile, code, vault, limits, post)?;
            accounts.push(manager.account_status()?);
        }
        let legacy = vault.read(&format!("p-{profile}"))?.is_some();
        return Ok(
            json!({"ok":true,"profile":profile,"accounts":accounts,"migration_required":legacy}),
        );
    }
    let code = opts.get("--product").ok_or("product_required")?;
    let m = Manager::for_product(profile, code, vault, limits, post)?;
    match cmd {
        "configure" => {
            if !io::stdin().is_terminal() || !io::stderr().is_terminal() {
                return Err("terminal_required".into());
            }
            let key = rpassword::prompt_password(format!("[{profile} / {code}] App Key: "))
                .map_err(|_| "terminal_required")?;
            let secret =
                rpassword::prompt_password("App Secret: ").map_err(|_| "terminal_required")?;
            m.configure(key, secret, opts.contains_key("--replace"))
        }
        "token" => m.token(opts.contains_key("--force")),
        "status" => m.account_status(),
        "forget" => m.forget(),
        "migrate" => m.migrate(opts.get("--from-profile").copied().unwrap_or(profile)),
        _ => Err("usage".into()),
    }
}

type Accounts<'a> = BTreeMap<&'static str, Option<Manager<'a>>>;
fn preflight<'a>(
    jobs: &[Job],
    profile: &'a str,
    vault: &'a dyn Vault,
    limits: &'a Limits,
    post: &'a dyn Post,
) -> Result<Accounts<'a>> {
    // @rule 주문이 있는 배열은 상품별 자격 증명을 모두 확인한 뒤에만 전송을 허용한다.
    let mut accounts = Accounts::new();
    let strict = jobs.iter().any(|j| j.order);
    for j in jobs {
        if accounts.contains_key(j.product) {
            continue;
        }
        let manager = Manager::for_product(profile, j.product, vault, limits, post)?;
        let chosen = if manager.account_status()?["configured"] == true {
            Some(manager)
        } else if strict {
            return Err(ErrCode::at("product_not_configured", j.index));
        } else {
            None
        };
        accounts.insert(j.product, chosen);
    }
    Ok(accounts)
}

fn run() -> Result<u8> {
    let args: Vec<String> = std::env::args_os()
        .skip(1)
        .map(|a| a.into_string().map_err(|_| "usage"))
        .collect::<std::result::Result<_, _>>()?;
    if let Some(output) = build_info::version(&args)? {
        writeln!(io::stdout(), "{output}").map_err(|_| "output_failed")?;
        return Ok(0);
    }
    let mut iter = args.into_iter().peekable();
    let no_config = iter.next_if(|s| s == "--no-config").is_some();
    let selected = if iter.next_if(|s| s == "--profile").is_some() {
        Some(iter.next().ok_or("usage")?)
    } else {
        None
    };
    let profile = selected.as_deref().unwrap_or("default");
    if !valid_profile(profile) {
        return Err("invalid_profile".into());
    }
    let mut args: Vec<_> = iter.collect();
    if args == ["--help"]
        || args == ["-h"]
        || args == ["request", "--help"]
        || args == ["stream", "--help"]
        || args == ["engine", "--help"]
        || args == ["fills", "--help"]
    {
        println!("{HELP}");
        return Ok(0);
    }
    if !no_config {
        if args == ["configure"] {
            args[0] = "config".into()
        }
        let Some(expanded) = preferences::prepare(args, Some(profile), Some(key_editor::edit))?
        else {
            return Ok(0);
        };
        args = expanded;
    }
    if args.first().is_some_and(|s| s == "engine") {
        return engine::command(profile, &args[1..]);
    }
    let (cmd, opts) = parse_args(&args)?;
    let dry = opts.contains_key("--dry-run");
    if cmd == "fills" {
        return engine::fills_cli(profile, &opts);
    }
    if cmd == "stream" {
        if opts.contains_key("--list") {
            if opts.keys().any(|k| !matches!(*k, "--product" | "--list")) {
                return Err("usage".into());
            }
            let list = subscriptions::listing(opts.get("--product").copied());
            output(format!("{list}\n").as_bytes())?;
            return Ok(0);
        }
        let plan = subscriptions::prepare(&opts)?;
        if dry {
            output(format!("{}\n", json!(plan)).as_bytes())?;
            return Ok(0);
        }
        return stream::run(profile, &opts, &plan.connections);
    }
    if cmd != "request" {
        let result = administer(
            profile,
            cmd,
            &opts,
            &Native,
            &Limits::new()?,
            &Https::new()?,
        )?;
        output(format!("{result}\n").as_bytes())?;
        return Ok(0);
    }
    if opts.contains_key("--auth-stdin") && !opts.contains_key("--engine") {
        return Err("usage".into());
    }
    let token = opts
        .contains_key("--auth-stdin")
        .then(engine::read_token)
        .transpose()?;
    let (jobs, raw) = read_jobs(&opts)?;
    let orders = jobs.iter().any(|j| j.order);
    if !dry && orders && !opts.contains_key("--allow-order") {
        return Err("order_blocked".into());
    }
    let remote = opts.contains_key("--engine");
    let (limits, http);
    let managers = if dry || remote {
        Accounts::new()
    } else {
        limits = Limits::new()?;
        http = Https::new()?;
        preflight(&jobs, profile, &Native, &limits, &http)?
    };
    if orders && !dry {
        confirm(profile, &jobs)?;
    }
    let all = opts.get("--sign") != Some(&"required");
    let ordered = opts.get("--format") != Some(&"jsonl");
    let array = ordered && opts.contains_key("--batch");
    let workers = if opts.get("--mode") == Some(&"async") {
        opts.get("--jobs")
            .unwrap_or(&"4")
            .parse()
            .map_err(|_| "usage")?
    } else {
        1
    };
    write_results(array, output, |emit| {
        if remote {
            engine::request_cli(profile, &opts, raw, token, jobs.len(), workers, emit)
        } else {
            execute(
                &jobs,
                workers,
                ordered,
                |job| run_job(job, &managers, dry, all, || true),
                emit,
            )?;
            Ok(0)
        }
    })
}

fn write_results(
    array: bool,
    mut write: impl FnMut(&[u8]) -> Result<()>,
    dispatch: impl FnOnce(&mut dyn FnMut(Value) -> Result<()>) -> Result<u8>,
) -> Result<u8> {
    let (mut failed, mut first) = (false, true);
    let outcome = dispatch(&mut |row: Value| {
        failed |= row["ok"] != true;
        let prefix = if !array {
            ""
        } else if first {
            "["
        } else {
            ","
        };
        let suffix = if array { "" } else { "\n" };
        write(format!("{prefix}{row}{suffix}").as_bytes())?;
        first = false;
        Ok(())
    });
    let code = match outcome {
        Ok(code) => code,
        Err(e) if array && !first && e.code != "output_failed" => {
            let error = json!({"ok":false, "error":e.code, "index":e.index});
            write(format!(",{error}").as_bytes())?;
            if e.code == "interrupted" {
                130
            } else {
                2
            }
        }
        Err(e) => return Err(e),
    };
    if array && !first {
        write(b"]\n")?;
    }
    Ok(code.max(u8::from(failed)))
}

fn run_job(
    job: &Job,
    accounts: &Accounts,
    dry: bool,
    all: bool,
    active: impl Fn() -> bool,
) -> Value {
    if dry {
        return job.preview(all);
    }
    match &accounts[job.product] {
        Some(m) => client::request_if(m, job, all, active),
        None => missing(job),
    }
}

fn main() -> ExitCode {
    std::panic::set_hook(Box::new(|_| {}));
    match std::panic::catch_unwind(run).unwrap_or_else(|_| Err("local_error".into())) {
        Ok(code) => code.into(),
        Err(e) if e.code == "interrupted" => ExitCode::from(130),
        Err(e) => {
            let value = json!({"ok":false,"error":e.code,"index":e.index});
            if e.code != "output_failed" {
                let mut args = std::env::args_os().skip(1).peekable();
                args.next_if(|s| s == "--no-config");
                if args.next_if(|s| s == "--profile").is_some() {
                    args.next();
                }
                args.next_if(|s| s == "--no-config");
                if args.next().is_some_and(|s| s == "stream" || s == "fills") {
                    let _ = writeln!(io::stderr().lock(), "{value}");
                } else {
                    let _ = output(format!("{value}\n").as_bytes());
                }
            }
            ExitCode::from(2)
        }
    }
}
