"""Offline checks. All credentials, clocks and HTTP replies are fixtures."""

import errno
import json
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
import trading_openapi_secure
from auth import KST, Manager, account_status, preflight, state, token_info
from client import execute, request, schedule
from limits import Limits, ticks
from preferences import Store
from protocol import TOKEN_PATH, Failure, headers, parse_jobs, sha256, signature

QUOTE = "/v1/domestic/stocks/quotes/full"
VECTOR = json.loads((ROOT / "checks/signature.json").read_text("utf-8"))
BODY = (ROOT / "example.json").read_bytes()
ORDER = parse_jobs(VECTOR["body"].encode(), VECTOR["path"])[0]
READ = parse_jobs(BODY, QUOTE)[0]
MIXED = parse_jobs((ROOT / "mixed.example.json").read_bytes())


class Memory:
    def __init__(self):
        self.values = {}

    def read(self, name):
        return self.values.get(name)

    def write(self, name, value):
        self.values[name] = value

    def delete(self, name):
        self.values.pop(name, None)


def issue(now, serial=1):
    return {
        "access_token": "sample-value-" + str(serial),
        "scope": "login",
        "token_type": "Bearer",
        "expires_date": datetime.fromtimestamp(now + 86400, KST).strftime(
            "%Y-%m-%d %H:%M:%S"
        ),
        "expires_in": 86400,
    }


class Checks(unittest.TestCase):
    def setUp(self):
        dir_ = tempfile.TemporaryDirectory()
        self.addCleanup(dir_.cleanup)
        self.now = 1800000000
        self.vault = Memory()
        self.times = []
        self.calls = []
        self.replies = []
        self.issued = 0
        self.limits = Limits(Path(dir_.name))
        self.manager = self.profile("one")

    def profile(self, name):
        manager = Manager(name, self.vault, self.limits, self.post, lambda: self.now)
        manager.configure("fixture-key", "fixture+secret/&")
        return manager

    def post(self, path, values, body):
        self.times.append(ticks())
        if path == TOKEN_PATH:
            self.assertEqual(
                values, {"Content-Type": "application/x-www-form-urlencoded"}
            )
            self.assertEqual(
                parse_qs(body.decode()),
                {
                    "client_id": ["fixture-key"],
                    "client_secret": ["fixture+secret/&"],
                    "grant_type": ["client_credentials"],
                    "scope": ["login"],
                },
            )
            self.issued += 1
            return 200, issue(self.now, self.issued)
        self.calls.append((path, values, body))
        self.assertEqual(
            values["x-signature"],
            signature(
                "fixture+secret/&", path, body, values["x-timestamp"], values["x-nonce"]
            ),
        )
        if self.replies:
            return self.replies.pop(0)
        return 200, {
            "code": "MC0000",
            "request_id": "r1",
            "result": {"price": 10},
            "secret": "omit",
            "echo": [
                values["Authorization"],
                values["x-signature"],
                {"client_id": "omit"},
            ],
        }

    def test_official_signature(self):
        v = VECTOR
        self.assertEqual(v["sha256"], sha256(ORDER.payload))
        self.assertEqual(
            v["signature"],
            signature(
                v["example_key"], ORDER.path, ORDER.payload, v["timestamp"], v["nonce"]
            ),
        )
        session = self.manager.session()
        self.assertIn("x-signature", headers(session, ORDER, "required"))
        self.assertNotIn("x-signature", headers(session, READ, "required"))
        self.assertIn("x-signature", headers(session, READ, "all"))

    def test_original_bytes(self):
        raw = b'{ "symbol" : "005930", "exchange":"KRX" }'
        batch = b'[{"body" : ' + raw + b', "url":"' + QUOTE.encode() + b'"}]'
        job = parse_jobs(batch)[0]
        self.assertEqual(job.payload, raw)
        row = request(self.manager, job, "all")
        self.assertTrue(row["ok"])
        self.assertEqual(self.calls[0][2], raw)
        for word in (
            "fixture-key",
            "fixture+secret",
            "sample-value",
            "omit",
            self.calls[0][1]["x-signature"],
        ):
            self.assertNotIn(word, json.dumps(row))

    def test_kst_expiry_at_midnight(self):
        for stamp, midnight in (
            ("2024-02-29 00:00:00", 1709132400),
            ("2024-03-01 00:00:00", 1709218800),
            ("2027-01-01 00:00:00", 1798729200),
        ):
            start = midnight - 3600
            reply = dict(issue(start), expires_date=stamp, expires_in=7200)
            token = token_info(reply, start, start)
            self.assertEqual(token["expires_at"], midnight)
            self.assertEqual(state(token, midnight - 601), "valid")
            self.assertEqual(state(token, midnight - 600), "renew_due")
            self.assertEqual(state(token, midnight), "expired")
            reply["expires_in"] = 1200
            self.assertEqual(token_info(reply, start, start)["expires_at"], start + 1200)
        for stamp in ("2023-02-29 00:00:00", "2024-03-01 24:00:00", "2024-02-29 23:59:60"):
            with self.assertRaises(Failure):
                token_info(dict(issue(1709132400), expires_date=stamp), 1709132400, 1709132400)

    def test_time_and_cache(self):
        n = self.now
        payload = issue(n)
        payload["expires_in"] = 7200
        t = token_info(payload, n, n)
        self.assertEqual(t["expires_at"], n + 7200)
        self.assertEqual(
            [state(t, n + i) for i in [-1, 6599, 6600, 7200]],
            ["clock_changed", "valid", "renew_due", "expired"],
        )
        self.assertEqual(self.manager.status()["token"], "missing")
        self.assertTrue(self.manager.token()["issued"])
        self.now += 85800
        self.assertEqual(self.manager.status()["token"], "renew_due")
        self.assertTrue(self.manager.token()["issued"])
        self.now += 86401
        self.assertEqual(self.manager.status()["token"], "expired")
        self.assertTrue(self.manager.token()["issued"])
        self.assertFalse(self.manager.token()["issued"])
        self.assertTrue(self.manager.token(True)["issued"])
        self.assertEqual(self.issued, 4)
        self.manager.forget()
        self.assertFalse(self.vault.values)

    def test_invalid_token_metadata(self):
        for k, v in [
            ("token_type", "Basic"),
            ("scope", "other"),
            ("access_token", "a\nb"),
            ("expires_date", "invalid"),
            ("expires_in", 600),
            ("expires_in", True),
            ("expires_in", 86401),
        ]:
            with self.assertRaises(Failure):
                token_info(dict(issue(self.now), **{k: v}), self.now, self.now)

    def test_shared_refresh(self):
        alias = self.profile("two")
        with ThreadPoolExecutor(8) as pool:
            issued = list(
                pool.map(
                    lambda i: (self.manager, alias)[i % 2].token()["issued"], range(18)
                )
            )
        self.assertEqual(sum(issued), 1)
        old = self.manager.session()["access_token"]
        self.assertTrue(alias.token(True)["issued"])
        self.manager.session(rejected=old, invalidate=True)
        self.assertFalse(self.manager.token()["issued"])
        self.assertEqual(self.issued, 2)

    def test_refresh_then_one_read(self):
        self.replies = [(401, {"code": "EGW00121"})]
        row = request(self.manager, READ, "all")
        self.assertTrue(row["ok"])
        self.assertEqual((row["attempts"], self.issued), (2, 2))
        self.assertNotEqual(self.calls[0][1]["x-nonce"], self.calls[1][1]["x-nonce"])
        self.replies = [(401, {"code": "EGW00121"})] * 2
        row = request(self.manager, READ, "all")
        self.assertEqual((row["attempts"], row["error"]), (2, "token_rejected"))
        next_row = request(self.manager, READ, "all")
        self.assertEqual(
            (next_row["attempts"], next_row["error"]), (0, "token_rejected")
        )

    def test_confirmation_keeps_order_numbers(self):
        numbers = ("71500", "71.5000", "100.000000000000000001", "1.2340e-04")
        bodies = [
            VECTOR["body"][:-1].replace("71500", n) + ',"account_password":"hidden-test"}'
            for n in numbers
        ]
        batch = "[" + ",".join(
            '{"url":"' + VECTOR["path"] + '","body":' + b + "}" for b in bodies
        ) + "]"
        for jobs in (
            [parse_jobs(b.encode(), VECTOR["path"])[0] for b in bodies],
            parse_jobs(batch.encode(), None),
        ):
            for job, body, number in zip(jobs, bodies, numbers, strict=True):
                text = trading_openapi_secure.confirmation_body(job)
                self.assertEqual(job.payload, body.encode())
                self.assertIn('"price": ' + number + ",", text)
                self.assertIn('"quantity": 10', text)
                self.assertNotIn("hidden-test", text)
                self.assertNotIn("account_password", text)

    def test_never_replay_order(self):
        self.replies = [(401, {"code": "EGW00121"})]
        row = request(self.manager, ORDER, "required")
        self.assertEqual(
            (row["error"], len(self.calls), self.issued), ("token_rejected", 1, 1)
        )
        self.assertEqual(self.manager.status()["token"], "missing")

    def test_key_rotation_before_order_send(self):
        # A session can be ready while its request waits for an available slot.
        stale = self.manager.session()
        other = Manager("one", self.vault, self.limits, self.post, lambda: self.now)
        other.configure("changed-key", "fixture+secret/&", replace=True)
        base = "/v1/domestic/stocks/orders/123456/"
        replace = parse_jobs(
            b'{"symbol":"KR7000000000","exchange":"KRX","order_type":"LIMIT",'
            b'"replace_type":"ALL","price":71000}',
            base + "replace",
        )[0]
        cancel = parse_jobs(
            b'{"symbol":"KR7000000000","exchange":"KRX","cancel_type":"ALL"}',
            base + "cancel",
        )[0]
        with patch.object(self.manager, "session", return_value=stale):
            for job in (ORDER, replace, cancel):
                row = request(self.manager, job, "required")
                self.assertEqual((row["error"], row["attempts"]), ("profile_changed", 0))
        self.assertEqual(self.calls, [])

    def test_same_key_reenrollment_requires_fresh_session(self):
        self.manager.session()
        other = Manager("one", self.vault, self.limits, self.post, lambda: self.now)
        other.forget()
        other.configure("fixture-key", "fixture+secret/&")
        row = request(self.manager, ORDER, "required")
        self.assertEqual((row["error"], self.calls), ("profile_changed", []))
        self.assertTrue(request(other, ORDER, "required")["ok"])
        self.assertEqual(len(self.calls), 1)

    def test_no_retry_other_errors(self):
        for status, code in [
            (401, "EGW00202"),
            (401, "EGW00305"),
            (429, "EGW00200"),
            (502, "bad"),
            (504, "timeout"),
        ]:
            self.replies = [(status, {"code": code, "message": "do not echo"})]
            row = request(self.manager, READ, "all")
            self.assertEqual(
                (row["attempts"], row["http_status"], row["data"]), (1, status, None)
            )
            self.assertNotIn("do not echo", json.dumps(row))
        self.assertEqual(self.issued, 1)

    def test_bad_grant_stops_burst(self):
        count = []

        def failed(*args):
            count.append(1)
            return 400, {"code": "EGW00103"}

        self.manager.post = failed
        rows = list(
            execute([READ] * 12, lambda j: request(self.manager, j, "all"), 6, False)
        )
        self.assertTrue(
            all(r["attempts"] == 0 and r["error"] == "issuance_failed" for r in rows)
        )
        self.assertEqual(len(count), 1)

    def test_partial_batch_output(self):
        self.replies = [(429, {"code": "EGW00200"}), (200, {"code": "MC0000"})]
        chunks = []
        with (
            patch.object(trading_openapi_secure, "Manager", return_value=self.manager),
            patch.object(trading_openapi_secure, "Limits"),
            patch.object(trading_openapi_secure, "Https"),
            patch.object(trading_openapi_secure, "output", side_effect=chunks.append),
        ):
            status = trading_openapi_secure.main(
                ["--no-config", "request", "--batch", str(ROOT / "bulk.example.json")]
            )
        data = json.loads(b"".join(chunks))
        self.assertEqual(status, 1)
        self.assertEqual([r["id"] for r in data], ["quote-1", "quote-2"])
        self.assertEqual([r["ok"] for r in data], [False, True])
        self.assertEqual(data[0]["error"], "rate_limited")

    def test_memory_error_retains_batch_json(self):
        def rows():
            yield {"ok": True, "id": "first"}
            raise MemoryError("private-input")

        chunks = []
        with (
            patch.object(trading_openapi_secure, "execute", return_value=rows()),
            patch.object(trading_openapi_secure, "output", side_effect=chunks.append),
        ):
            status = trading_openapi_secure.main(
                ["--no-config", "request", "--batch", str(ROOT / "bulk.example.json"),
                 "--dry-run"]
            )
        self.assertEqual(status, 2)
        self.assertEqual(json.loads(b"".join(chunks)), [
            {"ok": True, "id": "first"},
            {"ok": False, "error": "local_error", "index": None},
        ])

    def test_failed_settings_close_cleans_temporary_file(self):
        real_file = tempfile.NamedTemporaryFile

        @contextmanager
        def full_disk(**kwargs):
            with real_file(**kwargs) as tmp:
                yield tmp
            raise OSError(errno.ENOSPC, "no space")

        with tempfile.TemporaryDirectory() as home, patch.object(
            Path, "home", return_value=Path(home)
        ):
            store = Store(json.loads((ROOT / "config.schema.json").read_bytes()))
            store.save(None, store.defaults)
            before = store.path.read_bytes()
            with patch.object(tempfile, "NamedTemporaryFile", full_disk):
                with self.assertRaises(OSError) as caught:
                    store.save(store.load(), store.defaults)
            self.assertEqual(caught.exception.errno, errno.ENOSPC)
            self.assertEqual(store.path.read_bytes(), before)
            self.assertEqual(list(store.path.parent.glob(".write-*")), [])
            store.save(store.load(), store.defaults)

    def test_order_gate_before_vault(self):
        with (
            patch.object(trading_openapi_secure, "read_jobs", return_value=[READ, ORDER]),
            patch.object(trading_openapi_secure, "Vault", side_effect=AssertionError),
        ):
            with self.assertRaisesRegex(Failure, "order_blocked"):
                trading_openapi_secure.main(["--no-config", "request", "--batch", "-"])

    def test_rolling_window(self):
        self.replies = [(401, {"code": "EGW00121"})]
        rows = list(
            execute([READ] * 20, lambda j: request(self.manager, j, "all"), 10, False)
        )
        self.assertTrue(all(r["ok"] for r in rows))
        self.assertEqual(len(self.times), 23)
        starts = sorted(self.times)
        self.assertGreaterEqual(min(b - a for a, b in zip(starts, starts[10:])), 1000)
        for p in self.limits.root.iterdir():
            self.assertTrue(not p.read_bytes() or p.read_bytes().isdigit())

    def test_ordered_and_completion_stream(self):
        def run(i):
            if not i:
                time.sleep(0.05)
            return i

        jobs = list(range(30))
        self.assertEqual(list(execute(jobs, run, 4, True)), jobs)
        values = list(execute(jobs, run, 4, False))
        self.assertNotEqual(values[0], 0)
        self.assertEqual(sorted(values), jobs)

    def test_validation(self):
        for data in [
            b"[]",
            b"{}",
            b'[{"body":{},"url":null}]',
            b'[{"body":{},"body":{},"url":"x"}]',
        ]:
            with self.assertRaises(Failure):
                parse_jobs(data)
        for path in [
            "/v1/oauth2/token",
            "/v1/oauth2/revoke",
            QUOTE + "?a=1",
            "//other.invalid" + QUOTE,
            "https://openapi.hanaw.com:18443@other.invalid" + QUOTE,
        ]:
            with self.assertRaises(Failure):
                parse_jobs(BODY, path)
        with self.assertRaises(Failure):
            parse_jobs(b'{"symbol":1}', QUOTE)

    def test_registered_products_only(self):
        managers = {
            c: Manager(
                "one", self.vault, self.limits, self.post, lambda: self.now, product=c
            )
            for c in ("010", "210", "220")
        }
        with self.assertRaisesRegex(Failure, "product_not_configured") as caught:
            preflight(managers, [*MIXED, ORDER])
        self.assertEqual(caught.exception.index, 2)
        self.assertFalse(self.times)
        selected = preflight(managers, MIXED)
        rows = list(
            execute(MIXED, lambda j: request(selected[j.product], j, "all"), 4, True)
        )
        self.assertEqual([r["product"] for r in rows], ["010", "010", "210", "220"])
        self.assertEqual([r["attempts"] for r in rows], [1, 1, 0, 0])
        self.assertEqual(
            [r["error"] for r in rows],
            [None, None, "product_not_configured", "product_not_configured"],
        )
        self.assertEqual((self.issued, len(self.calls)), (1, 2))
        self.assertEqual(
            request(managers["010"], MIXED[2], "all")["error"], "product_mismatch"
        )
        self.assertEqual(len(self.calls), 2)

    def test_key_isolation(self):
        grants = {p: 0 for p in ("010", "210", "220")}
        by_path = {j.path: j.product for j in MIXED}

        def post(path, values, body):
            if path == TOKEN_PATH:
                data = parse_qs(body.decode())
                code = data["client_id"][0].removeprefix("key-")
                self.assertEqual(data["client_secret"], ["secret-" + code])
                grants[code] += 1
                return 200, issue(self.now, code + "-" + str(grants[code]))
            code = by_path[path]
            scheme, _, value = values["Authorization"].partition(" ")
            self.assertEqual(scheme, "Bearer")
            self.assertEqual(value, f"sample-value-{code}-{grants[code]}")
            self.assertEqual(
                values["x-signature"],
                signature(
                    "secret-" + code,
                    path,
                    body,
                    values["x-timestamp"],
                    values["x-nonce"],
                ),
            )
            if code == "210" and grants[code] == 1:
                return 401, {"code": "EGW00121"}
            return 200, {"code": "MC0000"}

        managers = {
            c: Manager(
                "many", self.vault, self.limits, post, lambda: self.now, product=c
            )
            for c in grants
        }
        for code, manager in managers.items():
            manager.configure("key-" + code, "secret-" + code)
        selected = preflight(managers, MIXED)
        rows = list(
            execute(MIXED, lambda j: request(selected[j.product], j, "all"), 4, True)
        )
        self.assertTrue(all(r["ok"] for r in rows))
        self.assertEqual([r["attempts"] for r in rows], [1, 1, 2, 1])
        self.assertEqual(grants, {"010": 1, "210": 2, "220": 1})
        self.assertEqual(list(schedule(MIXED, 4, True)), [0, 2, 3, 1])
        managers["210"].forget()
        self.assertEqual(
            [account_status(m)["configured"] for m in managers.values()],
            [True, False, True],
        )
        self.assertFalse(managers["010"].token()["issued"])
        self.assertFalse(managers["220"].token()["issued"])

    def test_migration_and_duplicate_key(self):
        legacy = "p-old"
        self.vault.write(
            legacy, {"v": 1, "client_id": "legacy-id", "client_secret": "legacy-value"}
        )
        m = Manager("new", self.vault, self.limits, self.post, product="220")
        self.assertFalse(account_status(m)["configured"])
        self.assertTrue(m.migrate("old")["migrated"])
        self.assertIsNone(self.vault.read(legacy))
        self.assertEqual(m.status()["product"], "220")
        other = Manager("new", self.vault, self.limits, self.post, product="210")
        with self.assertRaisesRegex(Failure, "duplicate_app_key"):
            other.configure("legacy-id", "different")
        self.assertFalse(account_status(other)["configured"])
        self.assertFalse(self.times)


if __name__ == "__main__":
    unittest.main()
