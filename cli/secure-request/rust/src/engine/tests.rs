//! Real local pipes, a memory vault and scripted REST/WebSocket transports.
use super::*;
use crate::{
    auth::Manager,
    protocol::{signature, Headers, TOKEN_PATH},
    tests::{issue, Memory},
};
use std::{
    fs,
    sync::{atomic::AtomicUsize, mpsc as sync, Mutex},
};
use tokio::{sync::mpsc, time::timeout};

const DOMESTIC: &str = "domestic.stocks.orders";
const OVERSEAS: &str = "overseas.stocks.orders";
const WAIT: Duration = Duration::from_secs(6);
type Pipe = BufReader<ipc::Client>;

#[derive(Default)]
struct Broker {
    tokens: AtomicUsize,
    calls: Mutex<Vec<(String, Vec<u8>)>>,
    fail: AtomicBool,
}
impl Post for Arc<Broker> {
    fn post(&self, path: &str, headers: &Headers, payload: &[u8]) -> Result<(u16, Value)> {
        if path == TOKEN_PATH {
            let n = self.tokens.fetch_add(1, Ordering::SeqCst) + 1;
            return Ok((200, issue(crate::auth::now_seconds(), n)));
        }
        assert_eq!(
            headers["x-signature"],
            signature(
                "fixture+secret/&",
                path,
                payload,
                &headers["x-timestamp"],
                &headers["x-nonce"]
            )
        );
        self.calls
            .lock()
            .unwrap()
            .push((path.into(), payload.to_vec()));
        if self.fail.load(Ordering::SeqCst) {
            return Err("network_error".into());
        }
        Ok((
            201,
            json!({"code":"MC0000","request_id":"sample","token":"omit"}),
        ))
    }
}

struct MockSocket {
    frames: sync::Receiver<Value>,
    commands: mpsc::UnboundedSender<Value>,
}
impl Socket for MockSocket {
    fn send(&mut self, text: String) -> Result<()> {
        let envelope: Value = serde_json::from_str(&text).unwrap();
        assert!(envelope["header"]["authorization"]
            .as_str()
            .unwrap()
            .starts_with("Bearer sample-value-"));
        self.commands
            .send(envelope["body"].clone())
            .map_err(|_| "disconnected".into())
    }
    fn poll(&mut self, duration: Duration) -> Result<Option<String>> {
        match self.frames.recv_timeout(duration) {
            Err(sync::RecvTimeoutError::Timeout) => Ok(None),
            Err(_) | Ok(Value::Null) => Err("disconnected".into()),
            Ok(frame) => Ok(Some(frame.to_string())),
        }
    }
}
struct Wire {
    frames: sync::Sender<Value>,
    commands: mpsc::UnboundedReceiver<Value>,
}
impl Wire {
    async fn expect(&mut self, op: &str, channel: &str) {
        let body = timeout(WAIT, self.commands.recv()).await.unwrap().unwrap();
        assert_eq!(body, json!({(op):{"channel":channel}}));
    }
    async fn closed(&mut self) {
        assert!(timeout(WAIT, self.commands.recv()).await.unwrap().is_none());
    }
}
struct Fixture {
    backend: Arc<Backend>,
    broker: Arc<Broker>,
    wires: mpsc::UnboundedReceiver<Wire>,
}
fn grants() -> access::Grants {
    let client = |id: &str, permissions: &[&str]| {
        json!({
            "name": id, "token_sha256":crate::protocol::sha256(id.repeat(64).as_bytes()),
            "permissions":permissions
        })
    };
    let manifest = json!({"clients":[
        client("a",&["read","order","fills","account","stop"]),
        client("b",&["read"]), client("c",&["order"]), client("d",&["fills"]), client("e",&["stop"])
    ]});
    access::Grants::parse(manifest.to_string().as_bytes()).unwrap()
}

impl Fixture {
    async fn connect(&self) -> Pipe {
        self.authorized("a").await
    }
    async fn authorized(&self, id: &str) -> Pipe {
        let mut pipe = self.anonymous().await;
        let result = call(&mut pipe, json!({"op":"auth","token":id.repeat(64)})).await;
        assert_eq!(result, json!({"ok":true, "event":"authorized"}));
        pipe
    }
    async fn anonymous(&self) -> Pipe {
        BufReader::new(
            ipc::connect(&self.backend.limits, &self.backend.profile)
                .await
                .unwrap(),
        )
    }
    async fn wire(&mut self) -> Wire {
        timeout(WAIT, self.wires.recv()).await.unwrap().unwrap()
    }
    async fn subscribe(&self, channel: &str, sent: bool) -> Pipe {
        let mut pipe = self.connect().await;
        let r = call(&mut pipe, json!({"op":"fills","channel":channel})).await;
        assert_eq!(r["event"], "registered");
        assert_eq!(r["subscription_sent"], sent);
        pipe
    }
    fn quiet(&self) {
        assert!(self.wires.is_empty());
        assert!(self.broker.calls.lock().unwrap().is_empty());
        assert_eq!(self.broker.tokens.load(Ordering::SeqCst), 0);
    }
}

fn with_server(orders: bool, test: impl AsyncFnOnce(&mut Fixture)) {
    with_server_in(orders, None, test)
}

fn with_server_in(
    orders: bool,
    home: Option<&std::path::Path>,
    test: impl AsyncFnOnce(&mut Fixture),
) {
    with_products(orders, home, &[], test)
}

fn with_products(
    orders: bool,
    home: Option<&std::path::Path>,
    products: &[&str],
    test: impl AsyncFnOnce(&mut Fixture),
) {
    with_start(
        home,
        products,
        |backend| {
            if orders {
                backend.prepare_orders().unwrap();
            }
        },
        test,
    )
}

fn with_start(
    home: Option<&std::path::Path>,
    products: &[&str],
    prepare: impl FnOnce(&mut Backend),
    test: impl AsyncFnOnce(&mut Fixture),
) {
    with_policy(home, products, prepare, ipc::Policy::default(), test)
}

fn with_policy(
    home: Option<&std::path::Path>,
    products: &[&str],
    prepare: impl FnOnce(&mut Backend),
    policy: ipc::Policy,
    test: impl AsyncFnOnce(&mut Fixture),
) {
    static SEQ: AtomicUsize = AtomicUsize::new(0);
    let profile = format!(
        "he-{}-{}",
        std::process::id(),
        SEQ.fetch_add(1, Ordering::Relaxed)
    );
    let root = match home {
        Some(dir) => dir.join(".hana-secure-v1"),
        None => std::env::temp_dir().join(format!("{profile}-{}", crate::limits::ticks().unwrap())),
    };
    assert!(!root.exists());
    let broker = Arc::new(Broker::default());
    let (tx, wires) = mpsc::unbounded_channel();
    let mut backend = Backend {
        profile,
        grants: grants(),
        approvals: None,
        limits: Limits::at(root.clone()).unwrap(),
        http: Box::new(broker.clone()),
        vault: Box::<Memory>::default(),
        dial: Box::new(move |_| {
            let (frames, input) = sync::channel();
            let (commands, output) = mpsc::unbounded_channel();
            tx.send(Wire {
                frames,
                commands: output,
            })
            .map_err(|_| "disconnected")?;
            Ok(Box::new(MockSocket {
                frames: input,
                commands,
            }))
        }),
        stopping: AtomicBool::new(false),
    };
    Manager::for_product(
        &backend.profile,
        "010",
        &*backend.vault,
        &backend.limits,
        &*backend.http,
    )
    .unwrap()
    .configure("fixture-key".into(), "fixture+secret/&".into(), false)
    .unwrap();
    for &code in products {
        backend
            .account(code)
            .unwrap()
            .configure(format!("fixture-{code}"), "fixture+secret/&".into(), false)
            .unwrap();
    }
    prepare(&mut backend);
    let backend = Arc::new(backend);
    runtime().unwrap().block_on(async {
        let listener = ipc::Listener::bind(&backend.limits, &backend.profile).unwrap();
        let halt = Arc::new(Notify::new());
        let server = tokio::spawn(Server::serve(
            backend.clone(),
            halt.clone(),
            listener,
            policy,
        ));
        let mut fixture = Fixture {
            backend,
            broker,
            wires,
        };
        test(&mut fixture).await;
        halt.notify_one();
        timeout(WAIT, server).await.unwrap().unwrap().unwrap();
    });
    for item in fs::read_dir(&root).unwrap() {
        fs::remove_file(item.unwrap().path()).unwrap();
    }
    fs::remove_dir(root).unwrap();
}
async fn read(pipe: &mut Pipe) -> Value {
    let line = timeout(WAIT, ipc::read_line(pipe, 65536))
        .await
        .unwrap()
        .unwrap()
        .unwrap();
    serde_json::from_slice(&line).unwrap()
}
async fn call(pipe: &mut Pipe, cmd: Value) -> Value {
    ipc::write_line(pipe.get_mut(), &cmd.to_string())
        .await
        .unwrap();
    read(pipe).await
}
async fn event(pipe: &mut Pipe, name: &str) {
    let row = read(pipe).await;
    assert_eq!(row["event"], name, "{row}");
}
fn order() -> Value {
    let v: Value = serde_json::from_str(include_str!("../../../checks/signature.json")).unwrap();
    json!({"op":"request","url":v["path"],"input":v["body"],"allow_order":true})
}
fn fill(channel: &str) -> Value {
    json!({"type":"message","channel":channel,"event_type":"ORDER_FILLED",
        "data":{"order_id":"000123","event_quantity":"000001","event_price":"00071500.00"}})
}

#[test]
fn approvals_are_pinned_before_the_first_order() {
    for change in [
        "replace",
        "replace_back",
        "same_key_reenroll",
        "delete_and_register",
    ] {
        with_server(true, async |f| {
            let mut p = f.connect().await;
            let account = f.backend.account("010").unwrap();
            let set = |key: &str| {
                account
                    .configure(key.into(), "fixture+secret/&".into(), true)
                    .unwrap()
            };
            if change.starts_with("replace") {
                set("fixture-updated");
                if change == "replace_back" {
                    set("fixture-key");
                }
            } else {
                account.forget().unwrap();
                if change == "delete_and_register" {
                    assert_eq!(
                        call(&mut p, order()).await["error"],
                        "product_not_configured"
                    );
                    assert_eq!(
                        call(&mut p, json!({"op":"status"})).await["orders_enabled"],
                        false
                    );
                }
                set(if change == "same_key_reenroll" {
                    "fixture-key"
                } else {
                    "fixture-updated"
                });
            }
            assert_eq!(
                call(&mut p, order()).await["error"],
                "order_blocked",
                "{change}"
            );
            assert_eq!(
                call(&mut p, json!({"op":"status"})).await["orders_enabled"],
                false
            );
            f.quiet();
        });
    }
}

#[test]
fn fresh_approval_for_the_reenrolled_product() {
    with_start(
        None,
        &[],
        |backend| {
            backend.prepare_orders().unwrap();
            let m = backend.account("010").unwrap();
            m.forget().unwrap();
            m.configure("fixture-key".into(), "fixture+secret/&".into(), false)
                .unwrap();
            assert!(backend.approved_products().unwrap().is_empty());
            // Only another startup can capture a fresh grant.
            backend.prepare_orders().unwrap();
        },
        async |f| {
            let mut pipe = f.connect().await;
            let mut request = order();
            request["allow_order"] = false.into();
            assert_eq!(call(&mut pipe, request).await["error"], "order_blocked");
            f.quiet();
            assert_eq!(call(&mut pipe, order()).await["ok"], true);
            assert_eq!(f.broker.calls.lock().unwrap().len(), 1);
        },
    );
}

#[test]
fn approval_is_separate_for_each_product_and_does_not_grow() {
    with_products(true, None, &["210"], async |f| {
        let mut p = f.connect().await;
        let ks = f.backend.account("010").unwrap();
        ks.token(true).unwrap();
        assert_eq!(call(&mut p, order()).await["ok"], true);
        ks.configure(
            "same-profile-new-key".into(),
            "fixture+secret/&".into(),
            true,
        )
        .unwrap();
        f.backend
            .account("220")
            .unwrap()
            .configure("another-product".into(), "fixture+secret/&".into(), false)
            .unwrap();
        let info = call(&mut p, json!({"op":"status"})).await;
        assert_eq!(info["orders_enabled"], true);
        assert_eq!(info["order_products"], json!(["210"]));
        let futures = |path: &str, symbol: &str| {
            json!({"op":"request","allow_order":true,
            "url":path,"body":{"symbol":symbol,"side":"BUY","order_type":"LIMIT","quantity":1,"price":350}})
        };
        let domestic = futures("/v1/domestic/derivatives/orders/create", "A0173000");
        let overseas = futures("/v1/overseas/derivatives/orders/create", "ESH7");
        assert_eq!(call(&mut p, order()).await["error"], "order_blocked");
        assert_eq!(
            call(&mut p, overseas.clone()).await["error"],
            "order_blocked"
        );
        let batch = json!({"op":"request","allow_order":true,"batch":[
            {"url":domestic["url"],"body":domestic["body"]},
            {"url":overseas["url"],"body":overseas["body"]}]});
        assert_eq!(call(&mut p, batch).await["error"], "order_blocked");
        assert_eq!(f.broker.calls.lock().unwrap().len(), 1);
        assert_eq!(call(&mut p, domestic).await["ok"], true);
        assert_eq!(f.broker.calls.lock().unwrap().len(), 2);
    });
}

#[test]
#[ignore = "run by checks/run.py with an isolated HOME and the compiled CLI"]
fn external_fills_consumer() {
    let cli = std::env::var_os("HANA_TEST_BINARY").unwrap();
    let home = std::path::PathBuf::from(std::env::var_os("HANA_TEST_HOME").unwrap());
    assert!(home.is_absolute() && home.read_dir().unwrap().next().is_none());
    with_server_in(false, Some(&home), async |f| {
        f.quiet();
        let mut command = std::process::Command::new(cli);
        command
            .env("HOME", &home)
            .env("USERPROFILE", &home)
            .args([
                "--profile",
                &f.backend.profile,
                "fills",
                "--channel",
                DOMESTIC,
            ])
            .args(["--max-events", "2", "--seconds", "5"]);
        let child = tokio::task::spawn_blocking(move || {
            use std::{io::Write, process::Stdio};
            let mut process = command
                .arg("--auth-stdin")
                .stdin(Stdio::piped())
                .stdout(Stdio::piped())
                .stderr(Stdio::piped())
                .spawn()
                .unwrap();
            writeln!(process.stdin.take().unwrap(), "{}", "d".repeat(64)).unwrap();
            process.wait_with_output().unwrap()
        });
        let mut wire = f.wire().await;
        wire.expect("subscribe", DOMESTIC).await;
        // Feed non-fill traffic and two partial fills on one order, as a broker would.
        let mut accepted = fill(DOMESTIC);
        accepted["event_type"] = "ORDER_ACCEPTED".into();
        let first = fill(DOMESTIC);
        let mut second = first.clone();
        second["data"]["event_quantity"] = "000002".into();
        for frame in [accepted, first.clone(), fill(OVERSEAS), second.clone()] {
            wire.frames.send(frame).unwrap();
        }
        let result = timeout(WAIT, child).await.unwrap().unwrap();
        assert!(result.status.success());
        let lines = |raw: &[u8]| {
            std::str::from_utf8(raw)
                .unwrap()
                .lines()
                .map(|line| serde_json::from_str::<Value>(line).unwrap())
                .collect::<Vec<_>>()
        };
        assert_eq!(lines(&result.stdout), [first, second]);
        let notices = lines(&result.stderr);
        let events: Vec<_> = notices
            .iter()
            .map(|row| row["event"].as_str().unwrap())
            .collect();
        assert_eq!(events, ["registered", "connected", "subscription_sent"]);
        wire.expect("unsubscribe", DOMESTIC).await;
        wire.closed().await;
        let mut control = f.connect().await;
        let status = call(&mut control, json!({"op":"status"})).await;
        assert_eq!(status["subscriptions"], json!([]));
        assert!(f.broker.calls.lock().unwrap().is_empty());
        assert!(f.wires.is_empty());
    });
}

#[test]
fn no_implicit_orders_or_subscriptions() {
    with_server(false, async |f| {
        let mut p = f.connect().await;
        let status = call(&mut p, json!({"op":"status"})).await;
        assert_eq!(status["subscriptions"], json!([]));
        assert_eq!(status["orders_enabled"], false);
        assert_eq!(call(&mut p, order()).await["error"], "order_blocked");
        let mut preview = order();
        preview["op"] = "preview".into();
        assert_eq!(call(&mut p, preview).await["order"], true);
        let invalid = json!({"op":"fills","channel":"domestic.stocks.trades.krx"});
        assert_eq!(call(&mut p, invalid).await["error"], "channel_not_allowed");
        f.quiet();
    });
}

#[test]
fn reuses_validation_signing_and_session_without_replaying_orders() {
    with_server(true, async |f| {
        let mut p = f.connect().await;
        let mut cmd = order();
        cmd.as_object_mut().unwrap().remove("allow_order");
        assert_eq!(call(&mut p, cmd).await["error"], "order_blocked");
        let order = order();
        let url = &order["url"];
        let body: Value = serde_json::from_str(order["input"].as_str().unwrap()).unwrap();
        let batch = json!({"op":"request","allow_order":true,"batch":[
            {"url":url,"body":body}, {"url":url,"body":{}}]});
        let invalid = call(&mut p, batch).await;
        assert_eq!(invalid["index"], 1);
        assert_eq!(invalid["error"], "missing_field");
        f.quiet();
        let raw = order["input"]
            .as_str()
            .unwrap()
            .replace("71500", " 71500.00");
        let text = format!(r#"{{"op":"request","url":{url},"body":{raw},"allow_order":true}}"#);
        ipc::write_line(p.get_mut(), &text).await.unwrap();
        let reply = read(&mut p).await;
        assert_eq!(reply["ok"], true, "{reply}");
        assert_eq!(reply["attempts"], 1);
        assert!(reply["data"].get("token").is_none());
        assert_eq!(
            f.broker.calls.lock().unwrap()[0],
            (url.as_str().unwrap().into(), raw.into_bytes())
        );
        f.broker.fail.store(true, Ordering::SeqCst);
        let failed = call(&mut p, order).await;
        assert_eq!(failed["error"], "network_error");
        assert_eq!(failed["attempts"], 1);
        assert_eq!(f.broker.tokens.load(Ordering::SeqCst), 1);
        assert_eq!(f.broker.calls.lock().unwrap().len(), 2);
        assert_eq!(
            call(&mut p, json!({"op":"status"})).await["subscriptions"],
            json!([])
        );
        assert!(f.wires.is_empty());
    });
}

#[test]
fn receivers_share_one_socket_and_only_get_current_account_fills() {
    with_server(false, async |f| {
        let mut first = f.subscribe(DOMESTIC, false).await;
        let mut wire = f.wire().await;
        wire.expect("subscribe", DOMESTIC).await;
        event(&mut first, "connected").await;
        event(&mut first, "subscription_sent").await;
        let mut second = f.subscribe(DOMESTIC, true).await;
        let mut control = f.connect().await;
        let status = call(&mut control, json!({"op":"status"})).await;
        assert_eq!(status["subscriptions"][0]["receivers"], 2);
        let mut foreign = f.subscribe(OVERSEAS, false).await;
        wire.expect("subscribe", OVERSEAS).await;
        event(&mut foreign, "subscription_sent").await;
        for kind in [
            "ORDER_ACCEPTED",
            "ORDER_CANCELLED",
            "FILL_CORRECTED",
            "FILL_CANCELLED",
        ] {
            let mut row = fill(DOMESTIC);
            row["event_type"] = kind.into();
            wire.frames.send(row).unwrap();
        }
        wire.frames
            .send(fill("domestic.derivatives.orders.day"))
            .unwrap();
        wire.frames.send(json!({"type":"heartbeat"})).unwrap();
        let mut raw = fill(DOMESTIC);
        raw["header"] = json!({"authorization":"Bearer sample-value-1"});
        raw["data"]["unknown_field"] = "omit".into();
        for _ in 0..2 {
            wire.frames.send(raw.clone()).unwrap();
            assert_eq!(read(&mut first).await, fill(DOMESTIC));
            assert_eq!(read(&mut second).await, fill(DOMESTIC));
        }
        wire.frames.send(fill(OVERSEAS)).unwrap();
        assert_eq!(read(&mut foreign).await, fill(OVERSEAS));
        assert_eq!(
            call(&mut first, json!({"op":"unsubscribe"})).await["event"],
            "unsubscribed"
        );
        wire.frames.send(fill(DOMESTIC)).unwrap();
        assert_eq!(read(&mut second).await, fill(DOMESTIC));
        drop(second);
        wire.expect("unsubscribe", DOMESTIC).await;
        assert_eq!(
            call(&mut foreign, json!({"op":"unsubscribe"})).await["event"],
            "unsubscribed"
        );
        wire.expect("unsubscribe", OVERSEAS).await;
        wire.closed().await;
        assert_eq!(
            call(&mut control, json!({"op":"status"})).await["subscriptions"],
            json!([])
        );
        assert!(f.wires.is_empty());
        assert!(f.broker.calls.lock().unwrap().is_empty());
        assert_eq!(f.broker.tokens.load(Ordering::SeqCst), 1);
    });
}

#[test]
fn key_changes_end_existing_and_joining_fill_receivers() {
    for expected in ["profile_changed", "product_not_configured"] {
        with_server(false, async |f| {
            let mut first = f.subscribe(DOMESTIC, false).await;
            let mut wire = f.wire().await;
            wire.expect("subscribe", DOMESTIC).await;
            event(&mut first, "connected").await;
            event(&mut first, "subscription_sent").await;
            let mut second = f.connect().await;
            let account = f.backend.account("010").unwrap();
            if expected == "profile_changed" {
                account
                    .configure("another-key".into(), "fixture+secret/&".into(), true)
                    .unwrap();
            } else {
                account.forget().unwrap();
            }
            let response = call(&mut second, json!({"op":"fills","channel":DOMESTIC})).await;
            let _ = wire.frames.send(fill(DOMESTIC));
            assert_eq!(response["error"], expected);
            assert_eq!(read(&mut first).await["error"], expected);
            let mut control = f.connect().await;
            assert_eq!(
                call(&mut control, json!({"op":"status"})).await["subscriptions"],
                json!([])
            );
            assert!(f.wires.is_empty());
            assert_eq!(f.broker.tokens.load(Ordering::SeqCst), 1);
        });
    }
}

#[test]
fn idle_fill_receiver_stops_after_key_change() {
    with_server(false, async |f| {
        let mut pipe = f.subscribe(DOMESTIC, false).await;
        let mut wire = f.wire().await;
        wire.expect("subscribe", DOMESTIC).await;
        event(&mut pipe, "connected").await;
        event(&mut pipe, "subscription_sent").await;
        f.backend.account("010").unwrap().forget().unwrap();
        assert_eq!(read(&mut pipe).await["error"], "product_not_configured");
        wire.closed().await;
        assert!(f.wires.is_empty());
    });
}

#[test]
fn queued_fills_are_discarded_after_key_change() {
    with_server(false, async |f| {
        let hub = fills::Hub::new(f.backend.clone());
        let mut previous = hub.register(DOMESTIC).await.unwrap();
        let mut old = f.wire().await;
        old.expect("subscribe", DOMESTIC).await;
        for event in ["registered", "connected", "subscription_sent"] {
            let (notice, _) = timeout(WAIT, previous.recv()).await.unwrap().unwrap();
            assert_eq!(
                serde_json::from_str::<Value>(&notice).unwrap()["event"],
                event
            );
        }
        old.frames.send(fill(DOMESTIC)).unwrap();
        timeout(WAIT, async {
            while !previous.has_pending() {
                tokio::time::sleep(Duration::from_millis(2)).await;
            }
        })
        .await
        .unwrap();
        f.backend
            .account("010")
            .unwrap()
            .configure("another-key".into(), "fixture+secret/&".into(), true)
            .unwrap();
        assert_eq!(previous.recv().await.unwrap_err().code, "profile_changed");
        drop(previous);
        timeout(WAIT, async { while old.commands.recv().await.is_some() {} })
            .await
            .unwrap();
        assert!(hub.status().is_empty() && f.wires.is_empty());
        let mut current = hub.register(DOMESTIC).await.unwrap();
        let mut fresh = f.wire().await;
        fresh.expect("subscribe", DOMESTIC).await;
        let mut row = fill(DOMESTIC);
        row["data"]["event_quantity"] = "000002".into();
        fresh.frames.send(row.clone()).unwrap();
        for _ in 0..3 {
            let (_, lease) = timeout(WAIT, current.recv()).await.unwrap().unwrap();
            assert!(lease.is_none());
        }
        let (data, lease) = timeout(WAIT, current.recv()).await.unwrap().unwrap();
        assert!(lease.is_some());
        assert_eq!(serde_json::from_str::<Value>(&data).unwrap(), row);
    });
}

#[test]
fn reconnect_uses_current_receivers_without_replay_or_rest_backfill() {
    with_server(false, async |f| {
        let mut p = f.subscribe(DOMESTIC, false).await;
        let mut wire = f.wire().await;
        wire.expect("subscribe", DOMESTIC).await;
        event(&mut p, "connected").await;
        event(&mut p, "subscription_sent").await;
        wire.frames.send(fill(DOMESTIC)).unwrap();
        assert_eq!(read(&mut p).await, fill(DOMESTIC));
        wire.frames.send(Value::Null).unwrap();
        event(&mut p, "disconnected").await;
        event(&mut p, "reconnecting").await;
        wire.closed().await;
        let mut next = f.wire().await;
        next.expect("subscribe", DOMESTIC).await;
        event(&mut p, "connected").await;
        event(&mut p, "subscription_sent").await;
        let mut new = fill(DOMESTIC);
        new["data"]["event_quantity"] = "000002".into();
        next.frames.send(new.clone()).unwrap();
        assert_eq!(read(&mut p).await, new);
        drop(p);
        next.expect("unsubscribe", DOMESTIC).await;
        next.closed().await;
        assert!(f.broker.calls.lock().unwrap().is_empty());
        assert_eq!(f.broker.tokens.load(Ordering::SeqCst), 1);
    });
}

#[test]
fn missing_product_and_token_leak_are_terminal_once() {
    with_server(false, async |f| {
        let mut p = f
            .subscribe("domestic.derivatives.orders.night", false)
            .await;
        assert_eq!(read(&mut p).await["error"], "product_not_configured");
        assert!(timeout(WAIT, ipc::read_line(&mut p, 65536))
            .await
            .unwrap()
            .unwrap()
            .is_none());
        f.quiet();
        let mut p = f.subscribe(DOMESTIC, false).await;
        let mut wire = f.wire().await;
        wire.expect("subscribe", DOMESTIC).await;
        event(&mut p, "connected").await;
        event(&mut p, "subscription_sent").await;
        let mut bad = fill(DOMESTIC);
        bad["data"]["symbol_name"] = "sample-value-1".into();
        wire.frames.send(bad).unwrap();
        let reply = read(&mut p).await;
        assert_eq!(reply["error"], "sensitive_frame");
        assert!(!reply.to_string().contains("sample-value-1"));
        wire.closed().await;
        let status = call(&mut f.connect().await, json!({"op":"status"})).await;
        assert_eq!(status["subscriptions"], json!([]));
        assert!(f.wires.is_empty());
    });
}

#[test]
fn invalid_channel_ends_fill_subscription_without_reconnect() {
    with_server(false, async |f| {
        let mut p = f.subscribe(DOMESTIC, false).await;
        let mut wire = f.wire().await;
        wire.expect("subscribe", DOMESTIC).await;
        event(&mut p, "connected").await;
        event(&mut p, "subscription_sent").await;
        wire.frames
            .send(json!({"type":"error","error":{"code":"EWS10005","message":"omit-this"}}))
            .unwrap();
        let reply = read(&mut p).await;
        assert_eq!(reply["error"], "EWS10005");
        assert!(!reply.to_string().contains("omit-this"));
        wire.closed().await;
        let status = call(&mut f.connect().await, json!({"op":"status"})).await;
        assert_eq!(status["subscriptions"], json!([]));
        assert!(f.wires.is_empty());
    });
}

#[test]
fn a_receiver_leaving_during_backoff_cancels_reconnect() {
    with_server(false, async |f| {
        let mut p = f.subscribe(DOMESTIC, false).await;
        let mut wire = f.wire().await;
        wire.expect("subscribe", DOMESTIC).await;
        event(&mut p, "connected").await;
        event(&mut p, "subscription_sent").await;
        wire.frames.send(Value::Null).unwrap();
        event(&mut p, "disconnected").await;
        let delay = read(&mut p).await;
        assert_eq!(delay["event"], "reconnecting");
        assert_eq!(
            call(&mut p, json!({"op":"unsubscribe"})).await["event"],
            "unsubscribed"
        );
        let grace = Duration::from_millis(delay["wait_ms"].as_u64().unwrap() + 100);
        assert!(timeout(grace, f.wires.recv()).await.is_err());
        assert_eq!(
            call(&mut p, json!({"op":"status"})).await["subscriptions"],
            json!([])
        );
    });
}

#[test]
fn separate_products_and_live_rest_can_run_together() {
    with_server(true, async |f| {
        let b = &*f.backend;
        for product in ["210", "220"] {
            Manager::for_product(&b.profile, product, &*b.vault, &b.limits, &*b.http)
                .unwrap()
                .configure(
                    format!("fixture-{product}"),
                    "fixture+secret/&".into(),
                    false,
                )
                .unwrap();
        }
        let day = "domestic.derivatives.orders.day";
        let foreign = "overseas.derivatives.orders.fills";
        let mut p = f.subscribe(day, false).await;
        let mut domestic = f.wire().await;
        domestic.expect("subscribe", day).await;
        event(&mut p, "connected").await;
        event(&mut p, "subscription_sent").await;
        let mut other = f.subscribe(foreign, false).await;
        let mut overseas = f.wire().await;
        overseas.expect("subscribe", foreign).await;
        event(&mut other, "connected").await;
        event(&mut other, "subscription_sent").await;
        let mut control = f.connect().await;
        let reply = call(&mut control, order()).await;
        assert_eq!(reply["attempts"], 1);
        assert_eq!(reply["ok"], true);
        assert_eq!(f.broker.tokens.load(Ordering::SeqCst), 3);
        assert_eq!(f.broker.calls.lock().unwrap().len(), 1);
        assert!(f.wires.is_empty());
        domestic.frames.send(fill(foreign)).unwrap();
        domestic.frames.send(fill(day)).unwrap();
        overseas.frames.send(fill(foreign)).unwrap();
        assert_eq!(read(&mut p).await, fill(day));
        assert_eq!(read(&mut other).await, fill(foreign));
        drop(p);
        drop(other);
        domestic.expect("unsubscribe", day).await;
        overseas.expect("unsubscribe", foreign).await;
        domestic.closed().await;
        overseas.closed().await;
    });
}

#[test]
fn overload_and_disconnect_do_not_leave_orders_for_later() {
    with_server(true, async |f| {
        let b = &*f.backend;
        let manager =
            Manager::for_product(&b.profile, "010", &*b.vault, &b.limits, &*b.http).unwrap();
        let key = manager.session(false, None).unwrap().cred.key();
        // Hold every per-key slot. Requests can be accepted locally but none
        // can reach the mock broker until the slots are released.
        let slots: Vec<_> = (0..10)
            .map(|i| b.limits.lock(&format!("q-{key}-{i}")).unwrap())
            .collect();
        let mut pending = JoinSet::new();
        for _ in 0..=rest::WORKERS + rest::QUEUE_DEPTH {
            let mut pipe = f.connect().await;
            ipc::write_line(pipe.get_mut(), &order().to_string())
                .await
                .unwrap();
            pending.spawn(async move { read(&mut pipe).await });
        }
        let rejected = timeout(WAIT, pending.join_next())
            .await
            .unwrap()
            .unwrap()
            .unwrap();
        assert_eq!(rejected["error"], "engine_busy");
        let mut control = f.connect().await;
        assert_eq!(call(&mut control, json!({"op":"status"})).await["ok"], true);
        pending.shutdown().await;
        // A preview can finish only after a blocked worker has noticed EOF.
        let mut preview = order();
        preview["op"] = "preview".into();
        timeout(WAIT, async {
            loop {
                let answer = call(&mut f.connect().await, preview.clone()).await;
                if answer["dry_run"] == true {
                    break;
                }
                assert_eq!(answer["error"], "engine_busy");
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
        })
        .await
        .unwrap();
        drop(slots);
        assert_eq!(call(&mut control, order()).await["ok"], true);
        assert_eq!(f.broker.calls.lock().unwrap().len(), 1);
        assert!(f.wires.is_empty());
    });
}

#[test]
fn grants_reject_ambiguous_or_unknown_rights() {
    for bad in [
        json!([]),
        json!(["read", "read"]),
        json!(["account"]),
        json!(["all"]),
    ] {
        let manifest =
            json!({"clients":[{"name":"test","token_sha256":"a".repeat(64),"permissions":bad}]});
        assert!(access::Grants::parse(manifest.to_string().as_bytes()).is_err());
    }
    for name in ["first", "second"] {
        let manifest = json!({"clients":[
            {"name":"first","token_sha256":"a".repeat(64),"permissions":["read"]},
            {"name":name,"token_sha256":"a".repeat(64),"permissions":["stop"]}]});
        assert!(access::Grants::parse(manifest.to_string().as_bytes()).is_err());
    }
    assert!(!access::Grants::default().permits_orders());
}

#[test]
fn authorize_every_job_before_contacting_a_broker() {
    with_server(true, async |f| {
        let quote = json!({"op":"request","url":"/v1/domestic/stocks/quotes/full",
            "body":{"symbol":"005930","exchange":"KRX"}});
        let buy = order();
        let batch = json!({"op":"request", "allow_order":true,"batch":[
            {"url":quote["url"],"body":quote["body"]},
            {"url":buy["url"],"body":serde_json::from_str::<Value>(buy["input"].as_str().unwrap()).unwrap()}]});
        for cmd in [
            order(),
            quote.clone(),
            json!({"op":"fills","channel":DOMESTIC}),
            json!({"op":"stop"}),
        ] {
            let mut guest = f.anonymous().await;
            assert_eq!(
                call(&mut guest, cmd.clone()).await["error"],
                "permission_denied"
            );
            let mut wrong = f
                .authorized(if cmd["op"] == "stop" { "b" } else { "e" })
                .await;
            assert_eq!(call(&mut wrong, cmd).await["error"], "permission_denied");
        }
        let mut guest = f.anonymous().await;
        let mut reader = f.authorized("b").await;
        let mut trader = f.authorized("c").await;
        let auth = json!({"op":"auth","token":"f".repeat(64)});
        assert_eq!(call(&mut guest, auth).await["error"], "permission_denied");
        for pipe in [&mut reader, &mut trader] {
            assert_eq!(
                call(pipe, batch.clone()).await["error"],
                "permission_denied"
            );
        }
        assert_eq!(
            call(&mut reader, order()).await["error"],
            "permission_denied"
        );
        assert_eq!(
            call(&mut trader, quote.clone()).await["error"],
            "permission_denied"
        );
        f.quiet();
        assert_eq!(call(&mut reader, quote).await["ok"], true);
        assert_eq!(call(&mut trader, order()).await["ok"], true);
        assert_eq!(f.broker.calls.lock().unwrap().len(), 2);
        assert_eq!(
            call(&mut reader, json!({"op":"auth","token":"c".repeat(64)})).await["error"],
            "permission_denied"
        );
    });
}

#[test]
fn fill_account_fields_depend_on_recipient_and_idle_wait_survives() {
    let policy = ipc::Policy {
        idle: Duration::from_millis(180),
        ..Default::default()
    };
    with_policy(
        None,
        &[],
        |_| {},
        policy,
        async |f| {
            f.quiet();
            let mut full = f.subscribe(DOMESTIC, false).await;
            let mut wire = f.wire().await;
            wire.expect("subscribe", DOMESTIC).await;
            event(&mut full, "connected").await;
            event(&mut full, "subscription_sent").await;
            let mut limited = f.authorized("d").await;
            assert_eq!(
                call(&mut limited, json!({"op":"fills","channel":DOMESTIC})).await["event"],
                "registered"
            );
            tokio::time::sleep(policy.idle * 2).await;
            let mut raw = fill(DOMESTIC);
            raw["data"]["account_number"] = "demo-account".into();
            raw["data"]["account_product_code"] = "demo-code".into();
            wire.frames.send(raw.clone()).unwrap();
            assert_eq!(read(&mut limited).await, fill(DOMESTIC));
            assert_eq!(read(&mut full).await, raw);
            for pipe in [&mut full, &mut limited] {
                assert_eq!(
                    call(pipe, json!({"op":"unsubscribe"})).await["event"],
                    "unsubscribed"
                );
            }
            wire.expect("unsubscribe", DOMESTIC).await;
            wire.closed().await;
        },
    );
}

#[test]
fn idle_and_partial_command_deadlines_release_clients() {
    let policy = ipc::Policy {
        idle: Duration::from_millis(300),
        complete: Duration::from_millis(120),
        ..Default::default()
    };
    with_policy(
        None,
        &[],
        |_| {},
        policy,
        async |f| {
            use tokio::io::AsyncWriteExt;
            let mut blank = f.anonymous().await;
            let mut partial = f.anonymous().await;
            partial.get_mut().write_all(b"{").await.unwrap();
            assert_eq!(read(&mut partial).await["error"], "ipc_input_timeout");
            assert_eq!(read(&mut blank).await["error"], "ipc_idle_timeout");
            for pipe in [&mut partial, &mut blank] {
                let result = timeout(WAIT, ipc::read_line(pipe, 1024)).await.unwrap();
                assert!(matches!(result, Ok(None) | Err(_)));
            }
            assert_eq!(
                call(&mut f.anonymous().await, json!({"op":"status"})).await["ok"],
                true
            );
            f.quiet();
        },
    );
}

#[test]
fn reserved_control_accepts_status_and_authorized_stop_only() {
    let policy = ipc::Policy {
        ordinary: 0,
        ..Default::default()
    };
    with_policy(
        None,
        &[],
        |_| {},
        policy,
        async |f| {
            assert_eq!(
                call(&mut f.anonymous().await, order()).await["error"],
                "engine_busy"
            );
            assert_eq!(
                call(&mut f.anonymous().await, json!({"op":"stop"})).await["error"],
                "permission_denied"
            );
            assert_eq!(
                call(&mut f.anonymous().await, json!({"op":"status"})).await["ok"],
                true
            );
            f.quiet();
            let mut admin = f.authorized("e").await;
            assert_eq!(
                call(&mut admin, json!({"op":"stop"})).await["event"],
                "stopping"
            );
        },
    );
}
