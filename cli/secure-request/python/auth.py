"""Profile and access token lifecycle shared with the Rust CLI."""

import re
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from threading import Lock
from urllib.parse import urlencode

from protocol import PRODUCTS, TOKEN_PATH, Failure, sha256

KST = timezone(timedelta(hours=9))
MARGIN = 600


def profile_name(name):
    if not re.fullmatch("[a-z0-9][a-z0-9_-]{0,47}", name):
        raise Failure("invalid_profile")
    return name


def printable(value, limit):
    return (
        isinstance(value, str)
        and 0 < len(value) <= limit
        and all(33 <= ord(c) <= 126 for c in value)
    )


def credentials(key, secret):
    if not printable(key, 512) or not printable(secret, 1024):
        raise Failure("invalid_credentials")
    return {"v": 1, "client_id": key, "client_secret": secret}


def token_info(payload, started, now):
    """@source https://developers.hanaw.com/apis/auth/issue-access-token
    @field expires_date (string)
    @official 토큰 만료 일시(`YYYY-MM-DD HH:mm:ss`, KST).
    @field expires_in (number)
    @official 유효 기간(초).
    @rule 서버 만료 일시와 발급 요청 시각에 유효 기간을 더한 값 중 이른 시각을 쓴다.
    @edge 시각이나 토큰을 확인할 수 없으면 저장하지 않는다.
    """
    if (
        not isinstance(payload, dict)
        or payload.get("scope") != "login"
        or payload.get("token_type") != "Bearer"
        or not printable(payload.get("access_token"), 2048)
        or not isinstance(payload.get("expires_date"), str)
        or type(payload.get("expires_in")) is not int
        or not 0 < payload["expires_in"] <= 86400
    ):
        raise Failure("invalid_token_response")
    try:
        stamp = datetime.strptime(payload["expires_date"], "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=KST
        )
        if stamp.strftime("%Y-%m-%d %H:%M:%S") != payload["expires_date"]:
            raise ValueError
        expires = min(int(stamp.timestamp()), started + payload["expires_in"])
    except (ValueError, OverflowError, OSError):
        raise Failure("invalid_token_response") from None
    if started > now or expires <= now + MARGIN:
        raise Failure("token_lifetime_too_short")
    return {
        "v": 1,
        "access_token": payload["access_token"],
        "issued_at": started,
        "expires_at": expires,
    }


def state(token, now):
    if token is None:
        return "missing"
    if token["issued_at"] > now:
        return "clock_changed"
    if token["expires_at"] <= now:
        return "expired"
    if token["expires_at"] <= now + MARGIN:
        return "renew_due"
    return "valid"


def describe(profile, token, now):
    expires = token["expires_at"] if token else None
    return {
        "ok": True,
        "profile": profile,
        "token": state(token, now),
        "expires_at": datetime.fromtimestamp(expires, KST).isoformat()
        if expires
        else None,
        "remaining_s": max(0, expires - now) if expires else 0,
    }


class Manager:
    """One client for a command. Each refresh is guarded across threads and processes."""

    def __init__(
        self,
        profile,
        vault,
        limits,
        post,
        now=lambda: int(time.time()),
        *,
        product="010",
    ):
        self.profile = profile_name(profile)
        if product not in PRODUCTS:
            raise Failure("invalid_product")
        self.product = product
        self.name = f"p-{profile}.{product}"
        self.vault, self.limits, self.post, self.now = vault, limits, post, now
        self.lock = Lock()
        self.key = None
        self.binding = None
        self.revision = None
        self.blocked = None

    def _bind(self, cred):
        if not cred:
            raise Failure("not_configured")
        try:
            if type(cred.get("v")) is not int or cred != credentials(
                cred.get("client_id"), cred.get("client_secret")
            ):
                raise Failure("vault_corrupt")
        except Failure:
            raise Failure("vault_corrupt") from None
        key = sha256(cred["client_id"].encode())
        binding = sha256((cred["client_id"] + "\0" + cred["client_secret"]).encode())
        with self.limits.registration(self.name) as revision:
            if self.binding is not None and (self.binding, self.revision) != (
                binding, revision
            ):
                raise Failure("profile_changed")
            self.key, self.binding, self.revision = key, binding, revision
        return cred

    @contextmanager
    def order_lease(self, session):
        # 한도 대기가 끝난 뒤 전송 직전에 확인한다. 전송이 끝날 때까지
        # 다른 요청의 읽기는 허용하고, 같은 상품의 키 변경만 기다리게 한다.
        with self.limits.registration(self.name) as revision:
            current = self.vault.read(self.name)
            if current is None:
                raise Failure("not_configured")
            if revision != session["revision"] or current != credentials(
                session["client_id"], session["client_secret"]
            ):
                raise Failure("profile_changed")
            yield

    def _cached(self):
        entry = self.vault.read("t-" + self.key)
        if entry is None:
            return None
        if (
            set(entry) != {"v", "binding", "access_token", "issued_at", "expires_at"}
            or type(entry["v"]) is not int
            or entry["v"] != 1
            or not printable(entry["access_token"], 2048)
            or type(entry["issued_at"]) is not int
            or type(entry["expires_at"]) is not int
            or not 0
            < entry["issued_at"]
            < entry["expires_at"]
            <= min(entry["issued_at"] + 86400, 253402268399)
        ):
            raise Failure("vault_corrupt")
        return entry if self.binding == entry["binding"] else None

    def configure(self, key, secret, replace=False):
        cred = credentials(key, secret)
        # @rule 같은 프로필 안에서 하나의 앱 키를 서로 다른 상품에 중복 등록하지 않는다.
        with self.limits.lock("g-" + self.profile), self.limits.lock(self.name):
            for other in PRODUCTS:
                if other != self.product:
                    entry = self.vault.read(f"p-{self.profile}.{other}")
                    if entry and entry.get("client_id") == key:
                        raise Failure("duplicate_app_key")
            old = self.vault.read(self.name)
            if old is not None and not replace:
                raise Failure("profile_exists")
            if old is not None and old != cred:
                self._bind(old)
                with self.limits.lock("t-" + self.key):
                    self.vault.delete("t-" + self.key)
            if old != cred:
                with self.limits.registration(self.name, change=True):
                    self.vault.write(self.name, cred)
            self.binding = None
            self.revision = None
            self.blocked = None
        return {
            "ok": True,
            "profile": self.profile,
            "product": self.product,
            "configured": True,
        }

    def migrate(self, source=None):
        """@edge 이전 단일 프로필의 상품은 추측하지 않는다. 사용자가 정한 계좌로만 옮긴다."""
        legacy = "p-" + profile_name(source or self.profile)
        with self.limits.lock(legacy):
            old = self._bind(self.vault.read(legacy))
            self.configure(old["client_id"], old["client_secret"])
            self.vault.delete(legacy)
        return {
            "ok": True,
            "profile": self.profile,
            "product": self.product,
            "migrated": True,
        }

    def forget(self):
        with self.limits.lock(self.name):
            self._bind(self.vault.read(self.name))
            with self.limits.lock("t-" + self.key):
                self.vault.delete("t-" + self.key)
                with self.limits.registration(self.name, change=True):
                    self.vault.delete(self.name)
        return {
            "ok": True,
            "profile": self.profile,
            "product": self.product,
            "forgotten": True,
        }

    def stream_key(self):
        with self.lock, self.limits.lock(self.name):
            self._bind(self.vault.read(self.name))
            return self.key

    def status(self):
        with self.limits.lock(self.name):
            self._bind(self.vault.read(self.name))
            with self.limits.lock("t-" + self.key):
                return dict(
                    describe(self.profile, self._cached(), self.now()),
                    product=self.product,
                    configured=True,
                )

    def _issue(self, cred):
        form = urlencode(
            {
                "client_id": cred["client_id"],
                "client_secret": cred["client_secret"],
                "grant_type": "client_credentials",
                "scope": "login",
            }
        ).encode("ascii")
        with self.limits.slot(self.key):
            started = self.now()
            status, reply = self.post(
                TOKEN_PATH, {"Content-Type": "application/x-www-form-urlencoded"}, form
            )
        if status != 200:
            raise Failure(
                "issuance_rate_limited" if status == 429 else "issuance_failed"
            )
        entry = dict(token_info(reply, started, self.now()), binding=self.binding)
        self.vault.write("t-" + self.key, entry)
        return entry

    def session(self, *, force=False, rejected=None, invalidate=False, stop=False):
        """@source https://developers.hanaw.com/guides/authentication
        @rule 발급 잠금을 얻은 뒤 저장소를 다시 읽어 먼저 갱신된 토큰을 재사용한다.
        @edge 이전 요청에서 뒤늦게 도착한 401이 새 토큰을 지우지 못하게 한다.
        """
        with self.lock, self.limits.lock(self.name):
            if self.blocked:
                raise Failure(self.blocked)
            cred = self._bind(self.vault.read(self.name))
            with self.limits.lock("t-" + self.key):
                cached = self._cached()
                same = cached and cached["access_token"] == rejected
                if same:
                    self.vault.delete("t-" + self.key)
                    cached = None
                    # @edge 새 토큰도 거절되면 같은 배열에서 발급을 반복하지 않는다.
                    if stop:
                        self.blocked = "token_rejected"
                if invalidate:
                    return None
                issued = force or state(cached, self.now()) != "valid"
                if issued:
                    try:
                        cached = self._issue(cred)
                    except Failure as exc:
                        self.blocked = exc.code
                        raise
                return dict(cred, **cached, issued=issued, revision=self.revision)

    def token(self, force=False):
        session = self.session(force=force)
        return dict(
            describe(self.profile, session, self.now()),
            product=self.product,
            issued=session["issued"],
        )


def account_status(manager):
    try:
        return manager.status()
    except Failure as exc:
        if exc.code != "not_configured":
            raise
        return {
            "ok": True,
            "profile": manager.profile,
            "product": manager.product,
            "configured": False,
        }


def preflight(managers, jobs):
    """@rule 상품별 키를 먼저 확인한다. 주문이 섞이면 하나라도 빠진 배열을 전송하지 않는다."""
    strict = any(j.order for j in jobs)
    selected = {}
    for j in jobs:
        if j.product in selected:
            continue
        manager = managers[j.product]
        if account_status(manager)["configured"]:
            selected[j.product] = manager
        elif strict:
            raise Failure("product_not_configured", j.index)
        else:
            selected[j.product] = None
    return selected
