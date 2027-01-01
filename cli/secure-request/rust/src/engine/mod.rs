//! One process per profile. REST work and live fill forwarding are independent.
mod access;
mod cli;
mod fills;
mod ipc;
mod rest;
#[cfg(test)]
mod tests;

use crate::{
    auth::{Identity, Manager},
    client::{Https, Post},
    limits::Limits,
    protocol::PRODUCTS,
    socket::{self, Socket},
    vault::{Native, Vault},
    ErrCode, Result,
};
pub(crate) use access::read_token;
pub(crate) use cli::{command, fills_cli, request_cli};
use serde::Deserialize;
use serde_json::{json, Value};
use std::{
    collections::BTreeMap,
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc, Mutex,
    },
    time::Duration,
};
use tokio::{
    io::{AsyncBufReadExt, BufReader, ReadHalf, WriteHalf},
    runtime::{Builder, Runtime},
    sync::Notify,
    task::JoinSet,
};

type Dial = dyn Fn(Duration) -> Result<Box<dyn Socket>> + Send + Sync;
struct Backend {
    profile: String,
    grants: access::Grants,
    approvals: Option<Mutex<BTreeMap<&'static str, Identity>>>,
    limits: Limits,
    http: Box<dyn Post + Send>,
    vault: Box<dyn Vault + Send>,
    dial: Box<Dial>,
    stopping: AtomicBool,
}
impl Backend {
    fn live(profile: &str, allow_order: bool, grants: access::Grants) -> Result<Arc<Self>> {
        // Build and drop reqwest::blocking outside the async IPC runtime.
        let mut backend = Self {
            profile: profile.into(),
            grants,
            approvals: None,
            limits: Limits::new()?,
            http: Box::new(Https::new()?),
            vault: Box::new(Native),
            dial: Box::new(|d| Ok(Box::new(socket::open(d)?))),
            stopping: AtomicBool::new(false),
        };
        if allow_order {
            backend.prepare_orders()?;
        }
        Ok(Arc::new(backend))
    }

    fn account(&self, product: &str) -> Result<Manager<'_>> {
        Manager::for_product(
            &self.profile,
            product,
            &*self.vault,
            &self.limits,
            &*self.http,
        )
    }

    // Only available before the engine starts. No request can extend the
    // original grant, including one for a product configured after startup.
    fn prepare_orders(&mut self) -> Result<()> {
        let mut approvals = BTreeMap::new();
        for product in PRODUCTS {
            match self.account(product)?.current() {
                Ok((_, identity)) => {
                    approvals.insert(product, identity);
                }
                Err(e) if e.code == "not_configured" => {}
                Err(e) => return Err(e),
            }
        }
        if approvals.is_empty() {
            return Err("product_not_configured".into());
        }
        self.approvals = Some(Mutex::new(approvals));
        Ok(())
    }

    fn approved_products(&self) -> Result<Vec<&'static str>> {
        let Some(grants) = &self.approvals else {
            return Ok(vec![]);
        };
        let snapshot = grants.lock().map_err(|_| "lock_failed")?.clone();
        for (product, identity) in snapshot {
            if self.account(product)?.verify(&identity).is_err() {
                grants.lock().map_err(|_| "lock_failed")?.remove(product);
            }
        }
        Ok(grants
            .lock()
            .map_err(|_| "lock_failed")?
            .keys()
            .copied()
            .collect())
    }

    fn require_approval(&self, manager: &Manager<'_>) -> Result<()> {
        let identity = manager.bound_identity()?;
        let mut grants = self
            .approvals
            .as_ref()
            .ok_or("order_blocked")?
            .lock()
            .map_err(|_| "lock_failed")?;
        if grants.get(manager.product) != Some(&identity) {
            grants.remove(manager.product);
            return Err("order_blocked".into());
        }
        Ok(())
    }
}

fn runtime() -> Result<Runtime> {
    Builder::new_current_thread()
        .enable_all()
        .build()
        .map_err(|_| "runtime_unavailable".into())
}

fn failure(error: ErrCode) -> Value {
    json!({"ok":false,"error":error.code,"index":error.index})
}

#[derive(Deserialize)]
struct Operation {
    op: String,
}

#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case", deny_unknown_fields)]
enum Control<'a> {
    Auth { token: &'a str },
    Status {},
    Stop {},
    Fills { channel: String },
    Unsubscribe {},
}

#[derive(Default)]
struct Session {
    control_only: bool,
    rights: Option<access::Rights>,
}

struct Server {
    policy: ipc::Policy,
    backend: Arc<Backend>,
    pool: rest::Pool,
    hub: fills::Hub,
    halt: Arc<Notify>,
}
type Reader = BufReader<ReadHalf<ipc::Peer>>;
type Writer = WriteHalf<ipc::Peer>;

impl Server {
    async fn serve(
        backend: Arc<Backend>,
        halt: Arc<Notify>,
        mut listener: ipc::Listener,
        policy: ipc::Policy,
    ) -> Result<()> {
        let server = Arc::new(Self {
            policy,
            pool: rest::Pool::new(backend.clone()),
            hub: fills::Hub::new(backend.clone()),
            backend,
            halt,
        });
        let mut clients = JoinSet::new();
        let result = loop {
            tokio::select! {
                biased;
                _ = server.halt.notified() => break Ok(()),
                _ = clients.join_next(), if !clients.is_empty() => {},
                incoming = listener.accept() => match incoming {
                    Ok(peer) if clients.len() < policy.ordinary + 4 => {
                        let control_only = clients.len() >= policy.ordinary;
                        clients.spawn(server.clone().client(peer, control_only));
                    }
                    Ok(_) => {} // No task or queue allocation beyond the local peer cap.
                    Err(e) if matches!(e.kind(), std::io::ErrorKind::ConnectionReset | std::io::ErrorKind::ConnectionAborted | std::io::ErrorKind::Interrupted) => {}
                    Err(_) => break Err("ipc_accept_failed".into()),
                }
            }
        };
        server.backend.stopping.store(true, Ordering::Release);
        clients.shutdown().await;
        result
    }

    async fn client(self: Arc<Self>, peer: ipc::Peer, control_only: bool) {
        let mut session = Session {
            control_only,
            rights: None,
        };
        let (limit, idle) = if control_only {
            (1024, Duration::from_secs(2))
        } else {
            (ipc::COMMAND_LIMIT, self.policy.idle)
        };
        let (read, mut out) = tokio::io::split(peer);
        let mut input = BufReader::new(read);
        while !self.backend.stopping.load(Ordering::Acquire) {
            let line = match ipc::command(
                &mut input,
                limit,
                Some(idle),
                self.policy.complete.min(idle),
            )
            .await
            {
                Ok(None) => break,
                Ok(Some(row)) => row,
                Err(e) => {
                    let _ = ipc::write_line(&mut out, &failure(e).to_string()).await;
                    break;
                }
            };
            let authenticated = session.rights.is_some();
            if let Err(e) = self
                .dispatch(line, &mut input, &mut out, &mut session)
                .await
            {
                let _ = ipc::write_line(&mut out, &failure(e).to_string()).await;
                break;
            }
            // Reserved clients may authenticate and issue one status/stop command.
            if control_only && (authenticated || session.rights.is_none()) {
                break;
            }
        }
    }

    async fn dispatch(
        &self,
        mut line: Vec<u8>,
        input: &mut Reader,
        out: &mut Writer,
        session: &mut Session,
    ) -> Result<()> {
        let op: Operation = serde_json::from_slice(&line).map_err(|_| "invalid_command")?;
        if session.control_only && !matches!(op.op.as_str(), "auth" | "status" | "stop") {
            return Err("engine_busy".into());
        }
        let rights = session.rights.unwrap_or_default();
        if matches!(op.op.as_str(), "request" | "preview") {
            let mut rows = self.pool.submit(line, rights)?;
            let mut buffered = false;
            loop {
                tokio::select! {
                    biased;
                    next = input.fill_buf(), if !buffered => {
                        if next.map_err(|_| "peer_left")?.is_empty() {
                            return Err("peer_left".into());
                        }
                        buffered = true;
                    }
                    row = rows.recv() => match row {
                        Some(s) => ipc::write_line(out, &s).await?,
                        None => return Ok(()),
                    }
                }
            }
        }
        let cmd: Control = serde_json::from_slice(&line).map_err(|_| "invalid_command")?;
        match cmd {
            Control::Auth { token } => {
                use zeroize::Zeroize;
                let grant = self.backend.grants.authenticate(token);
                line.zeroize();
                if session.rights.is_some() {
                    return Err("permission_denied".into());
                }
                session.rights = Some(grant?);
                ipc::write_line(out, r#"{"ok":true,"event":"authorized"}"#).await
            }
            Control::Status {} => {
                let products = if self.backend.approvals.is_some() {
                    let backend = self.backend.clone();
                    tokio::task::spawn_blocking(move || backend.approved_products())
                        .await
                        .map_err(|_| "local_error")??
                } else {
                    vec![]
                };
                let mut info = json!({"ok":true,"profile":self.backend.profile,
                    "orders_enabled":!products.is_empty(),"subscriptions":self.hub.status()});
                if !products.is_empty() {
                    info["order_products"] = json!(products);
                }
                ipc::write_line(out, &info.to_string()).await
            }
            Control::Stop {} => {
                if !rights.stop {
                    return Err("permission_denied".into());
                }
                self.backend.stopping.store(true, Ordering::Release);
                let result = ipc::write_line(out, r#"{"ok":true,"event":"stopping"}"#).await;
                self.halt.notify_one();
                result
            }
            Control::Fills { channel } => {
                if !rights.fills {
                    return Err("permission_denied".into());
                }
                self.watch(&channel, input, out, rights.account).await
            }
            Control::Unsubscribe {} => Err("not_subscribed".into()),
        }
    }

    async fn watch(
        &self,
        channel: &str,
        input: &mut Reader,
        out: &mut Writer,
        account: bool,
    ) -> Result<()> {
        let mut listener = self.hub.register(channel).await?;
        let leave = ipc::command(input, 1024, None, self.policy.complete);
        tokio::pin!(leave);
        loop {
            tokio::select! {
                biased;
                row = &mut leave => {
                    drop(listener);
                    let Some(row) = row? else { return Ok(()) };
                    if !matches!(serde_json::from_slice::<Control>(&row), Ok(Control::Unsubscribe {})) {
                        return Err("expected_unsubscribe".into());
                    }
                    return ipc::write_line(out, r#"{"ok":true,"event":"unsubscribed"}"#).await;
                }
                msg = listener.recv() => {
                    let (line, lease) = msg?;
                    if !account && lease.is_some() {
                        let mut row: Value = serde_json::from_str(&line).map_err(|_| "invalid_fill")?;
                        let data = row["data"].as_object_mut().ok_or("invalid_fill")?;
                        data.remove("account_number");
                        data.remove("account_product_code");
                        ipc::write_line(out, &row.to_string()).await?;
                    } else {
                        ipc::write_line(out, &line).await?;
                    }
                }
            }
        }
    }
}
