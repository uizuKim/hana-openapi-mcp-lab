"""Hana REST request validation and signing. No vault access and no networking."""

import base64
import hashlib
import hmac
import json
import math
import re
import time
import uuid
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

ORIGIN = "https://openapi.hanaw.com:18443"
ROUTES_SHA256 = "a455f2bc90212215bc815bbd428811b730b5aace8c40cae01043645a415a65df"
MAX_INPUT = 2 * 1024 * 1024
MAX_BATCH = 500
MAX_RESPONSE = 16 * 1024 * 1024
TOKEN_PATH = "/v1/oauth2/token"
PRODUCTS = ("010", "210", "220")


class Failure(Exception):
    """Public errors carry a fixed code, never user data."""

    def __init__(self, code, index=None):
        super().__init__(code)
        self.code = code
        self.index = index


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def _unique(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise Failure("duplicate_field")
        out[key] = value
    return out


def _invalid(_):
    raise Failure("invalid_json")


def decode(raw):
    try:
        text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        value = json.loads(text, object_pairs_hook=_unique, parse_constant=_invalid)
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        return value
    except (UnicodeError, ValueError, RecursionError):
        raise Failure("invalid_json") from None


def encode(value):
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode("utf-8")


@lru_cache(maxsize=1)
def routes():
    raw = (Path(__file__).resolve().parents[1] / "routes.json").read_bytes()
    if sha256(raw) != ROUTES_SHA256:
        raise Failure("route_index_changed")
    return decode(raw)


def resolve(url):
    """@rule URL은 공식 호스트 또는 명세의 절대 경로만 허용한다."""
    if not isinstance(url, str) or len(url) > 512:
        raise Failure("invalid_url")
    path = url.removeprefix(ORIGIN)
    if not re.fullmatch(r"/v1/[a-zA-Z0-9_/-]+", path):
        raise Failure("invalid_url")
    table = routes()
    if path in table:
        return path, table[path]
    # @edge 주문 번호가 들어가는 정정·취소 경로는 실제 번호를 서명한다.
    parts = path.split("/")
    if parts[-1] in ("replace", "cancel") and re.fullmatch(r"[0-9]{1,40}", parts[-2]):
        parts[-2] = "{order_id}"
        spec = table.get("/".join(parts))
        if spec and spec["signed"]:
            return path, spec
    raise Failure("unknown_route")


@dataclass(frozen=True, repr=False)
class Job:
    index: int
    ident: str | int
    path: str
    payload: bytes
    order: bool
    product: str

    def preview(self, sign):
        return {
            "index": self.index,
            "id": self.ident,
            "product": self.product,
            "ok": True,
            "dry_run": True,
            "method": "POST",
            "path": self.path,
            "order": self.order,
            "signed": self.order or sign == "all",
            "body_bytes": len(self.payload),
            "fields": sorted(decode(self.payload)),
        }


def job(index, ident, url, payload, product=None):
    path, spec = resolve(url)
    # @source https://developers.hanaw.com/guides/apply
    # @rule 상품 코드는 계좌 선택에만 사용한다. 서명하고 전송하는 본문에는 넣지 않는다.
    required = spec["product"]
    if product is not None and product not in PRODUCTS:
        raise Failure("invalid_product")
    if required and product and required != product:
        raise Failure("product_mismatch")
    selected = required or product
    if selected not in PRODUCTS:
        raise Failure("product_required")
    body = decode(payload)
    if not isinstance(body, dict):
        raise Failure("body_object_required")
    if not set(spec["required"]).issubset(body):
        raise Failure("missing_field")
    if set(body) - spec["types"].keys():
        raise Failure("unknown_field")
    for key, value in body.items():
        if spec["types"][key] == "string":
            valid = isinstance(value, str) and not any(ord(c) < 32 for c in value)
        else:
            valid = (
                type(value) in (int, float)
                and abs(value) <= 9007199254740991
                and math.isfinite(value)
            )
        if not valid or (key in spec["choices"] and value not in spec["choices"][key]):
            raise Failure("invalid_field")
    return Job(index, ident, path, payload, spec["signed"], selected)


def _body_slices(text):
    """@rule 벌크 입력의 body도 공백, 필드 순서, 소수 자릿수를 포함해 원문 그대로 사용한다."""
    decoder = json.JSONDecoder()

    def skip(i):
        while i < len(text) and text[i] in " \t\r\n":
            i += 1
        return i

    # 전체 JSON과 각 요청의 구조 검증을 통과한 자료만 순회한다.
    i = skip(skip(0) + 1)
    while text[i] != "]":
        i = skip(i + 1)
        while True:
            key, end = decoder.raw_decode(text, i)
            i = skip(skip(end) + 1)
            _, end = decoder.raw_decode(text, i)
            if key == "body":
                yield text[i:end].encode("utf-8")
            i = skip(end)
            if text[i] == "}":
                break
            i = skip(i + 1)
        i = skip(i + 1)
        if text[i] == ",":
            i = skip(i + 1)


def parse_jobs(raw, url=None, product=None):
    if len(raw) > MAX_INPUT:
        raise Failure("input_too_large")
    if url is not None:
        return [job(0, 0, url, raw, product)]
    items = decode(raw)
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_BATCH:
        raise Failure("batch_size")
    seen = set()
    for i, item in enumerate(items):
        if (
            not isinstance(item, dict)
            or not {"url", "body"} <= item.keys()
            or item.keys() - {"url", "body", "id", "product"}
        ):
            raise Failure("invalid_item", i)
        ident = item.get("id", i)
        if not (
            (type(ident) is int and 0 <= ident <= 9007199254740991)
            or (isinstance(ident, str) and re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", ident))
        ):
            raise Failure("invalid_id", i)
        if str(ident) in seen:
            raise Failure("duplicate_id", i)
        seen.add(str(ident))
    jobs = []
    for i, (item, payload) in enumerate(
        zip(items, _body_slices(raw.decode("utf-8")), strict=True)
    ):
        try:
            if "product" in item and item["product"] not in PRODUCTS:
                raise Failure("invalid_product")
            if product and item.get("product", product) != product:
                raise Failure("product_mismatch")
            jobs.append(
                job(
                    i,
                    item.get("id", i),
                    item["url"],
                    payload,
                    item.get("product", product),
                )
            )
        except Failure as exc:
            raise Failure(exc.code, i) from None
    return jobs


def signature(secret, path, raw, timestamp, nonce):
    """@source https://developers.hanaw.com/apis/rest-api-guide#부인방지-서명
    @field x-signature (string)
    @official 부인방지 서명(Base64).
    @rule 타임스탬프, UUID, 요청 경로, 본문 해시를 구분자 없이 연결한다.
    @edge 해시를 계산한 바이트를 그대로 전송한다. 전송 전에 JSON을 다시 만들지 않는다.
    """
    value = (timestamp + nonce + path + sha256(raw)).encode("utf-8")
    return base64.b64encode(
        hmac.digest(secret.encode("utf-8"), value, "sha256")
    ).decode("ascii")


def headers(session, request, sign):
    """@source https://developers.hanaw.com/openapi.json
    @field x-timestamp (string)
    @official 요청 생성 시각(UTC epoch 밀리초).
    @field x-nonce (string)
    @official 요청 고유값(UUID).
    @rule 주문은 서명 옵션과 관계없이 서명한다.
    @edge 재시도에도 새 UUID를 사용한다.
    """
    values = {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + session["access_token"],
    }
    if sign == "all" or request.order:
        stamp = str(time.time_ns() // 1_000_000)
        nonce = str(uuid.uuid4())
        values.update(
            {
                "x-timestamp": stamp,
                "x-nonce": nonce,
                "x-signature": signature(
                    session["client_secret"],
                    request.path,
                    request.payload,
                    stamp,
                    nonce,
                ),
            }
        )
    return values
