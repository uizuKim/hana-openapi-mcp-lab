mod build_info;
mod cache_guard;
mod check;
mod input;
mod market_session;
mod preferences;
mod preflight;
mod read_only;
#[cfg(test)]
mod tests;

use crate::input::*;
use serde_json::{json, Value};
use std::{
    collections::BTreeSet,
    env,
    fmt::Write as _,
    io::{self, Write},
    process::ExitCode,
};

const HELP: &str = "하나증권 매매 요청의 경로와 JSON 본문을 검사합니다. 주문을 보내지 않습니다.

trading-openapi-order-check list [--product 010|210|220] [--json]
trading-openapi-order-check describe --url PATH [--json]
trading-openapi-order-check config [show [--json]]
trading-openapi-order-check --version | -V [--json]  버전과 빌드 기준일(KST) 표시
trading-openapi-order-check --no-config COMMAND
trading-openapi-order-check check (--url PATH --body FILE | --batch FILE)
                       [--context FILE] [--product 010|210|220] [--strict] [--json]
                       [--live [--profile NAME] | --snapshot FILE] [--show-limits] [--market-alerts]

  list       주문·계좌 API 목록
  describe   필수값, 조건부 입력 기준, 허용값과 개발자센터 문서
  check      단건 본문 또는 url과 body를 담은 요청 배열 검사

  --body     JSON 객체 한 건
  --batch    JSON 배열 1~500건. 사전 검사에서는 통과한 지정가 매수를 입력 순서대로 차감합니다.
  --context  기준 시각, 원주문 등의 보조 정보. 국내주식 호가 단위는 종목 마스터로 판별합니다.
  --product  010 국내외주식, 210 국내파생, 220 해외파생
  --live     trading-openapi-symbol의 로컬 마스터와 trading-openapi-secure로 시세·계좌 여력을 조회합니다. 주문은 전송하지 않습니다.
  --profile  --live에서 사용할 trading-openapi-secure 프로필 (기본값 default)
  --snapshot 기준일·시각, 종목코드와 조회 응답이 담긴 파일로 사전 검사를 재현합니다.
  --show-limits  사전 검사에서 주문 가능 금액과 수량, 일괄 매수의 차감 전후 잔액과 부족액을 표시합니다.
  --market-alerts  국내주식의 관리종목, 투자주의·경고·위험, 투자주의환기, 단기과열, 정리매매도 조회합니다.
  --strict   확인이 필요한 요청이 남아도 종료 코드 1 반환
  --json     결과를 JSON으로 출력

표준 입력을 읽을 때는 파일명 자리에 - 를 한 번만 쓰세요. 입력 파일은 UTF-8입니다.
종료 코드 0은 통과, 1은 오류 또는 엄격 검사 경고, 2는 실행 오류입니다.
--live와 --snapshot은 항상 엄격 검사로 실행합니다.

예시
  trading-openapi-order-check describe --url /v1/domestic/stocks/orders/create
  trading-openapi-order-check check --url /v1/domestic/stocks/orders/create --body example.json
  trading-openapi-order-check check --batch batch.example.json --context context.example.json --strict --json";

fn arguments(args: &[String]) -> Result<Options> {
    let op = args[0].as_str();
    let accepted: &[&str] = match op {
        "list" => &["product"],
        "describe" => &["url"],
        "check" => &[
            "url",
            "body",
            "batch",
            "product",
            "context",
            "strict",
            "live",
            "snapshot",
            "profile",
            "show-limits",
            "market-alerts",
        ],
        _ => return Err("usage"),
    };
    let mut opts = Options::new();
    let mut it = args[1..].iter();
    while let Some(flag) = it.next() {
        let key = flag.strip_prefix("--").ok_or("usage")?;
        if (key != "json" && !accepted.contains(&key)) || opts.contains_key(key) {
            return Err("usage");
        }
        let value = if matches!(
            key,
            "json" | "strict" | "live" | "show-limits" | "market-alerts"
        ) {
            String::new()
        } else {
            it.next()
                .filter(|v| !v.is_empty() && !v.starts_with("--"))
                .ok_or("usage")?
                .to_owned()
        };
        opts.insert(key.to_owned(), value);
    }
    if opts
        .get("product")
        .is_some_and(|p| !PRODUCTS.contains(&p.as_str()))
    {
        return Err("usage");
    }
    let url = opts.contains_key("url");
    if op == "describe" && !url {
        return Err("usage");
    }
    if op == "check" {
        if url != opts.contains_key("body") || url == opts.contains_key("batch") {
            return Err("usage");
        }
        if ["body", "batch", "context", "snapshot"]
            .iter()
            .filter(|k| opts.get(**k).is_some_and(|v| v == "-"))
            .count()
            > 1
        {
            return Err("usage");
        }
    }
    let live = opts.contains_key("live");
    let file = opts.contains_key("snapshot");
    if (live && file)
        || ((opts.contains_key("show-limits") || opts.contains_key("market-alerts"))
            && !(live || file))
    {
        return Err("usage");
    }
    if let Some(p) = opts.get("profile") {
        if !live
            || p.is_empty()
            || p.len() > 48
            || !p.as_bytes()[0].is_ascii_alphanumeric()
            || !p
                .bytes()
                .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || matches!(c, b'_' | b'-'))
        {
            return Err("usage");
        }
    }
    Ok(opts)
}

fn load_jobs(opts: &Options) -> Result<(Vec<Value>, Vec<Value>)> {
    let jobs = if let Some(file) = opts.get("batch") {
        match read_json(file)? {
            Value::Array(rows) if (1..=500).contains(&rows.len()) => rows,
            _ => return Err("batch_size"),
        }
    } else {
        let mut job = json!({"url":opts["url"]});
        job["body"] = read_json(&opts["body"])?;
        vec![job]
    };
    let contexts = if let Some(file) = opts.get("context") {
        let meta = read_json(file)?;
        if opts.contains_key("batch") {
            match meta {
                Value::Array(rows) if rows.len() == jobs.len() => rows,
                _ => return Err("context_count"),
            }
        } else {
            vec![meta]
        }
    } else {
        vec![json!({}); jobs.len()]
    };
    Ok((jobs, contexts))
}

fn join(v: &Value, delim: &str) -> String {
    v.as_array()
        .into_iter()
        .flatten()
        .map(string)
        .collect::<Vec<_>>()
        .join(delim)
}

fn report(result: &Value) -> String {
    let extended = result["mode"].is_string();
    let sent = if extended { "주문 전송" } else { "전송" };
    let mut out = format!(
        "입력 {}건 · 오류 {}건 · 확인 필요 {}건 · {sent} 0건\n",
        result["count"], result["invalid"], result["review"]
    );
    if let Some(mode) = result["mode"].as_str() {
        out = format!(
            "사전 검사 · {} {} KST · {mode} · API 조회 시도 {}건\n{out}",
            string(&result["as_of_date"]),
            preflight::clock(string(&result["as_of_time"])),
            result["lookup_count"]
        );
    }
    for row in result["results"].as_array().unwrap() {
        let state = match string(&row["status"]) {
            "pass" if extended => "사전 검사 통과",
            "pass" => "입력 통과",
            "review" => "확인 필요",
            _ if extended => "주문 조건 불충족",
            _ => "입력 오류",
        };
        writeln!(
            out,
            "[{}] {state} · {}",
            row["index"],
            row["api"].as_str().unwrap_or("경로 확인")
        )
        .unwrap();
        if row["pricing"].is_object() {
            writeln!(
                out,
                "  {} · 호가 단위 {}원",
                string(&row["pricing"]["instrument"]),
                string(&row["pricing"]["tick_size"])
            )
            .unwrap();
        }
        if row["preflight"].is_object() {
            for line in preflight::lines(&row["preflight"]) {
                writeln!(out, "  {line}").unwrap();
            }
        }
        let mut sources = BTreeSet::new();
        for (key, title) in [("errors", "오류"), ("warnings", "확인")] {
            for issue in row[key].as_array().unwrap() {
                let choices = join(&issue["expected"], ", ");
                let extra = if choices.is_empty() {
                    String::new()
                } else {
                    format!(" ({choices})")
                };
                writeln!(
                    out,
                    "  {title} {} [{}] {}{extra}",
                    string(&issue["field"]),
                    string(&issue["code"]),
                    string(&issue["message"])
                )
                .unwrap();
                sources.insert(string(&issue["source"]));
            }
        }
        for link in sources {
            writeln!(out, "  {link}").unwrap()
        }
    }
    out
}

fn execute(args: &[String]) -> Result<(String, u8)> {
    if let Some(output) = build_info::version(args)? {
        return Ok((format!("{output}\n"), 0));
    }
    if args.is_empty()
        || args == ["-h"]
        || args == ["--help"]
        || (args.len() == 2
            && matches!(args[0].as_str(), "list" | "describe" | "check")
            && matches!(args[1].as_str(), "-h" | "--help"))
    {
        return Ok((format!("{HELP}\n"), 0));
    }
    let Some(expanded) = preferences::prepare(args.to_vec(), None, None)? else {
        return Ok((String::new(), 0));
    };
    let args = expanded.as_slice();
    if args.is_empty() {
        return Err("usage");
    }
    let opts = arguments(args)?;
    let as_json = opts.contains_key("json");
    let product = opts.get("product").map(String::as_str);
    let mut out = String::new();
    let mut exit = 0;
    match args[0].as_str() {
        "list" => {
            let mut rows = vec![];
            for (key, row) in CATALOG.as_object().unwrap() {
                if product.is_some_and(|p| !row["product"].is_null() && row["product"] != p) {
                    continue;
                }
                if as_json {
                    let mut item = row.clone();
                    item.as_object_mut().unwrap().remove("fields");
                    item["url"] = json!(key);
                    rows.push(item)
                } else {
                    writeln!(
                        out,
                        "{}  {}  {key}",
                        row["product"].as_str().unwrap_or("공통"),
                        string(&row["title"])
                    )
                    .unwrap()
                }
            }
            if as_json {
                writeln!(out, "{}", Value::Array(rows)).unwrap()
            }
        }
        "describe" => {
            let (path, _, valid) = resolve(&opts["url"], true).ok_or("unknown_route")?;
            if !valid {
                return Err("order_id");
            }
            let mut spec = CATALOG[path].clone();
            if as_json {
                spec["url"] = json!(path);
                writeln!(out, "{spec}").unwrap()
            } else {
                writeln!(out, "{} · POST {path}", string(&spec["title"])).unwrap();
                if let Some(kind) = spec["order_id"].as_str() {
                    writeln!(out, "  경로 order_id ({kind})").unwrap();
                }
                let mut fields = spec["fields"]
                    .as_object()
                    .unwrap()
                    .iter()
                    .collect::<Vec<_>>();
                fields.sort_by_key(|(key, f)| {
                    (
                        key.starts_with("account_"),
                        f["required"] != true,
                        f["conditional"] != true,
                        *key,
                    )
                });
                for (key, field) in fields {
                    let kind = if field["required"] == true {
                        "필수"
                    } else if field["conditional"] == true {
                        "조건부"
                    } else {
                        "선택"
                    };
                    let mut parts = vec![format!("  {kind} {key} ({})", string(&field["type"]))];
                    if field["choices"].is_array() {
                        parts.push(join(&field["choices"], " / "))
                    }
                    if let Some(def) = field["default"].as_str() {
                        parts.push(format!("기본값 {def}"))
                    }
                    if let Some(when) = field["required_when"].as_str() {
                        parts.push(when.to_owned())
                    }
                    writeln!(out, "{}", parts.join(" · ")).unwrap()
                }
                writeln!(out, "{}", string(&spec["source"])).unwrap();
            }
        }
        _ => {
            let (jobs, contexts) = load_jobs(&opts)?;
            let result = if opts.contains_key("live") || opts.contains_key("snapshot") {
                preflight::run(&jobs, &contexts, &opts)?
            } else {
                check::validate(&jobs, &contexts, product, opts.contains_key("strict"))
            };
            exit = u8::from(result["ok"] != true);
            if as_json {
                writeln!(out, "{result}").unwrap()
            } else {
                out = report(&result)
            }
        }
    }
    Ok((out, exit))
}

fn main() -> ExitCode {
    let args = env::args_os()
        .skip(1)
        .map(|arg| arg.into_string().map_err(|_| "usage"))
        .collect::<Result<Vec<_>>>();
    match args.and_then(|v| execute(&v)) {
        Ok((out, code)) => {
            if io::stdout().lock().write_all(out.as_bytes()).is_err() {
                return ExitCode::from(2);
            }
            ExitCode::from(code)
        }
        Err("interrupted") => ExitCode::from(130),
        Err(code) => {
            let _ = writeln!(
                io::stderr().lock(),
                "{}",
                json!({"ok":false,"sent":false,"error":code,"message":MESSAGES[code]})
            );
            ExitCode::from(2)
        }
    }
}
