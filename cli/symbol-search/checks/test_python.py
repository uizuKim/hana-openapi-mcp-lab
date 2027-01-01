"""Local ZIP fixtures, simulated clock and an in-memory remote. No live endpoints."""

import contextlib
import io
import sys
import tempfile
import threading
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))

from cache import DAY, connect, fingerprint, identical, refresh, status
from trading_openapi_symbol import args, fit, preview_line
from instruments import FILES, Problem, records
from search import distance, normalize, search

T0 = 1_800_000_000


def row(n, *fields):
    result = bytearray(b" " * n)
    for offset, value in fields:
        raw = value.encode("cp949")
        result[offset : offset + len(raw)] = raw
    return bytes(result) + b"\r\n"


def archive(name, text):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        out.writestr(
            zipfile.ZipInfo(name + ".cod"), text, compress_type=zipfile.ZIP_DEFLATED
        )
    return buf.getvalue()


def stock(code, name):
    return row(58, (0, "KR7" + code + "001"), (12, code), (18, name))


def sample(source):
    shares = [
        ("005930", "삼성전자"),
        ("005935", "삼성전자우"),
        ("009150", "삼성전기"),
        ("009155", "삼성전기우"),
        ("000660", "SK하이닉스"),
        ("035420", "NAVER"),
        ("0000D0", "예시 지수 ETF"),
    ]
    asset = FILES[source]
    if asset == "kr-stock":
        text = b"".join(
            stock(*s) for s in (shares if source == "stkcode" else shares[:1])
        )
    elif asset == "kr-etf":
        text = row(49, (0, "0000D0="), (7, "예시 지수 ETF"))
    elif asset == "kr-index":
        code = {"krxicode": "601", "kspicode": "001", "ksdicode": "201"}[source]
        text = row(43, (0, code), (3, "예시 업종"))
    elif asset in ("kr-future", "kr-option"):
        if asset == "kr-option":
            text = row(50, (0, "B016C520KR4B016C5200"), (20, "예시 콜옵션"))
        else:
            text = row(60, (0, "A016C000KR4A016C0004"), (20, "예시 선물"))
    elif asset == "global-stock":
        text = b"".join(
            row(146, (0, t), (16, m), (18, k), (82, e))
            for t, m, k, e in [
                ("AAPL", "NS", "애플", "APPLE INC"),
                ("NVDA", "NS", "엔비디아", "NVIDIA CORP"),
                ("BRK.B", "YS", "버크셔 B", "BERKSHIRE"),
                ("1234", "TS", "동일 코드 도쿄", "TOKYO"),
                ("1234", "HS", "동일 코드 홍콩", "HONG KONG"),
            ]
        )
    elif asset == "market":
        text = row(100, (0, "NS나스닥")) + row(100, (0, "YS뉴욕"))
    elif asset == "global-future":
        text = row(
            634,
            (0, "ESH27"),
            (15, "ESH7"),
            (30, "E-mini S&P 500(27-03/USD)"),
            (169, "CME"),
            (534, "미니 S&P 500"),
        )
    else:
        text = row(125, (0, "51USDKRWSMBS"), (18, "원/달러"), (66, "USD")) + row(
            125, (0, "01DJI@DJI"), (18, "다우지수")
        )
    return archive(source, text)


class Fixture:
    def __init__(self):
        self.data = {name: sample(name) for name in FILES}
        self.tags = {n: "v1" for n in self.data}
        self.calls = []
        self.fail = None
        self.lock = threading.Lock()

    def request(self, source, method):
        with self.lock:
            self.calls.append((source, method))
            if source == self.fail:
                raise Problem("master_unavailable", source)
            raw = self.data[source]
            return (
                self.tags[source],
                "old",
                len(raw),
            ), raw if method == "GET" else raw[:30] if method == "RANGE" else None


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.db = connect(self.home)
        self.addCleanup(self.db.close)
        self.remote = Fixture()
        self.now = T0
        self.initial = self.sync()
        self.remote.calls.clear()

    def sync(self):
        return refresh(self.db, False, self.remote, lambda: self.now)

    def test_cooldown_and_head(self):
        self.assertEqual(self.initial["downloads"], 35)
        self.now += DAY - 1
        self.assertEqual(self.sync()["head_requests"], 0)
        self.assertFalse(self.remote.calls)
        self.now += 1
        info = self.sync()
        self.assertEqual(info["downloads"], 0)
        self.assertEqual(info["head_requests"], 35)
        self.assertEqual(info["indexed_at"], T0)
        self.assertTrue(all(m == "HEAD" for _, m in self.remote.calls))
        self.sync()
        self.assertEqual(len(self.remote.calls), 35)

    def test_metadata_only(self):
        self.remote.tags["stkcode"] = "other-mirror"
        self.now += DAY
        result = self.sync()
        self.assertEqual(result["header_probes"], 1)
        self.assertFalse(result["downloads"])
        self.assertTrue(identical(("", "same", 300), ("", "same", 300)))
        self.assertFalse(identical(("v", "old", 300), ("v", "old", 301)))

    def test_change_one(self):
        self.remote.data["etfcode"] = archive(
            "etfcode", row(49, (0, "123456="), (7, "신규 펀드"))
        )
        self.remote.tags["etfcode"] = "v2"
        self.now += DAY
        r = self.sync()
        self.assertEqual(
            (r["head_requests"], r["header_probes"], r["downloads"]), (35, 1, 1)
        )
        self.assertEqual([n for n, m in self.remote.calls if m == "GET"], ["etfcode"])
        self.assertEqual(search(self.db, "신규펀드")[0]["quote_symbol"], "123456")
        self.assertEqual(self.sync()["downloads"], 0)

    def test_recovery_preserves_snapshot(self):
        self.remote.tags["etfcode"] = "changed"
        self.remote.data["etfcode"] = archive(
            "etfcode", row(49, (0, "000001="), (7, "신규펀드"))
        )
        self.remote.fail = "zoptcode"
        self.now += DAY
        info = self.sync()
        self.assertTrue(info["stale"])
        self.assertEqual(info["warning"], "master_unavailable")
        self.assertFalse(search(self.db, "신규펀드", exact=True))
        self.remote.fail = None
        self.assertEqual(self.sync()["downloads"], 0)
        self.assertEqual(search(self.db, "신규펀드")[0]["quote_symbol"], "000001")
        self.assertEqual(sum(m == "GET" for _, m in self.remote.calls), 1)

    def test_interrupted_first_load(self):
        self.remote.fail = "zoptcode"
        with contextlib.closing(connect(self.home / "partial")) as db:
            with self.assertRaisesRegex(Problem, "master_unavailable"):
                refresh(db, False, self.remote, lambda: T0)
            self.assertIsNone(status(db, T0))
            self.remote.fail = None
            self.assertEqual(
                refresh(db, False, self.remote, lambda: T0)["downloads"], 1
            )

    def test_invalid_zip_and_record(self):
        for raw in (
            b"bad",
            archive("../stkcode", stock("005930", "예시")),
            archive("stkcode", b"x"),
            archive("stkcode", stock("005930", "예\x1b시")),
        ):
            with self.assertRaises(Problem):
                list(records("stkcode", raw))
        with self.assertRaises(Problem):
            fingerprint(b"invalid", "stkcode")

    def test_offline_and_clock(self):
        self.assertTrue(refresh(self.db, True, self.remote, lambda: T0 + DAY)["stale"])
        self.now = T0 - 1
        self.assertEqual(self.sync()["warning"], "clock_changed")
        self.assertFalse(self.remote.calls)
        with self.assertRaisesRegex(Problem, "cache_missing"):
            connect(self.home / "empty", True)

    def test_shared_refresh(self):
        def refresh_same(_):
            with contextlib.closing(connect(self.home)) as db:
                return refresh(db, False, self.remote, lambda: T0 + DAY)[
                    "head_requests"
                ]

        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sorted(pool.map(refresh_same, range(4))), [0, 0, 0, 35])

    def test_query_ranking(self):
        for query, symbol in (
            ("ㅅㅅㅈㅈ", "005930"),
            ("삼성전쟈", "005930"),
            ("삼성잔자", "005930"),
            ("삼전", "005930"),
            ("네이버", "035420"),
            ("ㅎㅇㄴㅅ", "000660"),
            ("ＳＫ 하이닉스", "000660"),
            ("nvida", "NVDA"),
            ("엔비디야", "NVDA"),
            ("에플", "AAPL"),
            ("APPLE INC", "AAPL"),
            ("NSAAPL", "AAPL"),
            ("BRK.B", "BRK.B"),
            ("ESH27", "ESH7"),
            ("원달러", "USDKRWSMBS"),
        ):
            with self.subTest(query=query):
                result = search(self.db, query)
                self.assertLessEqual(len(result), 4)
                self.assertEqual(result[0]["quote_symbol"], symbol)
        self.assertEqual(normalize("Ａa. １"), "AA1")
        self.assertEqual(distance("AB", "BA"), 1)
        self.assertFalse(search(self.db, "삼성전쟈", exact=True))
        self.assertEqual(len(search(self.db, "삼성전쟈")), 4)

    def test_market_and_product(self):
        self.assertEqual(
            search(self.db, "005930", exact=True)[0]["venues"], ["KRX", "NXT"]
        )
        self.assertEqual(search(self.db, "0000D0", exact=True)[0]["asset"], "kr-etf")
        self.assertEqual(len(search(self.db, "1234", exact=True)), 2)
        self.assertEqual(search(self.db, "1234", market="TS")[0]["market_code"], "TS")
        self.assertEqual(search(self.db, "ESH7")[0]["order_symbol"], "ESH27")
        self.assertEqual(
            search(self.db, "미니", asset="global-future")[0]["product"], "220"
        )
        self.assertEqual(search(self.db, "애플")[0]["stream_key"], "NSAAPL")
        self.assertEqual(search(self.db, "001", market="KOSPI")[0]["stream_key"], "001")

    def test_preview_width(self):
        row = search(self.db, "삼성전쟈")[0]
        normal = preview_line(1, row, 78)
        self.assertTrue(normal.endswith("유사"))
        self.assertIn(row["order_symbol"], normal)
        long = dict(row, name="장기채권 상장지수펀드 " * 7)
        compact = preview_line(1, long, 42)
        self.assertIn("…", compact)
        self.assertIn("KRX/NXT 005930", compact)
        self.assertNotIn("주문", compact)
        for width in range(1, 141):
            line = preview_line(1, long, width)
            self.assertEqual(fit(line, width), line)
            self.assertEqual("005930" in line, width >= 6)

    def test_options(self):
        for argv in [
            ["update", "--force"],
            ["preview", "--limit", "5"],
            ["search", "--market", "NS"],
            ["search", "a", "--limit", "0"],
            ["status", "--asset", "fx"],
            ["search", "a", "--market", "?"],
        ]:
            with self.assertRaises(Problem):
                args(argv)
        with self.assertRaises(Problem):
            search(self.db, "#")
        with self.assertRaises(Problem):
            search(self.db, "A" * 65)


if __name__ == "__main__":
    unittest.main()
