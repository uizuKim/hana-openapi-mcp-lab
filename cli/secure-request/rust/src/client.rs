use crate::{
    auth::{Manager, Session},
    protocol::{decode, headers, Headers, Job, MAX_RESPONSE, ORIGIN},
    Result,
};
use reqwest::blocking::Client;
use serde_json::{json, Value};
use std::{
    collections::{BTreeMap, VecDeque},
    io::Read,
    sync::{mpsc, Mutex},
    thread,
    time::{Duration, Instant},
};

pub trait Post: Sync {
    fn post(&self, path: &str, values: &Headers, payload: &[u8]) -> Result<(u16, Value)>;
}

pub struct Https(Client);
impl Https {
    pub fn new() -> Result<Self> {
        // @rule 공식 HTTPS 목적지만 사용한다. HTTP 재시도와 3xx 이동은 허용하지 않는다.
        let client = Client::builder()
            .https_only(true)
            .no_proxy()
            .min_tls_version(reqwest::tls::Version::TLS_1_2)
            .redirect(reqwest::redirect::Policy::none())
            .retry(reqwest::retry::never())
            .connect_timeout(Duration::from_secs(10))
            .timeout(Duration::from_secs(15))
            .build()
            .map_err(|_| "network_unavailable")?;
        Ok(Self(client))
    }
}
impl Post for Https {
    fn post(&self, path: &str, values: &Headers, payload: &[u8]) -> Result<(u16, Value)> {
        let mut request = self.0.post(format!("{ORIGIN}{path}"));
        for (key, val) in values {
            request = request.header(key, val);
        }
        let response = request
            .body(payload.to_vec())
            .send()
            .map_err(|_| "network_error")?;
        let status = response.status().as_u16();
        let mut body = Vec::new();
        response
            .take(MAX_RESPONSE as u64 + 1)
            .read_to_end(&mut body)
            .map_err(|_| "network_error")?;
        if body.len() > MAX_RESPONSE {
            return Err("response_too_large".into());
        }
        Ok((status, decode(&body).unwrap_or(Value::Null)))
    }
}

fn redact(value: &mut Value, secrets: &[&str], depth: usize) -> Result<()> {
    if depth > 64 {
        return Err("invalid_response".into());
    }
    match value {
        Value::Object(obj) => {
            obj.retain(|k, _| {
                let label: String = k
                    .chars()
                    .filter(char::is_ascii_alphanumeric)
                    .map(|c| c.to_ascii_lowercase())
                    .collect();
                ![
                    "token",
                    "password",
                    "authorization",
                    "signature",
                    "secret",
                    "appkey",
                    "clientid",
                ]
                .iter()
                .any(|s| label.contains(s))
                    && !secrets.iter().any(|s| k.contains(s))
            });
            for v in obj.values_mut() {
                redact(v, secrets, depth + 1)?;
            }
        }
        Value::Array(rows) => {
            for item in rows {
                redact(item, secrets, depth + 1)?;
            }
        }
        Value::String(s) => {
            for secret in secrets {
                if s.contains(secret) {
                    *s = s.replace(secret, "[redacted]");
                }
            }
        }
        _ => {}
    }
    Ok(())
}

fn sanitize(reply: &mut Value, session: &Session, values: &Headers, job: &Job) -> Result<()> {
    let mut secrets = vec![
        session.cred.client_id.as_str(),
        session.cred.client_secret.as_str(),
        session.token.access_token.as_str(),
    ];
    if let Some(s) = values.get("x-signature") {
        secrets.push(s);
    }
    if let Some(p) = job.body["account_password"]
        .as_str()
        .filter(|s| !s.is_empty())
    {
        secrets.push(p);
    }
    redact(reply, &secrets, 0)
}

fn field(data: &Value, key: &str, max: usize, dot: bool) -> Value {
    data[key]
        .as_str()
        .filter(|s| {
            (1..=max).contains(&s.len())
                && s.bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"_-".contains(&b) || (dot && b == b'.'))
        })
        .map_or(Value::Null, Value::from)
}

/// @source https://developers.hanaw.com/apis/rest-api-guide#공통-응답-필드
/// @field code (string)
/// @official 처리 결과 코드.
/// @field request_id (string)
/// @official 요청 추적 식별자.
/// @rule HTTP 수신 결과와 API별 업무 코드를 분리한다.
/// @edge 주문 접수와 체결을 구분한다. HTTP 200만으로 체결을 판정하지 않는다.
#[cfg(test)]
pub fn request(manager: &Manager, job: &Job, all: bool) -> Value {
    request_if(manager, job, all, || true)
}

pub(crate) fn request_if(
    manager: &Manager,
    job: &Job,
    all: bool,
    active: impl Fn() -> bool,
) -> Value {
    let start = Instant::now();
    let mut result = json!({"id":job.id,"index":job.index,"product":job.product,"ok":false,"http_status":null,
        "code":null,"request_id":null,"attempts":0,"data":null,"error":null});
    let outcome = (|| -> Result<()> {
        if job.product != manager.product {
            return Err("product_mismatch".into());
        }
        let mut rejected = None;
        let mut attempts = 0;
        loop {
            if !active() {
                return Err("cancelled".into());
            }
            let session = manager.session(false, rejected.as_deref())?;
            let (status, mut reply, values) =
                manager.limits.send_if(&session.cred.key(), &active, || {
                    // A local peer can leave while the shared per-key limiter waits.
                    if !active() {
                        return Err("cancelled".into());
                    }
                    let _lease = job
                        .order
                        .then(|| manager.verify(&session.identity))
                        .transpose()?;
                    if !active() {
                        return Err("cancelled".into());
                    }
                    // @edge 한도 대기가 끝난 시점에 새 타임스탬프와 nonce를 만든다.
                    let values = headers(
                        &session.cred.client_secret,
                        &session.token.access_token,
                        job,
                        all,
                    )?;
                    attempts += 1;
                    result["attempts"] = attempts.into();
                    result["http_status"] = Value::Null;
                    result["code"] = Value::Null;
                    result["request_id"] = Value::Null;
                    let (status, reply) = manager.post.post(&job.path, &values, &job.payload)?;
                    Ok((status, reply, values))
                })?;
            result["http_status"] = status.into();
            sanitize(&mut reply, &session, &values, job)?;
            result["code"] = field(&reply, "code", 32, false);
            result["request_id"] = field(&reply, "request_id", 128, true);
            // @source https://developers.hanaw.com/apis/error-handling
            // @rule 토큰 거절이 명시된 조회는 한 번만 재전송한다. 주문은 자동 재전송하지 않는다.
            if status == 401 && result["code"] == "EGW00121" {
                if job.order || attempts >= 2 {
                    manager.invalidate(&session.token.access_token, !job.order)?;
                    return Err("token_rejected".into());
                }
                rejected = Some(session.token.access_token.clone());
                continue;
            }
            if status == 429 {
                return Err("rate_limited".into());
            }
            if !matches!(status, 200 | 201) {
                return Err("http_error".into());
            }
            if result["code"].is_null() {
                return Err("invalid_response".into());
            }
            result["ok"] = true.into();
            result["data"] = reply;
            return Ok(());
        }
    })();
    if let Err(error) = outcome {
        result["error"] = if error.code == "not_configured" {
            "product_not_configured"
        } else {
            error.code
        }
        .into();
    }
    result["elapsed_ms"] = (start.elapsed().as_millis() as u64).into();
    result
}

pub fn missing(job: &Job) -> Value {
    json!({"id":job.id,"index":job.index,"product":job.product,"ok":false,"http_status":null,
        "code":null,"request_id":null,"attempts":0,"data":null,"error":"product_not_configured",
        "elapsed_ms":0})
}

fn schedule(jobs: &[Job], workers: usize, ordered: bool) -> Vec<usize> {
    // @rule 한 상품이 작업 스레드를 독점하지 않도록 현재 대기 구간의 상품을 번갈아 배정한다.
    let window = if ordered {
        workers * 2
    } else {
        jobs.len().max(1)
    };
    let mut indices = Vec::with_capacity(jobs.len());
    for (chunk, items) in jobs.chunks(window).enumerate() {
        let mut products = Vec::new();
        let mut queues: BTreeMap<&str, VecDeque<usize>> = BTreeMap::new();
        for (i, job) in items.iter().enumerate() {
            if !queues.contains_key(job.product) {
                products.push(job.product);
            }
            queues
                .entry(job.product)
                .or_default()
                .push_back(chunk * window + i);
        }
        while indices.len() < chunk * window + items.len() {
            for product in &products {
                if let Some(i) = queues.get_mut(product).and_then(VecDeque::pop_front) {
                    indices.push(i);
                }
            }
        }
    }
    indices
}

/// Keep a bounded result window. JSON is ordered, JSONL follows worker completion.
pub fn execute(
    jobs: &[Job],
    workers: usize,
    ordered: bool,
    run: impl Fn(&Job) -> Value + Sync,
    mut emit: impl FnMut(Value) -> Result<()>,
) -> Result<()> {
    if workers == 1 {
        for j in jobs {
            emit(run(j))?;
        }
        return Ok(());
    }
    let indices = schedule(jobs, workers, ordered);
    thread::scope(|scope| {
        let (tx, rx) = mpsc::channel::<usize>();
        let queue = std::sync::Arc::new(Mutex::new(rx));
        let (done, results) = mpsc::channel();
        for _ in 0..workers.min(jobs.len()) {
            let (q, out, f) = (queue.clone(), done.clone(), &run);
            scope.spawn(move || loop {
                let next = { q.lock().unwrap().recv() };
                let Ok(i) = next else {
                    break;
                };
                if out.send((i, f(&jobs[i]))).is_err() {
                    break;
                }
            });
        }
        drop(done);
        drop(queue);
        let (mut pos, mut written, mut active) = (0, 0, 0);
        let mut ready = BTreeMap::new();
        while written < jobs.len() {
            while pos < jobs.len() && active < workers && (!ordered || pos - written < workers * 2)
            {
                tx.send(indices[pos]).map_err(|_| "worker_failed")?;
                active += 1;
                pos += 1;
            }
            let (index, row) = results.recv().map_err(|_| "worker_failed")?;
            active -= 1;
            if ordered {
                ready.insert(index, row);
                while let Some(v) = ready.remove(&written) {
                    emit(v)?;
                    written += 1;
                }
            } else {
                emit(row)?;
                written += 1;
            }
        }
        Ok(())
    })
}
