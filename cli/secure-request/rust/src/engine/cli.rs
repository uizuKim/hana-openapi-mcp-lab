use super::{access, fills, ipc, runtime, Backend, Server};
use crate::{
    confirm_phrase, limits::Limits, output, protocol::MAX_RESPONSE,
    subscriptions::validate_duration, Options, Result,
};
use serde_json::{json, Value};
use std::{
    io::{self, Write},
    sync::Arc,
    time::Duration,
};
use tokio::{io::BufReader, sync::Notify};

fn start(profile: &str, flags: &[String]) -> Result<u8> {
    let orders = flags.iter().any(|s| s == "--allow-order");
    let supplied = flags.iter().any(|s| s == "--grants-stdin");
    if flags.len() != usize::from(orders) + usize::from(supplied) {
        return Err("usage".into());
    }
    use std::io::IsTerminal;
    if orders && !std::io::stderr().is_terminal() {
        return Err("terminal_required".into());
    }
    let grants = if supplied {
        access::load()?
    } else {
        access::Grants::default()
    };
    if orders && !grants.permits_orders() {
        return Err("order_grant_required".into());
    }
    let backend = Backend::live(profile, orders, grants)?;
    if orders {
        let products = backend.approved_products()?.join(", ");
        if products.is_empty() {
            return Err("profile_changed".into());
        }
        confirm_phrase(&format!("[{profile} / {products}] Enable real orders from local clients holding order grants for these registered keys until the engine stops?"))?;
        if backend.approved_products()?.join(", ") != products {
            return Err("profile_changed".into());
        }
    }
    let halt = Arc::new(Notify::new());
    let signal = halt.clone();
    ctrlc::set_handler(move || signal.notify_one()).map_err(|_| "signal_unavailable")?;
    runtime()?.block_on(async {
        let listener = ipc::Listener::bind(&backend.limits, profile)?;
        let ready =
            json!({"ok":true,"event":"engine_started","profile":profile,"orders_enabled":orders});
        output(format!("{ready}\n").as_bytes())?;
        Server::serve(backend.clone(), halt, listener, ipc::Policy::default()).await
    })?;
    Ok(0)
}

pub(crate) fn command(profile: &str, args: &[String]) -> Result<u8> {
    match args {
        [cmd, flags @ ..] if cmd == "start" => start(profile, flags),
        [cmd, flags @ ..]
            if (cmd == "status" && flags.is_empty())
                || (cmd == "stop" && (flags.is_empty() || flags == ["--auth-stdin"])) =>
        {
            runtime()?.block_on(async {
                let token = (!flags.is_empty()).then(access::read_token).transpose()?;
                let mut pipe = send(profile, json!({"op":cmd}), token).await?;
                let row = read(&mut pipe).await?;
                output(format!("{row}\n").as_bytes())?;
                Ok(u8::from(row["ok"] != true))
            })
        }
        _ => Err("usage".into()),
    }
}

async fn send(
    profile: &str,
    cmd: Value,
    token: Option<zeroize::Zeroizing<String>>,
) -> Result<BufReader<ipc::Client>> {
    let mut pipe = BufReader::new(ipc::connect(&Limits::new()?, profile).await?);
    if let Some(token) = token {
        // read_token accepts exactly 64 lowercase hex digits.
        let auth =
            zeroize::Zeroizing::new(format!(r#"{{"op":"auth","token":"{}"}}"#, token.as_str()));
        ipc::write_line(pipe.get_mut(), &auth).await?;
        let row = read(&mut pipe).await?;
        if row["ok"] != true || row["event"] != "authorized" {
            return Err("permission_denied".into());
        }
    }
    ipc::write_line(pipe.get_mut(), &cmd.to_string()).await?;
    Ok(pipe)
}

async fn read(pipe: &mut BufReader<ipc::Client>) -> Result<Value> {
    let line = ipc::read_line(pipe, MAX_RESPONSE + 65536)
        .await?
        .ok_or("engine_disconnected")?;
    serde_json::from_slice(&line).map_err(|_| "invalid_engine_response".into())
}

pub(crate) fn request_cli(
    profile: &str,
    opts: &Options,
    raw: Vec<u8>,
    token: Option<zeroize::Zeroizing<String>>,
    count: usize,
    workers: usize,
    mut emit: impl FnMut(Value) -> Result<()>,
) -> Result<u8> {
    let mut cmd = json!({
        "op":if opts.contains_key("--dry-run") { "preview" } else { "request" },
        "input":String::from_utf8(raw).map_err(|_| "invalid_json")?,
        "allow_order":opts.contains_key("--allow-order"),
        "jobs":workers, "ordered":opts.get("--format") != Some(&"jsonl"),
    });
    for name in ["url", "product", "sign"] {
        if let Some(v) = opts.get(format!("--{name}").as_str()) {
            cmd[name] = json!(v);
        }
    }
    runtime()?.block_on(async {
        let mut pipe = send(profile, cmd, token).await?;
        for index in 0..count {
            let row = read(&mut pipe).await?;
            if row.get("attempts").is_none() && row.get("dry_run").is_none() {
                if index == 0 {
                    output(format!("{row}\n").as_bytes())?;
                } else {
                    emit(row)?;
                }
                return Ok(2);
            }
            emit(row)?;
        }
        Ok(0)
    })
}

pub(crate) fn fills_cli(profile: &str, opts: &Options) -> Result<u8> {
    let product = opts.get("--product").copied();
    if opts.contains_key("--list") {
        if opts.keys().any(|k| !matches!(*k, "--list" | "--product")) {
            return Err("usage".into());
        }
        let channels: Vec<_> = fills::CHANNELS
            .iter()
            .filter(|(_, p)| product.is_none_or(|code| code == *p))
            .map(|(name, code)| json!({"channel":name,"product":code}))
            .collect();
        output(format!("{}\n", json!({"ok":true,"channels":channels})).as_bytes())?;
        return Ok(0);
    }
    validate_duration(opts)?;
    let (channel, code) = fills::channel(opts.get("--channel").ok_or("usage")?)?;
    if product.is_some_and(|p| p != code) {
        return Err("product_mismatch".into());
    }
    if opts.contains_key("--dry-run") {
        if opts.contains_key("--auth-stdin") {
            return Err("usage".into());
        }
        let preview = json!({"ok":true,"dry_run":true,"product":code,"channel":channel,"event_type":"ORDER_FILLED"});
        output(format!("{preview}\n").as_bytes())?;
        return Ok(0);
    }
    let limit = opts
        .get("--max-events")
        .and_then(|s| s.parse::<usize>().ok());
    let seconds = opts.get("--seconds").and_then(|s| s.parse::<u64>().ok());
    runtime()?.block_on(async {
        let token = opts
            .contains_key("--auth-stdin")
            .then(access::read_token)
            .transpose()?;
        let mut pipe = send(profile, json!({"op":"fills","channel":channel}), token).await?;
        let receive = async {
            let mut n = 0;
            loop {
                let row = read(&mut pipe).await?;
                if row["type"] == "message"
                    && row["event_type"] == "ORDER_FILLED"
                    && row["channel"] == channel
                {
                    output(format!("{row}\n").as_bytes())?;
                    n += 1;
                    if limit == Some(n) {
                        return Ok(0);
                    }
                } else {
                    writeln!(io::stderr().lock(), "{row}").map_err(|_| "output_failed")?;
                    if row["ok"] == false || row["event"] == "error" {
                        return Ok(1);
                    }
                }
            }
        };
        if let Some(n) = seconds {
            tokio::time::timeout(Duration::from_secs(n), receive)
                .await
                .unwrap_or(Ok(0))
        } else {
            receive.await
        }
    })
}
