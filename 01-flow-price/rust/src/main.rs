//! @rule JSON CLI와 로컬 MCP가 하나의 계산 함수를 공유한다.
mod logic;

use chrono::{FixedOffset, Utc};
use serde_json::{json, Value as V};
use std::collections::HashSet;
use std::io::{self, BufRead, Read, Write};
use std::sync::LazyLock;
use std::time::{Duration, Instant};

type R<T> = Result<T, &'static str>;
static SPEC: LazyLock<V> =
    LazyLock::new(|| serde_json::from_str(include_str!("../../contract.json")).unwrap());
static SAMPLE: LazyLock<V> =
    LazyLock::new(|| serde_json::from_str(include_str!("../../sample.json")).unwrap());
const MODERN: &str = "2026-07-28";
const LEGACY: [&str; 4] = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"];

fn validate(v: &V, s: &V) -> R<()> {
    if s["enum"].as_array().is_some_and(|a| !a.contains(v)) {
        return Err("invalid_argument");
    }
    match s["type"].as_str().unwrap_or("") {
        "integer" if !v.is_i64() => Err("invalid_argument"),
        "integer" | "number" => {
            let n = v.as_f64().ok_or("invalid_argument")?;
            if n < s["minimum"].as_f64().unwrap() || n > s["maximum"].as_f64().unwrap() {
                return Err("out_of_range");
            }
            Ok(())
        }
        "string" => {
            let x = v.as_str().ok_or("invalid_argument")?;
            if x.is_empty() || x.len() > 80 || !x.bytes().all(|b| (32..=126).contains(&b)) {
                return Err("invalid_text");
            }
            Ok(())
        }
        "object" if v.is_object() => Ok(()),
        "boolean" if v.is_boolean() => Ok(()),
        "array" => {
            let a = v.as_array().ok_or("invalid_argument")?;
            if a.is_empty() || a.len() as u64 > s["maxItems"].as_u64().unwrap() {
                return Err("array_size");
            }
            a.iter().try_for_each(|x| validate(x, &s["items"]))
        }
        _ => Err("invalid_argument"),
    }
}

/// @rule contract.json에 정의된 조회 경로만 사용한다.
struct Quotes {
    token: String,
    client: reqwest::blocking::Client,
    next: Instant,
}
impl Quotes {
    fn new() -> R<Self> {
        let token = std::env::var("HANA_ACCESS_TOKEN")
            .ok()
            .filter(|t| !t.is_empty())
            .ok_or("missing_token")?;
        let client = reqwest::blocking::Client::builder()
            .timeout(Duration::from_secs(10))
            .redirect(reqwest::redirect::Policy::none())
            .build()
            .map_err(|_| "transport_error")?;
        Ok(Self {
            token,
            client,
            next: Instant::now(),
        })
    }
    fn post(&mut self, name: &str, body: &V) -> R<V> {
        let path = SPEC["paths"][name].as_str().ok_or("invalid_endpoint")?;
        std::thread::sleep(self.next.saturating_duration_since(Instant::now()));
        self.next = Instant::now() + Duration::from_millis(120);
        let r = self
            .client
            .post(format!("https://openapi.hanaw.com:18443{path}"))
            .bearer_auth(&self.token)
            .json(body)
            .send()
            .map_err(|_| "transport_error")?;
        if !r.status().is_success() {
            return Err(match r.status().as_u16() {
                400 => "http_400",
                401 => "http_401",
                403 => "http_403",
                404 => "http_404",
                429 => "http_429",
                _ => "transport_error",
            });
        }
        let v: V = r.json().map_err(|_| "invalid_response")?;
        // @edge HTTP 200이어도 조회 성공 코드가 없으면 계산을 멈춘다.
        if v["code"] != "MC0000" {
            return Err("invalid_response");
        }
        Ok(v)
    }

    /// @edge 요청한 행을 모으면 멈춘다. 같은 페이지 키가 다시 오면 오류를 반환한다.
    fn rows(&mut self, name: &str, mut body: V, key: &str, limit: usize) -> R<V> {
        let mut out = Vec::new();
        let mut seen = HashSet::new();
        for _ in 0..5 {
            let mut p = self.post(name, &body)?;
            let rows = p[key].as_array_mut().ok_or("missing_rows")?;
            // @edge 응답에 기준일 다음 거래가 섞여도 먼저 거른 뒤 요청 일수를 센다.
            if name == "flows" {
                let end = body["end_date"].as_str().ok_or("invalid_date")?;
                for row in rows.drain(..) {
                    if logic::date_key(row["date"].as_str().ok_or("invalid_date")?)? <= end {
                        out.push(row);
                    }
                }
            } else {
                out.append(rows);
            }
            if limit > 0 && out.len() >= limit {
                out.truncate(limit);
                return Ok(V::Array(out));
            }
            let c = &p["next_cursor"];
            if c.is_null() || c == "" {
                return Ok(V::Array(out));
            }
            if !c.is_string() || !seen.insert(c.clone()) {
                return Err("cursor_cycle");
            }
            body["cursor"] = c.clone();
        }
        Err("page_limit")
    }
}

fn run(args: &V, allow: bool) -> R<V> {
    let props = SPEC["tool"]["inputSchema"]["properties"]
        .as_object()
        .unwrap();
    if args
        .as_object()
        .ok_or("unknown_argument")?
        .keys()
        .any(|k| !props.contains_key(k))
    {
        return Err("unknown_argument");
    }
    let mut opts = json!({});
    for (k, schema) in props {
        if let Some(v) = args.get(k).or_else(|| schema.get("default")) {
            validate(v, schema)?;
            if k != "data" && k != "live" {
                opts[k] = v.clone()
            }
        }
    }
    let fetched;
    let (src, data) = if args["live"] == true {
        if !allow || args.get("data").is_some() {
            return Err("live_disabled_or_mixed");
        }
        let now = Utc::now().with_timezone(&FixedOffset::east_opt(32400).unwrap());
        fetched = logic::collect(&opts, &mut Quotes::new()?, now)?;
        ("live", &fetched)
    } else if let Some(v) = args.get("data") {
        ("replay", v)
    } else {
        ("sample", &*SAMPLE)
    };
    let mut result = logic::analyze(&opts, data)?;
    result["source"] = json!(src);
    Ok(result)
}

fn safe_call(args: &V, allow: bool) -> (V, bool) {
    match run(args, allow) {
        Ok(v) => (v, false),
        Err(e) => (json!({"error":e}), true),
    }
}

fn rpc(req: &V, allow: bool) -> Option<V> {
    if req["jsonrpc"] != "2.0" {
        return Some(
            json!({"jsonrpc":"2.0","id":null,"error":{"code":-32600,"message":"Invalid Request"}}),
        );
    }
    let id = req.get("id")?;
    let error = |code: i32, msg: &str| {
        Some(json!({"jsonrpc":"2.0","id":id,"error":{"code":code,"message":msg}}))
    };
    let p = &req["params"];
    if req.get("params").is_some_and(|v| !v.is_object())
        || p.get("_meta").is_some_and(|v| !v.is_object())
    {
        return error(-32602, "Invalid params");
    }
    let m = req["method"].as_str().unwrap_or_default();
    let info = json!({"name":SPEC["tool"]["name"],"version":"0.2.0"});
    let caps = json!({"tools":{}});
    let ver = p["_meta"]["io.modelcontextprotocol/protocolVersion"]
        .as_str()
        .unwrap_or("");
    if !ver.is_empty() && ver != MODERN && !LEGACY.contains(&ver) {
        return Some(
            json!({"jsonrpc":"2.0","id":id,"error":{"code":-32022,"message":"Unsupported protocol version",
            "data":{"supported":[MODERN,LEGACY[0],LEGACY[1],LEGACY[2],LEGACY[3]],"requested":ver}}}),
        );
    }
    let mut result = match m {
        "initialize" => {
            let v = p["protocolVersion"].as_str().unwrap_or_default();
            json!({"protocolVersion":if LEGACY.contains(&v){v}else{LEGACY[0]},"capabilities":caps,"serverInfo":info})
        }
        "server/discover" => {
            json!({"supportedVersions":[MODERN],"capabilities":caps,"resultType":"complete",
            "_meta":{"io.modelcontextprotocol/serverInfo":info},"ttlMs":0,"cacheScope":"private"})
        }
        "ping" => json!({}),
        "tools/list" => json!({"tools":[SPEC["tool"]]}),
        "tools/call" => {
            if p["name"] != SPEC["tool"]["name"] {
                return error(-32602, "Unknown tool");
            }
            let (out, failed) = safe_call(p.get("arguments").unwrap_or(&json!({})), allow);
            json!({"content":[{"type":"text","text":out.to_string()}],"structuredContent":out,"isError":failed})
        }
        _ => return error(-32601, "Method not found"),
    };
    if ver == MODERN && matches!(m, "tools/list" | "tools/call") {
        result["resultType"] = json!("complete");
        if m == "tools/list" {
            result["ttlMs"] = json!(0);
            result["cacheScope"] = json!("private");
        }
    }
    Some(json!({"jsonrpc":"2.0","id":id,"result":result}))
}

fn main() {
    let mut args = std::env::args().skip(1);
    let (mut mcp, mut allow, mut path) = (false, false, None);
    while let Some(x) = args.next() {
        match x.as_str() {
            "--allow-live" => allow = true,
            "--mcp" => mcp = true,
            "--input" => path = Some(args.next().unwrap_or_default()),
            "-h" | "--help" => {
                println!(
                    "{} [--mcp | --input FILE|-] [--allow-live]",
                    SPEC["tool"]["name"]
                );
                return;
            }
            _ => std::process::exit(2),
        }
    }
    if mcp {
        if path.is_some() {
            std::process::exit(2)
        }
        let mut out = io::stdout().lock();
        for line in io::stdin().lock().lines().map_while(Result::ok) {
            let msg = match serde_json::from_str(&line) {
                Ok(v) => rpc(&v, allow),
                Err(_) => Some(
                    json!({"jsonrpc":"2.0","id":null,"error":{"code":-32700,"message":"Parse error"}}),
                ),
            };
            if let Some(v) = msg {
                if writeln!(out, "{v}").and_then(|_| out.flush()).is_err() {
                    break;
                }
            }
        }
    } else {
        let raw = match path.as_deref() {
            Some("-") => {
                let mut buf = String::new();
                io::stdin().read_to_string(&mut buf).map(|_| buf)
            }
            Some(f) => std::fs::read_to_string(f),
            None => Ok("{}".into()),
        };
        let (out, failed) = match raw
            .ok()
            .and_then(|s| serde_json::from_str(s.trim_start_matches('\u{feff}')).ok())
        {
            Some(v) => safe_call(&v, allow),
            None => (json!({"error":"invalid_input"}), true),
        };
        println!("{out}");
        if failed {
            std::process::exit(1)
        }
    }
}
