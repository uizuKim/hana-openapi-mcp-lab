"""One HTTP attempt per slot. Callers supply validated jobs, never raw HTTP headers."""

import http.client
import re
import ssl
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from queue import Queue

from protocol import MAX_RESPONSE, Failure, decode, headers


class Https:
    def __init__(self):
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.context.load_default_certs()
        self.context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.context.set_alpn_protocols(["http/1.1"])

    def __call__(self, path, values, payload):
        # @rule 목적지와 TLS 검증을 고정한다. 리디렉션, 재전송은 하지 않는다.
        conn = http.client.HTTPSConnection(
            "openapi.hanaw.com", 18443, timeout=15, context=self.context
        )
        try:
            conn.request("POST", path, body=payload, headers=values)
            response = conn.getresponse()
            data = response.read(MAX_RESPONSE + 1)
            if len(data) > MAX_RESPONSE:
                raise Failure("response_too_large")
            try:
                reply = decode(data)
            except Failure:
                reply = None
            return response.status, reply
        except (OSError, http.client.HTTPException):
            raise Failure("network_error") from None
        finally:
            conn.close()


def _redact(value, secrets, depth=0):
    if depth > 64:
        raise Failure("invalid_response")
    if isinstance(value, dict):
        clean = {}
        for key, item in value.items():
            label = re.sub("[^a-z0-9]", "", key.lower())
            if any(
                part in label
                for part in (
                    "token",
                    "password",
                    "authorization",
                    "signature",
                    "secret",
                    "appkey",
                    "clientid",
                )
            ) or any(secret in key for secret in secrets):
                continue
            clean[key] = _redact(item, secrets, depth + 1)
        return clean
    if isinstance(value, list):
        return [_redact(item, secrets, depth + 1) for item in value]
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, "[redacted]")
    return value


def response_data(session, values, job, reply):
    if not isinstance(reply, dict):
        return None
    secrets = [
        session["client_id"],
        session["client_secret"],
        session["access_token"],
        values.get("x-signature"),
        decode(job.payload).get("account_password"),
    ]
    return _redact(reply, [s for s in secrets if s])


def _field(data, key, pattern):
    value = data.get(key) if data else None
    return value if isinstance(value, str) and re.fullmatch(pattern, value) else None


def request(manager, job, sign):
    """@source https://developers.hanaw.com/apis/rest-api-guide#공통-응답-필드
    @field code (string)
    @official 처리 결과 코드.
    @field request_id (string)
    @official 요청 추적 식별자.
    @rule HTTP 수신 결과와 API별 업무 코드를 분리한다.
    @edge 주문 접수와 체결을 구분한다. HTTP 200만으로 체결을 판정하지 않는다.
    """
    start = time.monotonic()
    result = {
        "id": job.ident,
        "index": job.index,
        "product": job.product,
        "ok": False,
        "http_status": None,
        "code": None,
        "request_id": None,
        "attempts": 0,
        "data": None,
        "error": None,
    }
    try:
        if manager is None:
            raise Failure("product_not_configured")
        if manager.product != job.product:
            raise Failure("product_mismatch")
        rejected = None
        while True:
            session = manager.session(rejected=rejected)
            with manager.limits.slot(manager.key), (
                manager.order_lease(session) if job.order else nullcontext()
            ):
                # @edge 한도 대기 후에 서명 시각과 nonce를 정한다.
                values = headers(session, job, sign)
                result.update(
                    attempts=result["attempts"] + 1,
                    http_status=None,
                    code=None,
                    request_id=None,
                )
                status, reply = manager.post(job.path, values, job.payload)
            result["http_status"] = status
            data = response_data(session, values, job, reply)
            result["code"] = _field(data, "code", r"[A-Za-z0-9_-]{1,32}")
            result["request_id"] = _field(data, "request_id", r"[A-Za-z0-9_.-]{1,128}")
            # @source https://developers.hanaw.com/apis/error-handling
            # @rule 토큰 거절이 명시된 조회만 한 번 재전송한다. 주문은 재전송하지 않는다.
            if status == 401 and result["code"] == "EGW00121":
                rejected = session["access_token"]
                if job.order or result["attempts"] >= 2:
                    manager.session(
                        rejected=rejected, invalidate=True, stop=not job.order
                    )
                    raise Failure("token_rejected")
                continue
            if status not in (200, 201):
                raise Failure("rate_limited" if status == 429 else "http_error")
            if result["code"] is None:
                raise Failure("invalid_response")
            result.update(ok=True, data=data)
            break
    except Failure as exc:
        result["error"] = (
            "product_not_configured" if exc.code == "not_configured" else exc.code
        )
    result["elapsed_ms"] = int((time.monotonic() - start) * 1000)
    return result


def schedule(jobs, workers, ordered):
    """@rule 비동기 실행은 상품별로 한 건씩 배정하고, JSON은 출력 대기 구간을 제한한다."""
    window = workers * 2 if ordered else max(1, len(jobs))
    for first in range(0, len(jobs), window):
        queues = {}
        for index in range(first, min(first + window, len(jobs))):
            key = getattr(jobs[index], "product", None)
            queues.setdefault(key, deque()).append(index)
        while any(queues.values()):
            for queue in queues.values():
                if queue:
                    yield queue.popleft()


def execute(jobs, run, workers, ordered):
    """Bound the number of active and completed jobs even when the first item is slow."""
    if workers == 1:
        for job in jobs:
            yield run(job)
        return
    completed = Queue()
    indices = schedule(jobs, workers, ordered)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending, ready = {}, {}
        pos = written = 0
        while written < len(jobs):
            while (
                pos < len(jobs)
                and len(pending) < workers
                and (not ordered or pos - written < workers * 2)
            ):
                next_index = next(indices)
                task = pool.submit(run, jobs[next_index])
                pending[task] = next_index
                task.add_done_callback(completed.put)
                pos += 1
            future = completed.get()
            index = pending.pop(future)
            if not ordered:
                yield future.result()
                written += 1
            else:
                ready[index] = future.result()
                while written in ready:
                    yield ready.pop(written)
                    written += 1
