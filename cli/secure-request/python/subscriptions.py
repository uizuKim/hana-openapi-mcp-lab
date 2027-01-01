"""Validate quote-only subscriptions and partition them by product and connection."""

import re
from functools import lru_cache
from pathlib import Path

from protocol import MAX_BATCH, MAX_INPUT, PRODUCTS, Failure, decode, sha256

CHANNELS_SHA256 = "ae70d2da867441448c09f02ff63d23507ef0f810a1562a7fac2c7c2a6a102442"
KEYS = {"symbols": "symbol", "industry_codes": "industry_code", "markets": "market"}
STREAM_OPTIONS = {
    "--batch",
    "--list",
    "--channel",
    "--symbols",
    "--industry-codes",
    "--markets",
    "--max-events",
    "--seconds",
    "--no-reconnect",
    "--dry-run",
}


@lru_cache(maxsize=1)
def catalog():
    raw = (
        (Path(__file__).resolve().parents[1] / "channels.json")
        .read_bytes()
        .replace(b"\r\n", b"\n")
    )
    if sha256(raw) != CHANNELS_SHA256:
        raise Failure("channel_index_changed")
    return decode(raw)


def listing(product):
    return {
        "ok": True,
        "channels": [
            {
                "channel": name,
                "product": rule["product"],
                "key": rule["key"],
                "guide": rule["guide"],
            }
            for name, rule in catalog()["channels"].items()
            if product is None or product == rule["product"]
        ],
    }


def valid_key(channel, value):
    """@source https://developers.hanaw.com/apis/domestic-stock/websocket/trades/krx
    @field body.subscribe.channel (string)
    @official 채널 식별자(고정값).
    @field body.subscribe.symbols (array[string])
    @official 종목코드 목록(단축코드, 6자리).
    @rule 종목 마스터의 시세용 코드를 쓴다. 종목의 상장 여부나 실시간 시세 권한은 별도다.
    """
    if not isinstance(value, str) or not 1 <= len(value) <= 18 or not value.isascii():
        return False
    if channel.startswith("domestic.stocks."):
        return bool(re.fullmatch("[A-Z0-9]{6}", value))
    if channel.startswith("domestic.indices."):
        return bool(re.fullmatch("[A-Z0-9]{3}", value))
    if channel.startswith("domestic.markets."):
        return value in ("KOSPI", "KOSDAQ")
    if channel.startswith("domestic.derivatives."):
        return bool(re.fullmatch("[A-Z0-9]{8}", value))
    if channel.startswith("overseas.stocks."):
        return value[:2] in catalog()["market_codes"] and bool(
            re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,15}", value[2:])
        )
    if channel == "overseas.fx.trades":
        return bool(re.fullmatch("[A-Z0-9]{1,16}", value))
    if channel.startswith("overseas.derivatives."):
        # @edge 원월물의 연도는 종목 마스터에서 두 자리로 내려올 수 있다.
        option = r" [CP][0-9]+(?:\.[0-9]+)?" if channel.endswith(".options") else ""
        return len(value) <= 15 and bool(
            re.fullmatch(r"[A-Z0-9]+[FGHJKMNQUVXZ][0-9]{1,2}" + option, value)
        )
    return False


def plan(rows, product=None):
    """@source https://developers.hanaw.com/apis/rate-limit
    @rule 채널과 종목 키가 모두 같으면 한 건이다. 상품별로 30건씩 두 연결에 배분한다.
    @edge 61번째 구독은 토큰 발급 전에 거절한다. 채널마다 메시지는 따로 보낸다.
    """
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_BATCH:
        raise Failure("invalid_batch")
    channels = catalog()["channels"]
    grouped = {p: {} for p in PRODUCTS}
    counts = {p: 0 for p in PRODUCTS}
    for i, row in enumerate(rows):
        if not isinstance(row, dict) or not isinstance(row.get("channel"), str):
            raise Failure("invalid_subscription", i)
        channel = row["channel"]
        if channel not in channels:
            raise Failure("channel_not_allowed", i)
        rule = channels[channel]
        p, key = rule["product"], rule["key"]
        if (product and product != p) or row.get("product", p) != p:
            raise Failure("product_mismatch", i)
        if (
            set(row) - {"channel", "product", key}
            or not isinstance(row.get(key), list)
            or not 1 <= len(row[key]) <= MAX_BATCH
        ):
            raise Failure("invalid_subscription", i)
        seen = grouped[p].setdefault(channel, {})
        for val in row[key]:
            if not valid_key(channel, val):
                raise Failure("invalid_subscription_key", i)
            if val not in seen:
                seen[val] = None
                counts[p] += 1
                if counts[p] > 60:
                    raise Failure("subscription_limit", i)
    links = []
    for p, groups in grouped.items():
        n = 0
        for channel, values in groups.items():
            key = channels[channel]["key"]
            for val in values:
                if n % 30 == 0:
                    links.append(
                        {
                            "product": p,
                            "connection": 1 + n // 30,
                            "count": 0,
                            "subscriptions": [],
                        }
                    )
                link = links[-1]
                subs = link["subscriptions"]
                if not subs or subs[-1]["channel"] != channel:
                    subs.append({"channel": channel, key: []})
                subs[-1][key].append(val)
                link["count"] += 1
                n += 1
    return {"ok": True, "count": sum(counts.values()), "connections": links}


def prepare(opts, read_input):
    product = opts.get("--product")
    if "--list" in opts:
        if set(opts) - {"--list", "--product"}:
            raise Failure("usage")
        return listing(product)
    for flag, limit in [("--seconds", 86400), ("--max-events", 1_000_000_000)]:
        if flag in opts and (
            not re.fullmatch("[1-9][0-9]{0,9}", opts[flag]) or int(opts[flag]) > limit
        ):
            raise Failure("usage")
    key_flags = {"--" + key.replace("_", "-"): key for key in KEYS}
    keys = opts.keys() & key_flags.keys()
    if "--batch" in opts:
        if keys or "--channel" in opts:
            raise Failure("usage")
        raw = read_input(opts["--batch"])
        if len(raw) > MAX_INPUT:
            raise Failure("input_too_large")
        rows = decode(raw)
    elif "--channel" in opts and len(keys) == 1:
        flag = keys.pop()
        rows = [{"channel": opts["--channel"], key_flags[flag]: opts[flag].split(",")}]
    else:
        raise Failure("usage")
    return plan(rows, product)
