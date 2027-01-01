//! A subscription registry, scoped to one profile. No order identifiers,
//! event history or accumulated quantities are kept here.
use super::Backend;
use crate::{
    auth::{Identity, Session},
    protocol::PRODUCTS,
    stream::{select_fields, FillSink, Worker},
    Result,
};
use serde_json::{json, Value};
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::{atomic::Ordering, Arc, Mutex},
};
use tokio::sync::mpsc;

pub(super) const CHANNELS: [(&str, &str); 5] = [
    ("domestic.stocks.orders", "010"),
    ("overseas.stocks.orders", "010"),
    ("domestic.derivatives.orders.day", "210"),
    ("domestic.derivatives.orders.night", "210"),
    ("overseas.derivatives.orders.fills", "220"),
];
pub(super) fn channel(name: &str) -> Result<(&'static str, &'static str)> {
    CHANNELS
        .into_iter()
        .find(|(key, _)| name == *key)
        .ok_or("channel_not_allowed".into())
}

// The broker sends padded numeric strings. Preserve them and forward only
// documented fill data, never request headers or unrecognized private fields.
const FIELDS: &[&str] = &[
    "account_number",
    "account_product_code",
    "order_id",
    "original_order_id",
    "order_action",
    "order_status",
    "symbol",
    "symbol_name",
    "side",
    "order_type",
    "time_in_force",
    "quantity",
    "price",
    "stop_price",
    "is_stop_triggered",
    "exchange",
    "trade_exchange",
    "market",
    "currency",
    "event_quantity",
    "event_price",
    "event_amount",
    "filled_quantity",
    "average_filled_price",
    "remaining_quantity",
    "krx_quantity",
    "krx_filled_quantity",
    "krx_remaining_quantity",
    "nxt_quantity",
    "nxt_filled_quantity",
    "nxt_remaining_quantity",
    "reject_reason_code",
    "reject_reason",
    "fill_id",
    "close_method",
    "position_id",
    "event_time",
    "order_date",
    "order_time",
    "local_order_time",
    "filled_date",
    "filled_time",
    "local_filled_time",
];
const BUFFER: usize = 64;
#[derive(Clone)]
enum Message {
    Notice(Arc<str>),
    Fill(Arc<str>),
}
type Clients = BTreeMap<u64, mpsc::Sender<Result<Message>>>;
#[derive(Default)]
struct Registry {
    next: u64,
    running: bool,
    identity: Option<Identity>,
    closing: Option<&'static str>,
    sent: BTreeSet<String>,
    listeners: BTreeMap<&'static str, Clients>,
}
impl Registry {
    fn publish(&mut self, only: Option<&str>, row: Value) {
        let line: Arc<str> = row.to_string().into();
        let message = if row.get("event_type").and_then(Value::as_str) == Some("ORDER_FILLED") {
            Message::Fill(line)
        } else {
            Message::Notice(line)
        };
        self.listeners.retain(|name, clients| {
            if only.is_none_or(|target| target == *name) {
                // Disconnect lagging peers rather than blocking the WS reader.
                clients.retain(|_, tx| tx.try_send(Ok(message.clone())).is_ok());
            }
            !clients.is_empty()
        });
    }

    fn terminate(&mut self, code: &'static str) {
        self.sent.clear();
        self.closing = Some(code);
        for clients in std::mem::take(&mut self.listeners).into_values() {
            for tx in clients.into_values() {
                let _ = tx.try_send(Err(code.into()));
            }
        }
    }
}

fn public_code(code: &'static str) -> &'static str {
    if code == "not_configured" {
        "product_not_configured"
    } else {
        code
    }
}

struct Product {
    backend: Arc<Backend>,
    code: &'static str,
    state: Mutex<Registry>,
}

impl FillSink for Product {
    fn wanted(&self) -> Vec<&'static str> {
        if self.backend.stopping.load(Ordering::Acquire) {
            return vec![];
        }
        self.state
            .lock()
            .unwrap()
            .listeners
            .keys()
            .copied()
            .collect()
    }
    fn notice(&self, event: &str, mut info: Value) {
        let mut state = self.state.lock().unwrap();
        let name = info["channel"].as_str().map(str::to_owned);
        match (event, name.as_deref()) {
            ("subscription_sent", Some(n)) => {
                state.sent.insert(n.into());
            }
            ("unsubscribe_sent", Some(n)) => {
                state.sent.remove(n);
            }
            ("connected" | "disconnected", _) => state.sent.clear(),
            _ => {}
        }
        info["event"] = event.into();
        state.publish(name.as_deref(), info);
    }
    fn deliver(&self, name: &str, msg: &Value, session: &Session) -> Result<()> {
        if msg["event_type"] != "ORDER_FILLED" {
            return Ok(());
        }
        let data = select_fields(msg, session, FIELDS.iter().copied())?;
        let row = json!({"type":"message","channel":name,"event_type":"ORDER_FILLED","data":data});
        let mut state = self.state.lock().unwrap();
        if state.identity.as_ref() != Some(&session.identity) {
            return Err("profile_changed".into());
        }
        state.publish(Some(name), row);
        Ok(())
    }
}

impl Product {
    fn receive(&self) -> Result<()> {
        let b = &*self.backend;
        let manager = b.account(self.code)?;
        let key = manager.stream_key()?;
        if self.state.lock().unwrap().identity.as_ref() != Some(&manager.bound_identity()?) {
            return Err("profile_changed".into());
        }
        let _slot = b.limits.streams(&key, 1)?;
        Worker::fills(self, &manager).work(&*b.dial)
    }

    fn drive(self: Arc<Self>) {
        loop {
            let result = if self.wanted().is_empty() {
                Ok(())
            } else {
                self.receive()
            };
            let mut state = self.state.lock().unwrap();
            state.sent.clear();
            if let Err(e) = result {
                state.terminate(public_code(e.code));
            }
            // A new receiver may arrive while the previous socket is closing.
            // Make the restart / idle decision under the registration lock.
            if state.listeners.is_empty() || self.backend.stopping.load(Ordering::Acquire) {
                state.running = false;
                state.identity = None;
                state.closing = None;
                return;
            }
        }
    }
}

pub(super) struct Subscription {
    product: Arc<Product>,
    channel: &'static str,
    id: u64,
    identity: Option<Identity>,
    rx: mpsc::Receiver<Result<Message>>,
}
impl Subscription {
    #[cfg(test)]
    pub(super) fn has_pending(&self) -> bool {
        !self.rx.is_empty()
    }

    pub async fn recv(&mut self) -> Result<(Arc<str>, Option<std::fs::File>)> {
        // The producer sends a terminal error unless the queue is already full.
        match self
            .rx
            .recv()
            .await
            .unwrap_or_else(|| Err("slow_consumer".into()))?
        {
            Message::Notice(line) => Ok((line, None)),
            Message::Fill(line) => {
                // A key can change after enqueueing. Keep the registration
                // stable through the IPC write, outside the registry mutex.
                let expected = self.identity.clone().ok_or("profile_changed")?;
                let product = self.product.clone();
                let lease = tokio::task::spawn_blocking(move || {
                    let manager = product.backend.account(product.code)?;
                    manager
                        .verify(&expected)
                        .map_err(|e| crate::ErrCode::from(public_code(e.code)))
                })
                .await
                .map_err(|_| "local_error")??;
                Ok((line, Some(lease)))
            }
        }
    }
}
impl Drop for Subscription {
    fn drop(&mut self) {
        let mut state = self.product.state.lock().unwrap();
        if let Some(clients) = state.listeners.get_mut(self.channel) {
            clients.remove(&self.id);
            if clients.is_empty() {
                state.listeners.remove(self.channel);
            }
        }
    }
}

pub(super) struct Hub(BTreeMap<&'static str, Arc<Product>>);
impl Hub {
    pub fn new(backend: Arc<Backend>) -> Self {
        Self(
            PRODUCTS
                .into_iter()
                .map(|code| {
                    (
                        code,
                        Arc::new(Product {
                            backend: backend.clone(),
                            code,
                            state: Mutex::default(),
                        }),
                    )
                })
                .collect(),
        )
    }
    pub async fn register(&self, name: &str) -> Result<Subscription> {
        let (channel, code) = channel(name)?;
        let product = self.0[code].clone();
        let backend = product.backend.clone();
        let current = tokio::task::spawn_blocking(move || backend.account(code)?.current())
            .await
            .map_err(|_| "local_error")?;
        let (tx, rx) = mpsc::channel(BUFFER);
        let mut state = product.state.lock().unwrap();
        if let Some(code) = state.closing {
            return Err(code.into());
        }
        if state.running {
            let mismatch = match &current {
                Err(e) => Some(public_code(e.code)),
                Ok((_, id)) if state.identity.as_ref() != Some(id) => Some("profile_changed"),
                _ => None,
            };
            if let Some(reason) = mismatch {
                state.terminate(reason);
                return Err(reason.into());
            }
        }
        state.next += 1;
        let id = state.next;
        let registered = json!({"event":"registered","channel":channel,"product":code,
            "subscription_sent":state.sent.contains(channel)});
        tx.try_send(Ok(Message::Notice(registered.to_string().into())))
            .map_err(|_| "peer_left")?;
        let identity = match &current {
            Ok((_, identity)) => identity.clone(),
            Err(e) => {
                // Preserve the registration notice followed by a terminal
                // error for an initial request with no configured product.
                let _ = tx.try_send(Err(public_code(e.code).into()));
                drop(state);
                return Ok(Subscription {
                    product,
                    channel,
                    id,
                    identity: None,
                    rx,
                });
            }
        };
        state.listeners.entry(channel).or_default().insert(id, tx);
        if !state.running {
            state.identity = Some(identity.clone());
            state.running = true;
            let worker = product.clone();
            tokio::task::spawn_blocking(move || worker.drive());
        }
        drop(state);
        Ok(Subscription {
            product,
            channel,
            id,
            identity: Some(identity),
            rx,
        })
    }
    pub fn status(&self) -> Vec<Value> {
        let mut rows = vec![];
        for product in self.0.values() {
            let state = product.state.lock().unwrap();
            for (name, clients) in &state.listeners {
                rows.push(
                    json!({"product":product.code,"channel":name,"receivers":clients.len(),
                    "subscription_sent":state.sent.contains(*name)}),
                );
            }
        }
        rows
    }
}

#[test]
fn slow_receiver_is_removed_without_blocking_others() {
    let mut registry = Registry::default();
    let (slow, mut backlog) = mpsc::channel(BUFFER);
    let (fast, mut reader) = mpsc::channel(BUFFER);
    let channel = CHANNELS[0].0;
    let clients = registry.listeners.entry(channel).or_default();
    clients.insert(1, slow);
    clients.insert(2, fast);
    for i in 0..=BUFFER {
        registry.publish(Some(channel), json!(i));
        let Message::Notice(line) = reader.try_recv().unwrap().unwrap() else {
            panic!()
        };
        assert_eq!(&*line, i.to_string());
    }
    assert!(backlog.is_closed());
    assert_eq!(backlog.len(), BUFFER);
    assert!(backlog.try_recv().unwrap().is_ok());
    assert_eq!(registry.listeners[channel].len(), 1);
    assert!(registry.listeners[channel].contains_key(&2));
}
