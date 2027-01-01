use super::{failure, Backend};
use crate::{execute, parse_jobs_for, preflight, run_job, Accounts, Result};
use serde::Deserialize;
use serde_json::value::RawValue;
use std::sync::{atomic::Ordering, Arc, Mutex};
use tokio::sync::mpsc;

pub(super) const WORKERS: usize = 4;
pub(super) const QUEUE_DEPTH: usize = 16;

#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
enum Action {
    Preview,
    Request,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Command<'a> {
    op: Action,
    url: Option<String>,
    product: Option<String>,
    // Native IPC clients can pass JSON directly. CLI input is escaped so
    // multiline bodies and their original decimal spelling survive JSONL.
    #[serde(borrow)]
    body: Option<&'a RawValue>,
    #[serde(borrow)]
    batch: Option<&'a RawValue>,
    input: Option<String>,
    #[serde(default)]
    allow_order: bool,
    sign: Option<String>,
    jobs: Option<usize>,
    ordered: Option<bool>,
}

struct Work {
    rights: super::access::Rights,
    line: Vec<u8>,
    sender: mpsc::Sender<String>,
}

impl Work {
    fn run(&self, backend: &Backend) -> Result<()> {
        let active = || !self.sender.is_closed() && !backend.stopping.load(Ordering::Acquire);
        if !active() {
            return Ok(());
        }
        let cmd: Command = serde_json::from_slice(&self.line).map_err(|_| "invalid_command")?;
        let dry = matches!(cmd.op, Action::Preview);
        let all = match cmd.sign.as_deref() {
            Some("required") => false,
            Some("all") | None => true,
            _ => return Err("invalid_command".into()),
        };
        let workers = cmd.jobs.unwrap_or(1);
        if !(1..=10).contains(&workers) {
            return Err("invalid_command".into());
        }
        let raw = match (cmd.url.is_some(), cmd.body, cmd.batch, cmd.input.as_deref()) {
            (true, Some(v), None, None) | (false, None, Some(v), None) => v.get(),
            (_, None, None, Some(v)) => v,
            _ => return Err("invalid_command".into()),
        };
        let jobs = parse_jobs_for(raw.as_bytes(), cmd.url.as_deref(), cmd.product.as_deref())?;
        let orders = !dry && jobs.iter().any(|j| j.order);
        if orders && (backend.approvals.is_none() || !cmd.allow_order) {
            return Err("order_blocked".into());
        }
        // Authorize the entire batch before opening any account or sending a job.
        if !dry
            && jobs.iter().any(|job| {
                if job.order {
                    !self.rights.order
                } else {
                    !self.rights.read
                }
            })
        {
            return Err("permission_denied".into());
        }
        let accounts = if dry {
            Accounts::new()
        } else {
            preflight(
                &jobs,
                &backend.profile,
                &*backend.vault,
                &backend.limits,
                &*backend.http,
            )?
        };
        if orders {
            // Preflight bound these managers to the credentials that will be
            // used by the workers. Reject the whole batch before any dispatch.
            for job in jobs.iter().filter(|j| j.order) {
                let account = accounts[job.product]
                    .as_ref()
                    .ok_or("product_not_configured")?;
                backend.require_approval(account)?;
            }
        }
        execute(
            &jobs,
            workers,
            cmd.ordered.unwrap_or(true),
            |job| run_job(job, &accounts, dry, all, active),
            |row| {
                self.sender
                    .blocking_send(row.to_string())
                    .map_err(|_| "peer_left".into())
            },
        )
    }
}

pub(super) struct Pool(mpsc::Sender<Work>);
impl Pool {
    pub fn new(backend: Arc<Backend>) -> Self {
        let (tx, rx) = mpsc::channel::<Work>(QUEUE_DEPTH);
        let rx = Arc::new(Mutex::new(rx));
        for _ in 0..WORKERS {
            let (rx, backend) = (rx.clone(), backend.clone());
            tokio::task::spawn_blocking(move || loop {
                let task = rx.lock().unwrap().blocking_recv();
                let Some(task) = task else { break };
                if let Err(e) = task.run(&backend) {
                    let _ = task.sender.blocking_send(failure(e).to_string());
                }
            });
        }
        Self(tx)
    }

    pub fn submit(
        &self,
        line: Vec<u8>,
        rights: super::access::Rights,
    ) -> Result<mpsc::Receiver<String>> {
        let (sender, rx) = mpsc::channel(1);
        self.0
            .try_send(Work {
                line,
                sender,
                rights,
            })
            .map_err(|_| "engine_busy")?;
        Ok(rx)
    }
}
