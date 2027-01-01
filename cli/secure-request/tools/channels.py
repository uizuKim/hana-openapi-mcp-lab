"""Build the public quote allowlist from a local copy of the official reference."""

import argparse
import hashlib
import json
import re
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
API = "https://developers.hanaw.com/apis/"
# @edge 종목 구독 키가 없는 계정 전용 채널은 명시적으로 제외한다.
PRIVATE = {
    "domestic.stocks.orders",
    "overseas.stocks.orders",
    "domestic.derivatives.orders.day",
    "domestic.derivatives.orders.night",
    "overseas.derivatives.orders.fills",
    "overseas.derivatives.orders.updates",
    "overseas.derivatives.positions",
}
PRODUCTS = {
    "domestic-stock": "010",
    "domestic-market": "010",
    "overseas-stock": "010",
    "domestic-derivatives": "210",
    "overseas-derivatives": "220",
}
KEYS = {"symbols": "symbol", "industry_codes": "industry_code", "markets": "market"}


def market_codes(root):
    # @source https://developers.hanaw.com/apis/symbol-master
    with ZipFile(root / "ovrsstkmrktcode.cod.zip") as z:
        (name,) = z.namelist()
        if z.getinfo(name).file_size > 1_000_000:
            raise ValueError("market master size")
        rows = z.read(name).splitlines()
        codes = {
            r[offset : offset + 2].decode("ascii") for r in rows for offset in (0, 50)
        }
    if not codes or any(not re.fullmatch(r"[A-Z0-9]{2}", v) for v in codes):
        raise ValueError("invalid market code")
    return sorted(codes)


def build(root):
    index = (root / "llms.txt").read_text(encoding="utf8")
    files = sorted(
        set(
            re.findall(
                r"\(" + re.escape(API) + r"([a-z0-9-]+/websocket/[a-z0-9/-]+\.md)\)",
                index,
            )
        )
    )
    channels, seen, schemas = {}, set(), []
    for path in files:
        text = (root / "apis" / path).read_text(encoding="utf8")
        client = text.split("### subscribe", 1)[1].split("### unsubscribe", 1)[0]
        sub = json.loads(re.search(r"\x60{3}json\s*(.*?)\s*\x60{3}", client, re.S)[1])[
            "body"
        ]["subscribe"]
        name = sub["channel"]
        if name in seen or not re.fullmatch(r"[a-z0-9.-]+", name):
            raise ValueError("unexpected channel")
        seen.add(name)
        if name in PRIVATE:
            continue
        (key,) = set(sub) - {"channel"}
        frame = text.split("### message", 1)[1].split("### error", 1)[0]
        if not isinstance(sub[key], list) or f"| `{KEYS[key]}` | string |" not in frame:
            raise ValueError(f"subscription key mismatch: {name}")
        fields = sorted(
            set(re.findall(r"^\| `data\.([a-z0-9_]+)` \| string \|", frame, re.M))
        )
        if not fields or len(fields) != frame.count("| `data."):
            raise ValueError(f"market data schema changed: {name}")
        if fields not in schemas:
            schemas.append(fields)
        channels[name] = {
            "product": PRODUCTS[path.split("/")[0]],
            "key": key,
            "schema": schemas.index(fields),
            "guide": API + path[:-3],
        }
    if not seen.issuperset(PRIVATE) or len(channels) != 54:
        raise ValueError("review additions and exclusions before publishing")
    return {
        "channels": channels,
        "schemas": schemas,
        "market_codes": market_codes(root),
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument(
        "reference",
        type=Path,
        help="Directory with llms.txt, apis/ and ovrsstkmrktcode.cod.zip",
    )
    p.add_argument("--write", action="store_true")
    args = p.parse_args()
    doc = build(args.reference)
    raw = (
        json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode()
    path = ROOT / "channels.json"
    if args.write:
        path.write_bytes(raw)
    elif path.read_bytes().replace(b"\r\n", b"\n") != raw:
        raise SystemExit("channel index differs")
    print(
        len(doc["channels"]),
        "market channels,",
        len(doc["schemas"]),
        "schemas,",
        hashlib.sha256(raw).hexdigest(),
    )
