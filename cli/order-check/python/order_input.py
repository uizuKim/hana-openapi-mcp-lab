"""JSON input, decimal precision and API paths. No HTTP or credential access."""

import json
import re
import sys
from datetime import date
from decimal import Decimal, InvalidOperation, getcontext
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = json.loads((ROOT / "catalog.json").read_text("utf8"))
MESSAGES = json.loads((ROOT / "messages.json").read_text("utf8"))
POLICY = json.loads((ROOT / "policy.json").read_text("utf8"))
ORIGIN = "https://openapi.hanaw.com:18443"
PRODUCTS = ("010", "210", "220")
LIMIT = 2 * 1024 * 1024
getcontext().prec = 80


class Problem(Exception):
    """Only return a defined reason. Do not interpolate input values or file paths."""


class FractionLiteral(Decimal):
    """Keep 1.0 and 1e0 distinct from integer request IDs."""


def json_number(s):
    if len(s) > 128:
        raise Problem("invalid_json")
    text = s.lower()
    if "e" in text and abs(int(text.split("e", 1)[1])) > 999999:
        raise Problem("invalid_json")
    return FractionLiteral(s) if "." in s or "e" in text else Decimal(s)


def pairs(items):
    out = {}
    for k, v in items:
        if k in out or k in (
            "$serde_json::private::Number",
            "$serde_json::private::RawValue",
        ):
            raise Problem("invalid_json")
        out[k] = v
    return out


def constant(_):
    raise Problem("invalid_json")


def depth(value, level=0):
    if isinstance(value, (dict, list)):
        if level >= 32:
            raise Problem("invalid_json")
        if isinstance(value, dict):
            for key in value:
                key.encode("utf8")
        for child in value.values() if isinstance(value, dict) else value:
            depth(child, level + 1)
    elif isinstance(value, str):
        value.encode("utf8")


def read_json(name):
    try:
        if name == "-":
            raw = sys.stdin.buffer.read(LIMIT + 1)
        else:
            with open(name, "rb") as handle:
                raw = handle.read(LIMIT + 1)
    except (OSError, ValueError):
        raise Problem("unreadable") from None
    return parse_json(raw)


def parse_json(raw):
    if len(raw) > LIMIT:
        raise Problem("input_size")
    try:
        obj = json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=pairs,
            parse_float=json_number,
            parse_int=json_number,
            parse_constant=constant,
        )
        depth(obj)
        return obj
    except (UnicodeError, ValueError, InvalidOperation, OverflowError, RecursionError):
        raise Problem("invalid_json") from None


def resolve(url, describe=False):
    # @rule 모든 경로와 원주문번호는 ASCII다. 문자 수와 UTF-8 바이트 수가 달라지는 경로는 제외한다.
    if not isinstance(url, str) or len(url) > 512 or not url.isascii():
        return None, None, False
    path = url.removeprefix(ORIGIN)
    if path in CATALOG:
        return path, None, describe or "{order_id}" not in path
    pieces = path.split("/")
    if len(pieces) >= 4 and pieces[-1] in ("cancel", "replace"):
        ident = pieces[-2]
        pieces[-2] = "{order_id}"
        key = "/".join(pieces)
        if key in CATALOG:
            # @edge 해외파생의 원주문 식별자는 문자열로 유지한다. 다른 시장은 숫자 경로다.
            valid = (
                re.fullmatch("[A-Za-z0-9_-]{1,40}", ident)
                if CATALOG[key]["order_id"] == "string"
                else re.fullmatch("[0-9]{1,40}", ident) and ident.strip("0")
            )
            return key, ident, bool(valid)
    return None, None, False


def day(s):
    if not isinstance(s, str) or not re.fullmatch("[0-9]{8}", s):
        return None
    try:
        return date(int(s[:4]), int(s[4:6]), int(s[6:]))
    except ValueError:
        return None


def invalid_number(value):
    if not isinstance(value, Decimal) or not value.is_finite():
        return "number"
    if value:
        _, digits, exp = value.as_tuple()
        if (
            value.adjusted() > 15
            or value.adjusted() < -18
            or (exp < -18 and any(digits[exp + 18 :]))
        ):
            return "number_limit"
    return None


def text_ok(v):
    return (
        isinstance(v, str)
        and v
        and v == v.strip()
        and not any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in v)
    )


def ident_key(v):
    if (
        type(v) is Decimal
        and not invalid_number(v)
        and 0 <= v <= 9007199254740991
        and v == int(v)
    ):
        return str(int(v))
    if isinstance(v, str) and re.fullmatch("[a-zA-Z0-9_.-]{1,64}", v):
        return v
    return None


def safe_key(name):
    return name if re.fullmatch("[a-z][a-z_]{0,30}", name) else "?"


def load_jobs(opts):
    multi = "batch" in opts
    if multi:
        jobs = read_json(opts["batch"])
        if not isinstance(jobs, list) or not 1 <= len(jobs) <= 500:
            raise Problem("batch_size")
    else:
        jobs = [{"url": opts["url"], "body": read_json(opts["body"])}]
    contexts = [{} for _ in jobs]
    if "context" in opts:
        c = read_json(opts["context"])
        contexts = c if multi else [c]
        if not isinstance(contexts, list) or len(contexts) != len(jobs):
            raise Problem("context_count")
    return jobs, contexts
