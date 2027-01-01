"""Read fixed-width master records without decoding across a field boundary."""

import io
import json
import re
import stat
import unicodedata
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = json.loads((ROOT / "sources.json").read_text("utf8"))
FILES = {n: k for k, group in SOURCES.items() for n in group}
ALIASES = json.loads((ROOT / "aliases.json").read_text("utf8"))
ASSETS = (set(SOURCES) - {"market"}) | {"fx"}
MAX_ZIP = 8 * 1024 * 1024
MAX_TEXT = 40 * 1024 * 1024
INDEX_VENUES = {"kspicode": "KOSPI", "ksdicode": "KOSDAQ", "krxicode": "KRX"}
PRIORITY = {
    "kr-stock": 0,
    "global-stock": 1,
    "kr-etf": 2,
    "kr-index": 3,
    "fx": 4,
    "global-future": 5,
    "kr-future": 6,
    "kr-option": 7,
    "indicator": 8,
}


class Problem(Exception):
    def __init__(self, code, source=None):
        super().__init__(code)
        self.code, self.source = code, source


def lines(source, raw):
    """@rule ZIP 파일 안의 예상한 단일 파일만 메모리에서 읽는다. 파일을 풀어 쓰지 않는다."""
    if source not in FILES or not 0 < len(raw) <= MAX_ZIP:
        raise Problem("invalid_archive", source)
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if len(z.infolist()) != 1:
                raise Problem("invalid_archive", source)
            item = z.infolist()[0]
            if (
                item.filename != source + ".cod"
                or item.flag_bits & 1
                or stat.S_ISLNK(item.external_attr >> 16)
                or item.compress_type not in (0, 8)
                or not 0 < item.file_size <= MAX_TEXT
            ):
                raise Problem("invalid_archive", source)
            with z.open(item) as f:
                text = f.read(MAX_TEXT + 1)
            if len(text) != item.file_size:
                raise Problem("invalid_archive", source)
    except (
        ValueError,
        RuntimeError,
        EOFError,
        OSError,
        zipfile.BadZipFile,
        zlib.error,
    ):
        raise Problem("invalid_archive", source) from None
    records = [
        v.removesuffix(b"\r") for v in text.split(b"\n") if v not in (b"", b"\r")
    ]
    if not records or len(records) > 200000:
        raise Problem("invalid_archive", source)
    return records


def field(line, start, end, optional=False):
    if len(line) < end:
        raise Problem("invalid_record")
    try:
        value = line[start:end].strip(b" ").decode("cp949").strip()
    except UnicodeError:
        raise Problem("invalid_record") from None
    if (not value and not optional) or any(
        unicodedata.category(c) in ("Cc", "Cf") for c in value
    ):
        raise Problem("invalid_record")
    return value


def records(source, raw):
    """@source https://developers.hanaw.com/apis/symbol-master
    @field quote_symbol (string)
    @official 단축코드
    @field order_symbol (string)
    @official 표준종목코드
    @rule CP949 원본에서 바이트 단위로 필드를 자른 뒤 디코딩한다. 선행 0을 보존한다.
    """
    kind = FILES[source]
    for line in lines(source, raw):
        market = "KRX"
        asset = kind
        order = english = stream = None
        if kind == "market":
            yield ("market", field(line, 0, 2), field(line, 2, 50))
            continue
        if kind == "kr-stock":
            order, code, name = (
                field(line, 0, 12),
                field(line, 12, 18),
                field(line, 18, 58),
            )
            if source == "nxtcode":
                market = "NXT"
            stream = code
        elif kind == "kr-etf":
            code, name = field(line, 0, 6), field(line, 7, 47)
            stream = code
        elif kind == "kr-index":
            market = INDEX_VENUES[source]
            code, name = field(line, 0, 3), field(line, 3, 43)
            stream = code
        elif kind in ("kr-future", "kr-option"):
            code, order, name = (
                field(line, 0, 8),
                field(line, 8, 20),
                field(line, 20, 60 if source == "cfutcode" else 50),
            )
            if source not in ("vfutcode", "xfutcode"):
                stream = code
        elif kind == "global-stock":
            code, market = field(line, 0, 16), field(line, 16, 18)
            name, english = field(line, 18, 82), field(line, 82, 146, True) or None
            stream = market + code
        elif kind == "global-future":
            # @edge 만기 연도 자릿수를 임의로 줄이지 않고 두 필드를 각각 읽는다.
            order, code = field(line, 0, 15), field(line, 15, 30)
            market, english, name = (
                field(line, 169, 179),
                field(line, 30, 80),
                field(line, 534, 634),
            )
            stream = code
        else:
            code, name, english = (
                field(line, 2, 18),
                field(line, 18, 66),
                field(line, 66, 114, True) or None,
            )
            # @rule 환율은 환율 심볼로 구분하고 나머지 참고 시세는 지표로 둔다.
            if line[:2] == b"51" and re.fullmatch("[A-Z0-9]{1,16}", code):
                asset, market, stream = "fx", "FX", code
            else:
                market = "INDICATOR"
        expected = {
            "kr-stock": 6,
            "kr-etf": 6,
            "kr-index": 3,
            "kr-future": 8,
            "kr-option": 8,
        }.get(kind)
        if expected and (len(code) != expected or not re.fullmatch("[A-Z0-9]+", code)):
            raise Problem("invalid_record", source)
        if (
            not code.isascii()
            or not re.fullmatch("[A-Z0-9]+", market)
            or (order and not order.isascii())
        ):
            raise Problem("invalid_record", source)
        yield {
            "asset": asset,
            "market_code": market,
            "quote_symbol": code,
            "order_symbol": order,
            "name": name,
            "name_en": english,
            "stream_key": stream,
        }


def merge(inputs):
    """@rule 국내주식은 단축코드로, 국내파생은 표준코드로 합친다. 해외주식은 시장을 구분한다."""
    markets = {}
    rows = {}
    ranks = {}
    for source, raw in sorted(inputs):
        for record in records(source, raw):
            if isinstance(record, tuple):
                _, m, name = record
                markets[m] = name
                continue
            row = record
            asset = row["asset"]
            market = row["market_code"]
            code = row["quote_symbol"]
            rank = 0
            if asset in ("kr-stock", "kr-etf"):
                identity = ("equity", "", code)
                rank = {"stkcode": 0, "nxtcode": 1, "etfcode": 2}[source]
            elif asset in ("kr-future", "kr-option"):
                identity = (asset, market, row["order_symbol"])
                rank = int(source.startswith(("ex", "erx")))
            else:
                identity = (asset, market, code)
            prev = rows.get(identity)
            if prev and (
                prev["quote_symbol"] != code
                or (
                    prev["order_symbol"]
                    and row["order_symbol"]
                    and prev["order_symbol"] != row["order_symbol"]
                )
            ):
                raise Problem("conflicting_symbols", source)
            if prev and rank >= ranks[identity]:
                row = prev.copy()
            else:
                ranks[identity] = rank
            venues = set(prev["venues"]) if prev else set()
            venues.add(market)
            row["venues"] = sorted(venues)
            if asset == "kr-etf" or (prev and prev["asset"] == "kr-etf"):
                row["asset"] = "kr-etf"
            rows[identity] = row
    for key in sorted(rows):
        row = rows[key]
        m = row["market_code"]
        row["market_name"] = markets.get(m, m) if row["asset"] == "global-stock" else m
        row["product"] = (
            "210"
            if row["asset"] in ("kr-future", "kr-option")
            else "220"
            if row["asset"] == "global-future"
            else "010"
        )
        yield row
