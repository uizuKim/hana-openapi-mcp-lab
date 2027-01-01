"""Quota, recovery and authentication tests with bounded in-memory market frames."""

import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))
import stream
from auth import Manager
from limits import Limits
from protocol import Failure
from stream import Disconnected, Feed, parse_frame, start
from subscriptions import catalog, plan, prepare
from test_python import ROOT, Memory, issue

NAME = "domestic.stocks.trades.krx"
SUB = {"channel": NAME, "symbols": ["005930"]}
ROW = {
    "type": "message",
    "channel": NAME,
    "symbol": "005930",
    "data": {"current_price": "070100", "change_rate": "-0.4200"},
}


class Fake:
    def __init__(self, replies):
        self.replies = list(replies)
        self.sent = []
        self.closed = False

    def send(self, msg):
        self.sent.append((time.monotonic(), json.loads(msg)))

    def poll(self, timeout):
        if not self.replies:
            time.sleep(timeout)
            return None
        x = self.replies.pop(0)
        if callable(x):
            return x(self, timeout)
        if x == "disconnect":
            raise Disconnected()
        return json.dumps(x)

    def close(self):
        self.closed = True


class Stream(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = Memory()
        self.limits = Limits(Path(tmp.name))
        self.serial = 0

        def post(*args):
            self.serial += 1
            return (200, issue(int(time.time()), self.serial))

        self.manager = Manager("one", self.vault, self.limits, post)
        self.manager.configure("fixture-key", "fixture-secret")
        self.managers = {
            "010": self.manager,
            "210": Manager("one", self.vault, self.limits, post, product="210"),
        }
        self.data = io.BytesIO()
        self.log = io.BytesIO()

    def execute(self, sockets, opts=None, subs=None):
        feed = Feed(
            {"--max-events": "1", "--seconds": "5", **(opts or {})}, self.data, self.log
        )
        pending = iter(sockets)
        with patch("stream.secrets.randbelow", return_value=0):
            result = start(
                feed,
                plan(subs or [SUB])["connections"],
                self.managers,
                lambda _: next(pending),
            )
        for buf in (self.data, self.log):
            for word in (b"fixture-", b"sample-value-", b"Bearer", b"omit-this"):
                self.assertNotIn(word, buf.getvalue())
        return (
            result,
            [json.loads(row) for row in self.data.getvalue().splitlines()],
            [json.loads(row) for row in self.log.getvalue().splitlines()],
        )

    def test_catalog_and_key_types(self):
        self.assertEqual(len(catalog()["channels"]), 54)
        self.assertEqual(
            prepare(
                {"--batch": "streams.example.json"}, lambda f: (ROOT / f).read_bytes()
            )["count"],
            5,
        )
        rows = [
            dict(SUB, symbols=["005930", "0000D0"]),
            SUB,
            {"channel": "overseas.stocks.trades", "symbols": ["NSAAPL", "YSBRK.B"]},
            {"channel": "domestic.indices.trades", "industry_codes": ["001"]},
            {
                "channel": "domestic.markets.program-trades",
                "markets": ["KOSPI", "KOSDAQ"],
            },
            {
                "channel": "overseas.derivatives.trades.options",
                "symbols": ["ESZ6 C7875"],
            },
        ]
        self.assertEqual(plan(rows)["count"], 8)
        for row in (
            dict(SUB, account_number="a"),
            dict(SUB, product="220"),
            dict(SUB, symbols=[5930]),
            dict(SUB, symbols=["00000"]),
            dict(SUB, channel="domestic.stocks.orders"),
            dict(SUB, channel="overseas.stocks.trades", symbols=["AAPL"]),
        ):
            with self.assertRaises(Failure):
                plan([row])

    def test_split_and_limit(self):
        for n in (30, 31, 60, 61):
            sub = dict(SUB, symbols=[str(i).zfill(6) for i in range(n)])
            if n > 60:
                with self.assertRaisesRegex(Failure, "subscription_limit"):
                    plan([sub])
            else:
                result = plan([sub, sub])
                self.assertEqual(result["count"], n)
                self.assertEqual(len(result["connections"]), (n + 29) // 30)

    def test_hidden_fields_and_partial_product(self):
        other = {
            "channel": "domestic.derivatives.trades.index-futures.day",
            "symbols": ["A016C000"],
        }
        ws = Fake(
            [
                dict(ROW, symbol="000660"),
                dict(ROW, channel="domestic.stocks.orders"),
                {"type": "future"},
                dict(
                    ROW,
                    header={"authorization": "omit-this"},
                    data=dict(ROW["data"], account_number="omit-this"),
                ),
            ]
        )
        code, rows, events = self.execute([ws], subs=[SUB, other])
        self.assertEqual(code, 1)
        self.assertEqual(rows[0]["data"], ROW["data"])
        self.assertEqual(events[0]["error"], "product_not_configured")
        self.assertEqual(events[0]["attempts"], 0)
        self.assertEqual(
            ws.sent[0][1],
            {
                "header": {
                    "authorization": "Bearer " + issue(1800000000, 1)["access_token"]
                },
                "body": {"subscribe": SUB},
            },
        )
        self.assertTrue(ws.closed)
        self.assertEqual(events[-1]["messages"], 1)

    def test_block_sensitive_or_malformed(self):
        session = self.manager.session()
        for x in [
            b"binary",
            "{",
            "[]",
            json.dumps(dict(ROW, data={"current_price": 123})),
            json.dumps(dict(ROW, data={"current_price": "sample-value-1"})),
        ]:
            with self.assertRaises(Failure):
                parse_frame(x, {NAME: {"005930"}}, session)
        for value in ["EGW00311", "EWS10003", "ESW10003", "EWS10005", "10011", 10011, "omit-this"]:
            with self.assertRaises(Failure) as ctx:
                parse_frame(
                    json.dumps({"type": "error", "error": {"code": value}}), {}, session
                )
            expected = "stream_rejected" if value == "omit-this" else str(value)
            self.assertEqual(ctx.exception.code, expected)

    def check_terminal_error(self, received, expected):
        frame = {"type": "error", "error": {"code": received, "message": "omit-this"}}
        first, unused = Fake([frame]), Fake([ROW])
        code, rows, events = self.execute([first, unused])
        self.assertEqual((code, rows, unused.sent), (1, [], []))
        self.assertTrue(first.closed)
        self.assertEqual([e["error"] for e in events if "error" in e], [expected])
        self.assertNotIn("reconnecting", [e.get("event") for e in events])

    def test_channel_rejection_is_terminal(self):
        self.check_terminal_error("EWS10005", "EWS10005")

    def test_unknown_error_is_redacted(self):
        self.check_terminal_error("omit-this", "stream_rejected")

    def test_restore_and_report_gap(self):
        first, second = Fake([ROW, "disconnect"]), Fake([ROW])
        code, rows, events = self.execute([first, second], {"--max-events": "2"})
        self.assertEqual(code, 0)
        self.assertEqual([r["generation"] for r in rows], [1, 2])
        self.assertEqual(first.sent[0][1], second.sent[0][1])
        self.assertEqual(self.serial, 1)
        resumed = next(e for e in events if e["event"] == "resumed")
        self.assertLessEqual(
            resumed["last_received_at_ms"], resumed["disconnected_at_ms"]
        )
        self.assertEqual(resumed["at_ms"], rows[-1]["received_at_ms"])

    def test_rotation_without_losing_subscription(self):
        def rotate(sock, timeout):
            self.manager.session(force=True)

        def await_update(sock, timeout):
            if len(sock.sent) == 2:
                return json.dumps(ROW)
            sock.replies.append(await_update)
            time.sleep(timeout)

        ws = Fake([rotate, await_update])
        with patch.object(stream, "CHECK_TOKEN", 0.1):
            code, rows, events = self.execute([ws])
        self.assertEqual(code, 0)
        self.assertEqual(
            ws.sent[-1][1],
            {
                "header": {
                    "authorization": "Bearer " + issue(1800000000, 2)["access_token"]
                },
                "body": {},
            },
        )
        self.assertGreaterEqual(ws.sent[-1][0] - ws.sent[0][0], 0.5)
        self.assertEqual(rows[0]["generation"], 1)
        self.assertIn("token_updated", [e["event"] for e in events])

    def test_reject_twice(self):
        err = {"type": "error", "error": {"code": "EGW00121", "message": "omit-this"}}
        first, second = Fake([err]), Fake([err])
        code, _, events = self.execute([first, second])
        self.assertEqual(self.serial, 2)
        self.assertEqual(code, 1)
        self.assertEqual(events[-2]["error"], "token_rejected")
        self.assertNotEqual(first.sent[0][1], second.sent[0][1])
        self.assertEqual(self.manager.status()["token"], "missing")

    def test_no_retry_and_no_ack(self):
        code, rows, events = self.execute(
            [Fake(["disconnect"])], {"--no-reconnect": True}
        )
        self.assertEqual(code, 1)
        self.assertEqual(rows, [])
        self.assertNotIn("first_message", [e["event"] for e in events])
        self.assertNotIn("reconnecting", [e["event"] for e in events])

    def test_no_reissue_when_occupied(self):
        locks = self.limits.streams(self.manager.stream_key(), 2)
        try:
            code, rows, events = self.execute([])
            self.assertEqual(
                (code, len(rows), events[0]["error"], self.serial),
                (1, 0, "connection_limit", 0),
            )
        finally:
            for lock in locks:
                lock.close()


if __name__ == "__main__":
    unittest.main()
