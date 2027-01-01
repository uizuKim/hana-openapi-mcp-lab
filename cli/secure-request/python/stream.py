"""One worker per connection. Only validated market data goes to stdout."""

import logging
import secrets
import ssl
import sys
import threading
import time
from collections import defaultdict
from contextlib import ExitStack

from auth import Manager
from client import Https
from limits import Limits
from protocol import Failure, decode, encode
from subscriptions import KEYS, catalog
from vault import Vault

ORIGIN = "wss://ws-openapi.hanaw.com:19443"
MAX_FRAME = 1024 * 1024
SPACING = 0.55
CHECK_TOKEN = 30
STABLE = 60
SERVER_CODES = {"10011", "EGW00311", "EWS10003", "ESW10003", "EWS10005", "EGW00121"}


def millis():
    return time.time_ns() // 1_000_000


class Disconnected(Exception):
    """Retryable transport interruption, with no raw server text."""


def transport():
    try:
        from websockets.exceptions import (
            ConnectionClosed,
            InvalidHandshake,
            InvalidStatus,
        )
        from websockets.sync.client import connect
    except ImportError:
        raise Failure("websockets_required") from None
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_default_certs()
    logger = logging.Logger("quote")
    logger.disabled = True

    class Socket:
        def __init__(self, timeout):
            try:
                self.conn = connect(
                    ORIGIN,
                    ssl=context,
                    proxy=None,
                    compression=None,
                    open_timeout=timeout,
                    close_timeout=1,
                    ping_interval=20,
                    ping_timeout=20,
                    max_size=MAX_FRAME,
                    max_queue=16,
                    logger=logger,
                )
            except InvalidStatus as exc:
                if 500 <= exc.response.status_code < 600:
                    raise Disconnected() from None
                raise Failure("handshake_rejected") from None
            except ssl.SSLCertVerificationError:
                raise Failure("tls_verification_failed") from None
            except (InvalidHandshake, OSError, TimeoutError, ConnectionClosed):
                raise Disconnected() from None

        def send(self, message):
            try:
                self.conn.send(message)
            except (ConnectionClosed, OSError):
                raise Disconnected() from None

        def poll(self, timeout):
            try:
                return self.conn.recv(timeout)
            except TimeoutError:
                return None
            except ConnectionClosed as exc:
                if exc.rcvd and exc.rcvd.code in (1002, 1003, 1007, 1008, 1009):
                    raise Failure("protocol_rejected") from None
                raise Disconnected() from None
            except OSError:
                raise Disconnected() from None

        def close(self):
            try:
                self.conn.close()
            except (OSError, ConnectionClosed):
                pass

    return Socket


def envelope(session, sub=None):
    """@source https://developers.hanaw.com/apis/websocket-guide
    @field header.authorization (string)
    @rule 연결 후 각 메시지에 Bearer 토큰을 넣는다. 토큰 교체 메시지의 body는 비워 둔다.
    """
    return encode(
        {
            "header": {"authorization": "Bearer " + session["access_token"]},
            "body": {} if sub is None else {"subscribe": sub},
        }
    ).decode()


def parse_frame(raw, active, session):
    """@rule 이 연결에서 이미 요청한 채널과 키만 허용하고, 공개 스키마의 문자열 필드만 보낸다."""
    if not isinstance(raw, str) or len(raw) > MAX_FRAME:
        raise Failure("invalid_frame")
    try:
        msg = decode(raw)
    except Failure:
        raise Failure("invalid_frame") from None
    if not isinstance(msg, dict):
        raise Failure("invalid_frame")
    if msg.get("type") == "error":
        err = msg.get("error")
        code = err.get("code") if isinstance(err, dict) else None
        if code == 10011:
            code = "10011"
        raise Failure(
            code
            if isinstance(code, str) and code in SERVER_CODES
            else "stream_rejected"
        )
    name = msg.get("channel")
    if msg.get("type") != "message" or not isinstance(name, str) or name not in active:
        return None
    cat = catalog()
    rule = cat["channels"][name]
    field = KEYS[rule["key"]]
    val = msg.get(field)
    if not isinstance(val, str) or val not in active[name]:
        return None
    body = msg.get("data")
    if not isinstance(body, dict):
        raise Failure("invalid_frame")
    data = {}
    for k in cat["schemas"][rule["schema"]]:
        if k not in body:
            continue
        value = body[k]
        if (
            not isinstance(value, str)
            or len(value) > 256
            or any(ord(c) < 32 or ord(c) == 127 for c in value)
        ):
            raise Failure("invalid_frame")
        if "bearer " in value.lower() or any(
            session[f] in value for f in ("access_token", "client_id", "client_secret")
        ):
            raise Failure("sensitive_frame")
        data[k] = value
    if not data:
        raise Failure("invalid_frame")
    return {"type": "message", "channel": name, field: val, "data": data}, field, val


class Feed:
    """Serialize output and enforce one event budget across all products."""

    def __init__(self, opts, out, err):
        self.out, self.err = out, err
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.deadline = (
            time.monotonic() + int(opts["--seconds"])
            if "--seconds" in opts
            else float("inf")
        )
        self.limit = int(opts.get("--max-events", 0))
        self.retry = "--no-reconnect" not in opts
        self.count = 0
        self.failed = False
        self.interrupted = False

    def remaining(self):
        return self.deadline - time.monotonic()

    def done(self):
        return self.stop.is_set() or self.remaining() <= 0

    def write(self, stream, row):
        try:
            stream.write(encode(row) + b"\n")
            stream.flush()
        except (OSError, ValueError):
            self.stop.set()
            self.failed = True
            raise Failure("output_failed") from None

    def status(self, event, **info):
        with self.lock:
            if event == "error":
                self.failed = True
            self.write(self.err, {"event": event, "at_ms": millis(), **info})

    def emit(self, msg, first):
        with self.lock:
            if self.done():
                return False
            if first is not None:
                self.write(self.err, first)
            self.write(self.out, msg)
            self.count += 1
            if self.limit and self.count >= self.limit:
                self.stop.set()
            return True


class Worker:
    def __init__(self, feed, manager, link, dial):
        self.feed, self.manager, self.link, self.dial = feed, manager, link, dial
        self.ident = {
            "product": link["product"],
            "connection": link["connection"],
            "generation": 0,
        }
        self.last = {}
        self.lost = {}
        self.attempts = 0
        self.opened = None
        self.seen = set()
        self.sent = 0

    def report(self, event, **values):
        self.feed.status(event, **self.ident, **values)

    def connected(self, sock, session):
        self.ident["generation"] += 1
        self.opened = time.monotonic()
        self.report("connected")
        subs = self.link["subscriptions"]
        active = {}
        next_send = 0
        check_at = self.opened + CHECK_TOKEN
        while not self.feed.done():
            now = time.monotonic()
            if now >= next_send:
                if now >= check_at:
                    refreshed = self.manager.session()
                    check_at = time.monotonic() + CHECK_TOKEN
                    if self.feed.done():
                        break
                    if refreshed["access_token"] != session["access_token"]:
                        sock.send(envelope(refreshed))
                        session = refreshed
                        self.session = session
                        next_send = time.monotonic() + SPACING
                        self.report("token_updated")
                elif self.sent < len(subs):
                    sub = subs[self.sent]
                    sock.send(envelope(session, sub))
                    next_send = time.monotonic() + SPACING
                    self.sent += 1
                    channel = sub["channel"]
                    key = catalog()["channels"][channel]["key"]
                    active[channel] = set(sub[key])
                    self.report("subscription_sent", **sub)
            due = next_send if self.sent < len(subs) else check_at
            timeout = min(
                0.2, self.feed.remaining(), max(0.001, due - time.monotonic())
            )
            if timeout <= 0:
                continue
            raw = sock.poll(timeout)
            if raw is None:
                continue
            stamp = millis()
            result = parse_frame(raw, active, session)
            if result is None:
                continue
            msg, field, value = result
            pair = (msg["channel"], value)
            first = None
            if pair not in self.seen:
                first = {
                    **self.ident,
                    "event": "first_message",
                    "at_ms": stamp,
                    "channel": pair[0],
                    field: value,
                }
                if pair in self.last:
                    first.update(
                        event="resumed",
                        last_received_at_ms=self.last[pair],
                        disconnected_at_ms=self.lost.get(pair),
                    )
            if self.feed.emit({**msg, **self.ident, "received_at_ms": stamp}, first):
                self.last[pair] = stamp
                self.lost.pop(pair, None)
                self.seen.add(pair)

    def work(self):
        short = 0
        renewed = False
        delay = 1
        completed = False
        while not self.feed.done():
            self.opened = None
            self.seen.clear()
            self.sent = 0
            self.session = self.manager.session()
            if self.feed.done():
                break
            self.attempts += 1
            retry = "disconnected"
            try:
                sock = self.dial(min(8, self.feed.remaining()))
                try:
                    self.connected(sock, self.session)
                    completed = True
                    break
                finally:
                    sock.close()
            except Failure as exc:
                if exc.code != "EGW00121":
                    raise
                retry = exc.code
            except Disconnected:
                pass
            stable = (
                self.opened is not None and time.monotonic() - self.opened >= STABLE
            )
            if stable:
                renewed = False
            if self.opened is not None:
                lost = millis()
                for pair in self.last:
                    self.lost.setdefault(pair, lost)
                self.report("disconnected", reason=retry, disconnected_at_ms=lost)
            if retry == "EGW00121":
                stop = renewed or not self.feed.retry
                self.manager.session(
                    rejected=self.session["access_token"], invalidate=True, stop=stop
                )
                if stop:
                    raise Failure("token_rejected")
                renewed = True
            if not self.feed.retry:
                raise Failure("disconnected")
            if stable or self.seen:
                delay = 1
                short = 0
            elif self.opened is not None:
                short += 1
                if short >= 10:
                    raise Failure("reconnect_limit")
            pause = delay + secrets.randbelow(1000) / 1000
            self.report("reconnecting", reason=retry, wait_ms=round(pause * 1000))
            self.feed.stop.wait(max(0, min(pause, self.feed.remaining())))
            delay = min(delay * 2, 30)
        if not self.feed.stop.is_set() and (
            not completed or self.sent < len(self.link["subscriptions"])
        ):
            raise Failure("stream_incomplete")

    def run(self):
        try:
            self.work()
        except Failure as exc:
            if exc.code != "output_failed":
                self.report("error", error=exc.code, attempts=self.attempts)
        except Exception:
            self.report("error", error="local_error", attempts=self.attempts)


def run_locked(worker, slot):
    try:
        worker.run()
    except Failure:
        worker.feed.failed = True
        worker.feed.stop.set()
    finally:
        slot.close()


def start(feed, links, managers, dial):
    groups = defaultdict(list)
    for link in links:
        groups[link["product"]].append(link)
    threads = []
    with ExitStack() as slots:
        for p, group in groups.items():
            m = managers[p]
            try:
                locked = m.limits.streams(m.stream_key(), len(group))
            except Failure as exc:
                error = (
                    "product_not_configured"
                    if exc.code == "not_configured"
                    else exc.code
                )
                for link in group:
                    feed.status("error", error=error, **link, attempts=0)
                continue
            for lock, link in zip(locked, group):
                slots.enter_context(lock)
                worker = Worker(feed, m, link, dial)
                threads.append(threading.Thread(target=run_locked, args=(worker, lock)))
        try:
            for t in threads:
                t.start()
            while any(t.is_alive() for t in threads):
                for t in threads:
                    t.join(0.05)
        except KeyboardInterrupt:
            feed.interrupted = True
        finally:
            feed.stop.set()
            for t in threads:
                if t.ident is not None:
                    t.join()
    feed.status(
        "summary", messages=feed.count, ok=not feed.failed and not feed.interrupted
    )
    return 130 if feed.interrupted else int(feed.failed)


def run_stream(profile, opts, links):
    dial = transport()
    vault, limits, post = Vault(), Limits(), Https()
    managers = {
        p: Manager(profile, vault, limits, post, product=p)
        for p in {link["product"] for link in links}
    }
    return start(
        Feed(opts, sys.stdout.buffer, sys.stderr.buffer), links, managers, dial
    )
