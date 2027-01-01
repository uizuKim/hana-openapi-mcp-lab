use super::*;
use auth::{state, token_info};
use client::Post;
use limits::ticks;
use protocol::{headers, sha256, signature, Headers, TOKEN_PATH};
use std::{
    collections::{HashMap, VecDeque},
    path::PathBuf,
    sync::{
        atomic::{AtomicUsize, Ordering},
        Mutex,
    },
    thread,
    time::Duration,
};
use time::{
    macros::{format_description, offset},
    OffsetDateTime,
};
use vault::{Bytes, Vault};

const QUOTE: &str = "/v1/domestic/stocks/quotes/full";
const BODY: &[u8] = include_bytes!("../../example.json");
const VECTOR: &[u8] = include_bytes!("../../checks/signature.json");

#[derive(Default)]
pub(crate) struct Memory(Mutex<HashMap<String, Bytes>>);
impl Vault for Memory {
    fn read(&self, name: &str) -> Result<Option<Bytes>> {
        Ok(self.0.lock().unwrap().get(name).cloned())
    }
    fn write(&self, name: &str, raw: &[u8]) -> Result<()> {
        self.0
            .lock()
            .unwrap()
            .insert(name.into(), Bytes::new(raw.to_vec()));
        Ok(())
    }
    fn delete(&self, name: &str) -> Result<()> {
        self.0.lock().unwrap().remove(name);
        Ok(())
    }
}

pub(crate) fn issue(start: i64, n: usize) -> Value {
    let date = OffsetDateTime::from_unix_timestamp(start + 86400)
        .unwrap()
        .to_offset(offset!(+9));
    json!({"access_token":format!("sample-value-{n}"),"scope":"login","token_type":"Bearer",
        "expires_date":date.format(format_description!("[year]-[month]-[day] [hour]:[minute]:[second]")).unwrap(),"expires_in":86400})
}

#[derive(Default)]
struct Replies {
    issued: AtomicUsize,
    calls: Mutex<Vec<(Headers, Vec<u8>)>>,
    times: Mutex<Vec<u64>>,
    results: Mutex<VecDeque<(u16, Value)>>,
}
impl Replies {
    fn add(&self, status: u16, code: &str) {
        self.results
            .lock()
            .unwrap()
            .push_back((status, json!({"code":code,"message":"suppressed"})));
    }
}
impl Post for Replies {
    fn post(&self, path: &str, values: &Headers, body: &[u8]) -> Result<(u16, Value)> {
        self.times.lock().unwrap().push(ticks()?);
        if path == TOKEN_PATH {
            assert_eq!(values.len(), 1);
            assert_eq!(values["Content-Type"], "application/x-www-form-urlencoded");
            let parsed: HashMap<_, _> = form_urlencoded::parse(body).into_owned().collect();
            assert_eq!(parsed["client_id"], "fixture-key");
            assert_eq!(parsed["client_secret"], "fixture+secret/&");
            assert_eq!(parsed["grant_type"], "client_credentials");
            assert_eq!(parsed["scope"], "login");
            let n = self.issued.fetch_add(1, Ordering::SeqCst) + 1;
            return Ok((200, issue(auth::now_seconds(), n)));
        }
        assert_eq!(
            values["x-signature"],
            signature(
                "fixture+secret/&",
                path,
                body,
                &values["x-timestamp"],
                &values["x-nonce"]
            )
        );
        self.calls
            .lock()
            .unwrap()
            .push((values.clone(), body.to_vec()));
        Ok(self.results.lock().unwrap().pop_front().unwrap_or_else(||(200,json!({"code":"MC0000","request_id":"r1",
            "result":{"price":10},"secret":"omit","echo":[values["Authorization"],values["x-signature"],{"client_id":"omit"}]}))))
    }
}

struct Setup {
    root: PathBuf,
    limits: Limits,
    vault: Memory,
    post: Replies,
}
impl Setup {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let root = std::env::temp_dir().join(format!(
            "hana-offline-{}-{}-{}",
            std::process::id(),
            ticks().unwrap(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        assert!(!root.exists());
        Self {
            limits: Limits::at(root.clone()).unwrap(),
            root,
            vault: Memory::default(),
            post: Replies::default(),
        }
    }
    fn profile<'a>(&'a self, name: &'a str) -> Manager<'a> {
        let m = Manager::new(name, &self.vault, &self.limits, &self.post).unwrap();
        m.configure("fixture-key".into(), "fixture+secret/&".into(), false)
            .unwrap();
        m
    }
}
impl Drop for Setup {
    fn drop(&mut self) {
        for item in std::fs::read_dir(&self.root).unwrap() {
            std::fs::remove_file(item.unwrap().path()).unwrap();
        }
        std::fs::remove_dir(&self.root).unwrap();
    }
}
fn quote() -> Job {
    parse_jobs(BODY, Some(QUOTE)).unwrap().remove(0)
}
fn order() -> Job {
    let v: Value = serde_json::from_slice(VECTOR).unwrap();
    parse_jobs(v["body"].as_str().unwrap().as_bytes(), v["path"].as_str())
        .unwrap()
        .remove(0)
}

#[test]
fn confirmation_keeps_order_numbers() {
    let nums = ["71500", "71.5000", "100.000000000000000001", "1.2340e-04"];
    let v: Value = serde_json::from_slice(VECTOR).unwrap();
    let path = v["path"].as_str().unwrap();
    let bodies: Vec<_> = nums
        .iter()
        .map(|n| {
            v["body"]
                .as_str()
                .unwrap()
                .replace("71500", n)
                .replace('}', r#","account_password":"hidden-test"}"#)
        })
        .collect();
    let batch = format!(
        "[{}]",
        bodies
            .iter()
            .map(|b| format!(r#"{{"url":"{path}","body":{b}}}"#))
            .collect::<Vec<_>>()
            .join(",")
    );
    let singles = bodies
        .iter()
        .map(|b| parse_jobs(b.as_bytes(), Some(path)).unwrap().remove(0))
        .collect();
    for jobs in [singles, parse_jobs(batch.as_bytes(), None).unwrap()] {
        assert_eq!(jobs.len(), nums.len());
        for ((job, raw), n) in jobs.iter().zip(&bodies).zip(nums) {
            let text = confirmation_body(job).unwrap();
            assert_eq!(job.payload, raw.as_bytes());
            assert!(text.contains(&format!(r#""price":{n},"#)));
            assert!(text.contains(r#""quantity":10"#));
            assert!(!text.contains("hidden-test") && !text.contains("account_password"));
        }
    }
}

#[test]
fn official_signature() {
    let v: Value = serde_json::from_slice(VECTOR).unwrap();
    let j = order();
    assert_eq!(v["sha256"], sha256(&j.payload));
    assert_eq!(
        v["signature"],
        signature(
            v["example_key"].as_str().unwrap(),
            &j.path,
            &j.payload,
            v["timestamp"].as_str().unwrap(),
            v["nonce"].as_str().unwrap()
        )
    );
    for (job, all, expected) in [
        (j, false, true),
        (quote(), false, false),
        (quote(), true, true),
    ] {
        let h = headers("demo", "value", &job, all).unwrap();
        assert_eq!(h.contains_key("x-signature"), expected);
        if expected {
            assert_eq!(h["x-nonce"].len(), 36);
        }
    }
}

#[test]
fn original_bytes_and_redaction() {
    let fixture = Setup::new();
    let manager = fixture.profile("one");
    let original = r#"{ "symbol" : "005930", "exchange":"KRX" }"#;
    let batch = format!(r#"[{{"body" : {original}, "url":"{QUOTE}"}}]"#);
    let job = parse_jobs(batch.as_bytes(), None).unwrap().remove(0);
    let row = request(&manager, &job, true);
    assert_eq!(row["ok"], true);
    let sent = fixture.post.calls.lock().unwrap();
    assert_eq!(sent[0].1, original.as_bytes());
    for word in [
        "fixture-key",
        "fixture+secret",
        "sample-value",
        "omit",
        &sent[0].0["x-signature"],
    ] {
        assert!(!row.to_string().contains(word));
    }
}

#[test]
fn kst_expiry_at_midnight() {
    for (stamp, midnight) in [
        ("2024-02-29 00:00:00", 1709132400),
        ("2024-03-01 00:00:00", 1709218800),
        ("2027-01-01 00:00:00", 1798729200),
    ] {
        let start = midnight - 3600;
        let mut reply = issue(start, 1);
        reply["expires_date"] = stamp.into();
        reply["expires_in"] = 7200.into();
        let token = token_info(&reply, start, start, "binding".into()).unwrap();
        assert_eq!(state(Some(&token), midnight - 601), "valid");
        assert_eq!(state(Some(&token), midnight - 600), "renew_due");
        assert_eq!(state(Some(&token), midnight - 1), "renew_due");
        assert_eq!(state(Some(&token), midnight), "expired");
        reply["expires_in"] = 1200.into();
        let early = token_info(&reply, start, start, "binding".into()).unwrap();
        assert_eq!(state(Some(&early), start + 1200), "expired");
    }
    for stamp in [
        "2023-02-29 00:00:00",
        "2024-03-01 24:00:00",
        "2024-02-29 23:59:60",
    ] {
        let mut reply = issue(1709132400, 1);
        reply["expires_date"] = stamp.into();
        assert!(token_info(&reply, 1709132400, 1709132400, "binding".into()).is_err());
    }
}

#[test]
fn expiry_boundaries() {
    let start = 1800000000;
    let mut v = issue(start, 1);
    v["expires_in"] = 7200.into();
    let token = token_info(&v, start, start, "binding".into()).unwrap();
    for (dt, s) in [
        (-1, "clock_changed"),
        (6599, "valid"),
        (6600, "renew_due"),
        (7200, "expired"),
    ] {
        assert_eq!(state(Some(&token), start + dt), s);
    }
    for (k, bad) in [
        ("expires_in", json!(600)),
        ("expires_in", json!(86401)),
        ("expires_date", json!("bad")),
        ("token_type", json!("Basic")),
        ("scope", json!("other")),
        ("access_token", json!("a\nb")),
    ] {
        let mut value = v.clone();
        value[k] = bad;
        assert!(token_info(&value, start, start, String::new()).is_err());
    }
}

#[test]
fn shared_cache_and_delayed_rejection() {
    let f = Setup::new();
    let managers = [f.profile("one"), f.profile("two")];
    assert_eq!(managers[0].status().unwrap()["token"], "missing");
    thread::scope(|s| {
        for i in 0..16 {
            let m = &managers[i % 2];
            s.spawn(move || {
                m.token(false).unwrap();
            });
        }
    });
    assert_eq!(f.post.issued.load(Ordering::SeqCst), 1);
    let old = managers[0].session(false, None).unwrap();
    assert_eq!(managers[1].token(true).unwrap()["issued"], true);
    managers[0]
        .invalidate(&old.token.access_token, true)
        .unwrap();
    assert_eq!(managers[0].token(false).unwrap()["issued"], false);
    assert_eq!(f.post.issued.load(Ordering::SeqCst), 2);
    managers[0].forget().unwrap();
    managers[1].forget().unwrap();
    assert!(f.vault.0.lock().unwrap().is_empty());
}

#[test]
fn one_retry() {
    let f = Setup::new();
    let m = f.profile("one");
    f.post.add(401, "EGW00121");
    let row = request(&m, &quote(), true);
    assert_eq!(row["ok"], true);
    assert_eq!(row["attempts"], 2);
    assert_eq!(f.post.issued.load(Ordering::SeqCst), 2);
    {
        let sent = f.post.calls.lock().unwrap();
        assert_ne!(sent[0].0["x-nonce"], sent[1].0["x-nonce"]);
    }
    f.post.add(401, "EGW00121");
    f.post.add(401, "EGW00121");
    let row = request(&m, &quote(), true);
    assert_eq!(row["attempts"], 2);
    assert_eq!(row["error"], "token_rejected");
    let next = request(&m, &quote(), true);
    assert_eq!(next["attempts"], 0);
    assert_eq!(next["error"], "token_rejected");
}

#[test]
fn never_replay_order() {
    let f = Setup::new();
    let m = f.profile("one");
    f.post.add(401, "EGW00121");
    let row = request(&m, &order(), false);
    assert_eq!(row["error"], "token_rejected");
    assert_eq!(row["attempts"], 1);
    assert_eq!(f.post.issued.load(Ordering::SeqCst), 1);
    assert_eq!(m.status().unwrap()["token"], "missing");
}

#[test]
fn key_rotation_before_order_send() {
    let replace = parse_jobs(
        br#"{"symbol":"KR7000000000","exchange":"KRX","order_type":"LIMIT","replace_type":"ALL","price":71000}"#,
        Some("/v1/domestic/stocks/orders/123456/replace"),
    ).unwrap().remove(0);
    let cancel = parse_jobs(
        br#"{"symbol":"KR7000000000","exchange":"KRX","cancel_type":"ALL"}"#,
        Some("/v1/domestic/stocks/orders/123456/cancel"),
    )
    .unwrap()
    .remove(0);
    for job in [order(), replace, cancel] {
        let f = Setup::new();
        let m = f.profile("one");
        let other = Manager::new("one", &f.vault, &f.limits, &f.post).unwrap();
        let changed = std::sync::atomic::AtomicBool::new(false);
        let row = client::request_if(&m, &job, false, || {
            // Rotate once between session preparation and the actual send.
            if f.post.issued.load(Ordering::SeqCst) > 0 && !changed.swap(true, Ordering::SeqCst) {
                other
                    .configure("fixture-updated".into(), "fixture+secret/&".into(), true)
                    .unwrap();
            }
            true
        });
        assert!(changed.load(Ordering::SeqCst));
        assert_eq!(row["error"], "profile_changed");
        assert_eq!(row["attempts"], 0);
        assert!(f.post.calls.lock().unwrap().is_empty());
    }
}

#[test]
fn interrupted_json_batch_stays_parseable() {
    let mut bytes = Vec::new();
    let code = write_results(
        true,
        |buf| {
            bytes.extend_from_slice(buf);
            Ok(())
        },
        |emit| {
            emit(json!({"ok":true,"id":"first"}))?;
            Err("engine_disconnected".into())
        },
    )
    .unwrap();
    assert_eq!(code, 2);
    assert_eq!(
        serde_json::from_slice::<Value>(&bytes).unwrap(),
        json!([
            {"ok":true,"id":"first"},
            {"ok":false,"error":"engine_disconnected","index":null}
        ])
    );
    let before = write_results(
        true,
        |_| panic!("unexpected output"),
        |_| Err("engine_disconnected".into()),
    );
    assert_eq!(before.unwrap_err().code, "engine_disconnected");
}

#[test]
fn no_retry_on_other_errors() {
    let f = Setup::new();
    let m = f.profile("one");
    for (status, code) in [
        (401, "EGW00202"),
        (401, "EGW00305"),
        (429, "EGW00200"),
        (502, "bad"),
        (504, "timeout"),
    ] {
        f.post.add(status, code);
        let row = request(&m, &quote(), true);
        assert_eq!(row["attempts"], 1);
        assert_eq!(row["http_status"], status);
        assert!(row["data"].is_null());
        assert!(!row.to_string().contains("suppressed"));
    }
    assert_eq!(f.post.issued.load(Ordering::SeqCst), 1);
}

#[test]
fn rolling_limit() {
    let f = Setup::new();
    let m = f.profile("one");
    f.post.add(401, "EGW00121");
    let jobs: Vec<_> = (0..20).map(|_| quote()).collect();
    execute(
        &jobs,
        10,
        false,
        |j| request(&m, j, true),
        |r| {
            assert_eq!(r["ok"], true);
            Ok(())
        },
    )
    .unwrap();
    let times = f.post.times.lock().unwrap();
    assert_eq!(times.len(), 23);
    for pair in times.windows(11) {
        assert!(pair[10] - pair[0] >= 1000);
    }
}

#[test]
fn array_and_stream_order() {
    let jobs: Vec<_> = (0..30)
        .map(|i| {
            let mut j = quote();
            j.index = i;
            j
        })
        .collect();
    for ordered in [true, false] {
        let mut values = Vec::new();
        execute(
            &jobs,
            4,
            ordered,
            |j| {
                if j.index == 0 {
                    thread::sleep(Duration::from_millis(60));
                }
                json!(j.index)
            },
            |v| {
                values.push(v.as_u64().unwrap());
                Ok(())
            },
        )
        .unwrap();
        assert_eq!(values[0] == 0, ordered);
        if !ordered {
            values.sort_unstable();
        }
        assert_eq!(values, (0..30).collect::<Vec<_>>());
    }
}

#[test]
fn validation() {
    for s in [
        "[]",
        "{}",
        r#"[{"body":{},"url":null}]"#,
        r#"[{"body":{},"body":{},"url":"x"}]"#,
    ] {
        assert!(parse_jobs(s.as_bytes(), None).is_err());
    }
    for s in [
        "/v1/oauth2/token",
        "/v1/oauth2/revoke",
        "/v1/bad?x=1",
        "//other.invalid/v1/sample",
    ] {
        assert!(parse_jobs(BODY, Some(s)).is_err());
    }
}

fn mixed() -> Vec<Job> {
    parse_jobs(include_bytes!("../../mixed.example.json"), None).unwrap()
}

#[test]
fn registered_products_only() {
    let f = Setup::new();
    let m = f.profile("main");
    let mut jobs = mixed();
    jobs.push(order());
    let err = preflight(&jobs, "main", &f.vault, &f.limits, &f.post)
        .err()
        .unwrap();
    assert_eq!((err.code, err.index), ("product_not_configured", Some(2)));
    assert!(f.post.times.lock().unwrap().is_empty());
    jobs.pop();
    let selected = preflight(&jobs, "main", &f.vault, &f.limits, &f.post).unwrap();
    let mut out = Vec::new();
    execute(
        &jobs,
        4,
        true,
        |j| match &selected[j.product] {
            Some(manager) => request(manager, j, true),
            None => missing(j),
        },
        |v| {
            out.push(v);
            Ok(())
        },
    )
    .unwrap();
    assert_eq!(
        out.iter()
            .map(|r| r["attempts"].as_u64().unwrap())
            .collect::<Vec<_>>(),
        [1, 1, 0, 0]
    );
    assert_eq!(out[2]["product"], "210");
    assert_eq!(out[3]["product"], "220");
    assert_eq!(out[2]["error"], "product_not_configured");
    assert_eq!(out[3]["error"], "product_not_configured");
    assert_eq!(request(&m, &jobs[2], true)["error"], "product_mismatch");
    assert_eq!(f.post.calls.lock().unwrap().len(), 2);
    assert_eq!(f.post.issued.load(Ordering::SeqCst), 1);
}

#[test]
fn product_key_isolation() {
    struct AccountsPost(Mutex<[usize; 3]>);
    impl Post for AccountsPost {
        fn post(&self, path: &str, values: &Headers, body: &[u8]) -> Result<(u16, Value)> {
            let mut grants = self.0.lock().unwrap();
            let index = |code: &str| PRODUCTS.iter().position(|p| *p == code).unwrap();
            if path == TOKEN_PATH {
                let form: HashMap<_, _> = form_urlencoded::parse(body).into_owned().collect();
                let code = form["client_id"].strip_prefix("key-").unwrap();
                assert_eq!(form["client_secret"], format!("secret-{code}"));
                grants[index(code)] += 1;
                let mut result = issue(auth::now_seconds(), 1);
                result["access_token"] = format!("value-{code}-{}", grants[index(code)]).into();
                return Ok((200, result));
            }
            let code = match path {
                QUOTE | "/v1/overseas/stocks/quotes" => "010",
                "/v1/domestic/derivatives/quotes" => "210",
                "/v1/overseas/derivatives/quotes" => "220",
                _ => panic!("unexpected route"),
            };
            assert_eq!(
                values["Authorization"],
                format!("Bearer value-{code}-{}", grants[index(code)])
            );
            assert_eq!(
                values["x-signature"],
                signature(
                    &format!("secret-{code}"),
                    path,
                    body,
                    &values["x-timestamp"],
                    &values["x-nonce"]
                )
            );
            if code == "210" && grants[index(code)] == 1 {
                return Ok((401, json!({"code":"EGW00121"})));
            }
            Ok((200, json!({"code":"MC0000"})))
        }
    }
    let f = Setup::new();
    let post = AccountsPost(Mutex::new([0; 3]));
    for code in PRODUCTS {
        let manager = Manager::for_product("one", code, &f.vault, &f.limits, &post).unwrap();
        manager
            .configure(format!("key-{code}"), format!("secret-{code}"), false)
            .unwrap();
    }
    let jobs = mixed();
    let selected = preflight(&jobs, "one", &f.vault, &f.limits, &post).unwrap();
    let mut attempts = Vec::new();
    execute(
        &jobs,
        4,
        true,
        |j| request(selected[j.product].as_ref().unwrap(), j, true),
        |r| {
            assert_eq!(r["ok"], true);
            attempts.push(r["attempts"].as_u64().unwrap());
            Ok(())
        },
    )
    .unwrap();
    assert_eq!(attempts, [1, 1, 2, 1]);
    assert_eq!(*post.0.lock().unwrap(), [1, 2, 1]);
    selected["210"].as_ref().unwrap().forget().unwrap();
    for code in ["010", "220"] {
        assert_eq!(
            selected[code].as_ref().unwrap().token(false).unwrap()["issued"],
            false
        );
    }
}

#[test]
fn migration_and_duplicate_key() {
    let f = Setup::new();
    let raw = json!({"v":1,"client_id":"legacy-id","client_secret":"legacy-value"});
    f.vault.write("p-old", raw.to_string().as_bytes()).unwrap();
    let manager = Manager::for_product("one", "220", &f.vault, &f.limits, &f.post).unwrap();
    assert_eq!(manager.account_status().unwrap()["configured"], false);
    assert_eq!(manager.migrate("old").unwrap()["migrated"], true);
    assert!(f.vault.read("p-old").unwrap().is_none());
    assert_eq!(manager.status().unwrap()["product"], "220");
    let other = Manager::for_product("one", "210", &f.vault, &f.limits, &f.post).unwrap();
    let err = other
        .configure("legacy-id".into(), "other".into(), false)
        .unwrap_err();
    assert_eq!(err.code, "duplicate_app_key");
    assert_eq!(other.account_status().unwrap()["configured"], false);
    assert!(f.post.times.lock().unwrap().is_empty());
}

#[test]
#[ignore = "run from checks/interop.py with the Python registration lock"]
fn shared_registration() {
    let dir = PathBuf::from(std::env::var_os("HANA_OFFLINE_LOCK_DIR").unwrap());
    let name = "p-fixture.010";
    if std::env::var_os("HANA_OFFLINE_READER").is_some() {
        // A Python order still holds this registration through its send.
        assert!(limits::try_lock(&dir.join(format!("r-{name}")))
            .unwrap()
            .is_none());
        return;
    }
    let limits = Limits::at(dir).unwrap();
    let (lease, value) = limits.registration(name, false).unwrap();
    assert_eq!(value, 1);
    drop(lease);
    let (_lease, value) = limits.registration(name, true).unwrap();
    assert_eq!(value, 2);
}

#[test]
#[ignore = "run from checks/interop.py using a temporary directory"]
fn shared_slots() {
    let Some(dir) = std::env::var_os("HANA_OFFLINE_LOCK_DIR") else {
        return;
    };
    let limits = Limits::at(dir.into()).unwrap();
    let times: Vec<_> = (0..13)
        .map(|_| limits.send("fixture", ticks).unwrap())
        .collect();
    println!("slot_times={times:?}");
}

use crate::socket::Socket;
use crate::stream::{Feed, Worker};
use crate::subscriptions::{catalog, plan};
use std::sync::Arc;
type Messages = Arc<Mutex<Vec<(u64, Value)>>>;

#[derive(Default, Clone)]
struct Buffer(Arc<Mutex<Vec<u8>>>);
impl Write for Buffer {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        self.0.lock().unwrap().extend_from_slice(bytes);
        Ok(bytes.len())
    }
    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}
impl Buffer {
    fn rows(&self) -> Vec<Value> {
        let s = String::from_utf8(self.0.lock().unwrap().clone()).unwrap();
        for x in [
            "fixture-key",
            "fixture+secret",
            "sample-value",
            "Bearer",
            "omit-this",
        ] {
            assert!(!s.contains(x));
        }
        s.lines()
            .map(|l| serde_json::from_str(l).unwrap())
            .collect()
    }
}
fn sub() -> Value {
    json!({"channel":"domestic.stocks.trades.krx","symbols":["005930"]})
}
fn tick() -> Value {
    json!({"type":"message","channel":"domestic.stocks.trades.krx","symbol":"005930",
        "header":{"authorization":"omit-this"},"data":{"current_price":"070100","change_rate":"-0.4200","account_number":"omit-this"}})
}

struct Fake<'a> {
    sent: Messages,
    frames: VecDeque<Value>,
    rotate: Option<&'a Manager<'a>>,
}
impl Socket for Fake<'_> {
    fn send(&mut self, text: String) -> Result<()> {
        self.sent
            .lock()
            .unwrap()
            .push((ticks()?, serde_json::from_str(&text).unwrap()));
        Ok(())
    }
    fn poll(&mut self, timeout: Duration) -> Result<Option<String>> {
        if let Some(m) = self.rotate.take() {
            m.session(true, None)?;
        }
        if self.frames.front() == Some(&json!("on_update")) {
            if self.sent.lock().unwrap().len() == 1 {
                thread::sleep(timeout);
                return Ok(None);
            }
            self.frames.pop_front();
        }
        match self.frames.pop_front() {
            Some(Value::Null) => Err("disconnected".into()),
            Some(v) => Ok(Some(v.to_string())),
            None => {
                thread::sleep(timeout);
                Ok(None)
            }
        }
    }
}
type Observations = (Result<()>, Vec<Value>, Vec<Value>, Messages, usize);
fn stream_run(frames: Vec<Vec<Value>>, limit: &str, rotate: bool) -> Observations {
    let f = Setup::new();
    let m = f.profile("one");
    let opts = Options::from([("--seconds", "8"), ("--max-events", limit)]);
    let out = Buffer::default();
    let err = Buffer::default();
    let sent = Messages::default();
    let feed = Feed::new(&opts, Box::new(out.clone()), Box::new(err.clone()));
    let prepared = plan(&json!([sub()]), None).unwrap();
    let mut worker = Worker::new(&feed, &prepared.connections[0], &m);
    if rotate {
        worker.check_every(Duration::from_millis(100));
    }
    let mut scripts = frames.into_iter();
    let result = worker.work(|_| {
        Ok(Fake {
            sent: sent.clone(),
            frames: scripts.next().unwrap().into(),
            rotate: rotate.then_some(&m),
        })
    });
    (
        result,
        out.rows(),
        err.rows(),
        sent,
        f.post.issued.load(Ordering::SeqCst),
    )
}
#[test]
fn market_output_and_unsubscribed_frames() {
    let mut wrong = tick();
    wrong["symbol"] = "000660".into();
    let mut other = tick();
    other["channel"] = "domestic.stocks.orders".into();
    let (res, rows, status, sent, _) = stream_run(
        vec![vec![wrong, other, json!({"type":"future"}), tick()]],
        "1",
        false,
    );
    res.unwrap();
    assert_eq!(rows.len(), 1);
    assert_eq!(
        rows[0]["data"],
        json!({"current_price":"070100","change_rate":"-0.4200"})
    );
    assert_eq!(status.last().unwrap()["event"], "first_message");
    assert_eq!(
        sent.lock().unwrap()[0].1,
        json!({"header":{"authorization":format!("Bearer {}",issue(1800000000,1)["access_token"].as_str().unwrap())},"body":{"subscribe":sub()}})
    );
}
#[test]
fn stream_token_update() {
    let (res, rows, status, sent, count) =
        stream_run(vec![vec![json!("on_update"), tick()]], "1", true);
    res.unwrap();
    let sent = sent.lock().unwrap();
    assert_eq!((rows.len(), sent.len(), count), (1, 2, 2));
    assert_eq!(
        sent[1].1,
        json!({"header":{"authorization":format!("Bearer {}",issue(1800000000,2)["access_token"].as_str().unwrap())},"body":{}})
    );
    assert!(sent[1].0 - sent[0].0 >= 500);
    assert!(status.iter().any(|e| e["event"] == "token_updated"));
}
#[test]
fn reconnect_and_detect_gap() {
    let (res, rows, status, sent, count) =
        stream_run(vec![vec![tick(), Value::Null], vec![tick()]], "2", false);
    res.unwrap();
    assert_eq!(count, 1);
    assert_eq!(rows[1]["generation"], 2);
    let log = sent.lock().unwrap();
    assert_eq!(log[0].1, log[1].1);
    let resumed = status.last().unwrap();
    assert_eq!(resumed["event"], "resumed");
    assert_eq!(resumed["last_received_at_ms"], rows[0]["received_at_ms"]);
    assert_eq!(resumed["at_ms"], rows[1]["received_at_ms"]);
}
#[test]
fn stop_after_second_rejection() {
    let reject = json!({"type":"error","error":{"code":"EGW00121","message":"omit-this"}});
    let (res, rows, _, sent, count) =
        stream_run(vec![vec![reject.clone()], vec![reject]], "1", false);
    assert_eq!(res.unwrap_err().code, "token_rejected");
    assert_eq!(count, 2);
    assert!(rows.is_empty());
    let log = sent.lock().unwrap();
    assert_ne!(log[0].1, log[1].1);
}
#[test]
fn terminal_stream_errors() {
    for code in [
        "10011",
        "EGW00311",
        "EWS10003",
        "ESW10003",
        "EWS10005",
        "omit-this",
    ] {
        let frame = json!({"type":"error","error":{"code":code}});
        let (res, rows, _, _, n) = stream_run(vec![vec![frame]], "1", false);
        assert_eq!(n, 1);
        assert!(rows.is_empty());
        assert_eq!(
            res.unwrap_err().code,
            if code == "omit-this" {
                "stream_rejected"
            } else {
                code
            }
        );
    }
    let mut secret = tick();
    secret["data"]["current_price"] = "sample-value-1".into();
    let (res, rows, _, _, _) = stream_run(vec![vec![secret]], "1", false);
    assert_eq!(res.unwrap_err().code, "sensitive_frame");
    assert!(rows.is_empty());
}
#[test]
fn stream_limits() {
    assert_eq!(catalog().channels.len(), 54);
    let mut row = sub();
    row["symbols"] = json!((0..60).map(|i| format!("{i:06}")).collect::<Vec<_>>());
    let p = plan(&json!([row, row]), None).unwrap();
    assert_eq!(p.count, 60);
    assert_eq!(p.connections.len(), 2);
    assert_eq!(
        plan(&json!([row, sub()]), None).err().unwrap().code,
        "subscription_limit"
    );
    let f = Setup::new();
    let held = f.limits.streams("fixture", 2).unwrap();
    assert_eq!(
        f.limits.streams("fixture", 1).unwrap_err().code,
        "connection_limit"
    );
    drop(held);
    assert!(f.limits.streams("fixture", 2).is_ok());
}
#[test]
#[ignore = "Run from checks/interop.py with temporary slots."]
fn shared_stream_slots() {
    let root = PathBuf::from(std::env::var_os("HANA_OFFLINE_LOCK_DIR").unwrap());
    let limits = Limits::at(root).unwrap();
    let _second = limits.streams("fixture", 1).unwrap();
    assert_eq!(
        limits.streams("fixture", 1).unwrap_err().code,
        "connection_limit"
    );
}
