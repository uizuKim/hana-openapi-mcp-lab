"""Compare compiled Rust and Python CLIs offline. No key store or internet required."""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
from limits import Limits, ticks
from protocol import ORIGIN, encode, routes

QUOTE = "/v1/domestic/stocks/quotes/full"
COMMAND = [sys.executable, "-B", str(ROOT / "python/trading_openapi_secure.py")]


def verify(rust):
    def run(args, body=b"", status=0):
        results = []
        for cmd in [COMMAND, [str(rust)]]:
            result = subprocess.run(
                [*cmd, "--no-config", *args],
                input=body,
                capture_output=True,
                timeout=20,
            )
            assert result.returncode == status, (cmd[0], args, result.returncode)
            assert not result.stderr
            if "jsonl" in args:
                value = sorted(
                    [json.loads(v) for v in result.stdout.splitlines()],
                    key=lambda r: r["index"],
                )
            else:
                value = json.loads(result.stdout)
            results.append(value)
        assert results[0] == results[1], args
        return results[0]

    items = []
    for path, spec in routes().items():
        body = {}
        for field in spec["required"]:
            values = spec["choices"].get(field)
            body[field] = (
                values[0]
                if values
                else ("000001" if spec["types"][field] == "string" else 1)
            )
        items.append({"url": path.replace("{order_id}", "1234"), "body": body})
        if spec["product"] is None:
            items[-1]["product"] = "210"
    raw = encode(items)
    base = ["request", "--batch", "-", "--dry-run"]
    ordered = run(base, raw)
    required = run(
        [*base, "--mode", "async", "--jobs", "10", "--sign", "required"], raw
    )
    stream = run([*base, "--mode", "async", "--jobs", "4", "--format", "jsonl"], raw)
    assert (
        ordered == stream and len(ordered) == 168 and all(r["signed"] for r in ordered)
    )
    assert sum(r["signed"] for r in required) == 22
    assert [x["index"] for x in ordered] == list(range(len(ordered)))
    assert all(x["path"] == inp["url"] for x, inp in zip(ordered, items))
    assert [x["product"] for x in ordered] == [
        r["product"] or "210" for r in routes().values()
    ]
    mixed = run(
        [*base, "--mode", "async", "--jobs", "2"],
        (ROOT / "mixed.example.json").read_bytes(),
    )
    assert [row["product"] for row in mixed] == ["010", "010", "210", "220"]
    assert [row["id"] for row in mixed] == [
        "kr-stock",
        "us-stock",
        "kr-future",
        "us-future",
    ]
    common = next(
        d.copy() for d in items if d["url"] == "/v1/accounts/transactions/list"
    )
    del common["product"]
    for product in ("010", "210", "220"):
        selected = run([*base, "--product", product], encode([common]))
        assert selected[0]["product"] == product
    assert (
        run([*base, "--product", "220"], encode([{**common, "product": "210"}]), 2)[
            "error"
        ]
        == "product_mismatch"
    )
    assert run(["token"], status=2)["error"] == "product_required"
    assert run(["forget", "--yes"], status=2)["error"] == "product_required"
    assert (
        run(["migrate", "--product", "010"], status=2)["error"]
        == "confirmation_required"
    )
    assert run(["request", "--batch", "-"], raw, 2)["error"] == "order_blocked"
    for key in [QUOTE, ORIGIN + QUOTE]:
        preview = run(
            ["request", "--url", key, "--body", "-", "--dry-run"],
            (ROOT / "example.json").read_bytes(),
        )
        assert preview["path"] == QUOTE and preview["signed"]
    valid = {"id": "a", "url": QUOTE, "body": {"symbol": "005930"}}
    invalid = [
        (encode([common]), "product_required"),
        (encode([dict(valid, product="210")]), "product_mismatch"),
        (encode([dict(valid, product=10)]), "invalid_product"),
        (encode([dict(valid, product=None)]), "invalid_product"),
        (encode([dict(valid, product="999")]), "invalid_product"),
        (b"[]", "batch_size"),
        (encode([valid] * 501), "batch_size"),
        (b"{}", "batch_size"),
        (b"x" * (2 * 1024 * 1024 + 1), "input_too_large"),
        (b'{"a":1,"a":2}', "duplicate_field"),
        (encode([valid, valid]), "duplicate_id"),
        (encode([dict(valid, id=None)]), "invalid_id"),
        (encode([dict(valid, id="x\n")]), "invalid_id"),
        (encode([dict(valid, extra=True)]), "invalid_item"),
        (encode([valid, dict(valid, id="b", body={})]), "missing_field"),
        (encode([dict(valid, body={"symbol": 5930})]), "invalid_field"),
        (
            encode([dict(valid, body={"symbol": "005930", "exchange": "ZZ"})]),
            "invalid_field",
        ),
        (encode([dict(valid, body={"symbol": "s", "bad": 1})]), "unknown_field"),
        (b'[{"body":{"symbol":"x","symbol":"y"},"url":"bad"}]', "duplicate_field"),
    ]
    for path in ["/v1/oauth2/token", "/v1/oauth2/revoke", "/v1/other", QUOTE + "/"]:
        invalid.append((encode([dict(valid, url=path)]), "unknown_route"))
    for path in [
        "http://openapi.hanaw.com:18443" + QUOTE,
        ORIGIN + "@other.invalid" + QUOTE,
        ORIGIN + ".invalid" + QUOTE,
        QUOTE + "?a=b",
        QUOTE + "#x",
        "/v1/../a",
        "//other.invalid",
        "/v1/%2e/a",
        QUOTE + "\n",
        "/v1/x\\y",
        None,
    ]:
        invalid.append((encode([dict(valid, url=path)]), "invalid_url"))
    for data, expected in invalid:
        value = run(base, data, 2)
        assert value["error"] == expected, (value, expected)
    for flags in [
        ["--jobs", "5"],
        ["--mode", "async", "--jobs", "11"],
        ["--sign", "off"],
        ["--body", "-"],
        ["--mode", "sync", "--mode", "async"],
        ["--token", "never-echo"],
    ]:
        assert run([*base, *flags], raw, 2) == {
            "ok": False,
            "error": "usage",
            "index": None,
        }
    print(
        f"{len(ordered)} routes, 22 mandatory signatures, {len(invalid) + 10} invalid inputs, two CLIs matched"
    )


def streams(binary, tests):
    from subscriptions import catalog

    def compare(args, body=b"", status=0):
        results = []
        for command in [COMMAND, [str(binary)]]:
            r = subprocess.run(
                command + ["--no-config", "stream", *args],
                input=body,
                capture_output=True,
                timeout=10,
            )
            assert r.returncode == status, (args, r.returncode)
            assert not (r.stdout if status else r.stderr)
            results.append(json.loads(r.stderr if status else r.stdout))
        assert results[0] == results[1], (args, results)
        return results[0]

    def symbol(name, key):
        if key == "industry_codes":
            return "001"
        if key == "markets":
            return "KOSPI"
        if name.startswith("domestic.stocks."):
            return "005930"
        if name.startswith("domestic.derivatives."):
            return "A016C000"
        if name.startswith("overseas.stocks."):
            return "NSAAPL"
        if name == "overseas.fx.trades":
            return "USDKRWSMBS"
        return "ESZ6 C7875" if name.endswith(".options") else "ESZ6"

    all_rows = []
    for name, rule in catalog()["channels"].items():
        key = rule["key"]
        val = symbol(name, key)
        all_rows.append({"channel": name, key: [val]})
    batch = ["--batch", "-", "--dry-run"]
    result = compare(batch, encode(all_rows + all_rows))
    assert result["count"] == 54 and [x["count"] for x in result["connections"]] == [
        12,
        30,
        8,
        4,
    ]
    assert len(compare(["--list"])["channels"]) == 54
    assert len(compare(["--product", "010", "--list"])["channels"]) == 12
    for row in all_rows:
        key = next(k for k in row if k != "channel")
        assert (
            compare(
                [
                    "--channel",
                    row["channel"],
                    "--" + key.replace("_", "-"),
                    row[key][0],
                    "--dry-run",
                ]
            )["count"]
            == 1
        )
    valid = {"channel": "domestic.stocks.trades.krx", "symbols": ["005930"]}
    for name in [
        "domestic.stocks.orders",
        "domestic.derivatives.orders.day",
        "domestic.derivatives.orders.night",
        "overseas.stocks.orders",
        "overseas.derivatives.orders.fills",
        "overseas.derivatives.orders.updates",
        "overseas.derivatives.positions",
    ]:
        assert compare(batch, encode([valid, {"channel": name}]), 2) == {
            "ok": False,
            "index": 1,
            "error": "channel_not_allowed",
        }
    for row in [
        dict(valid, account_number="blocked"),
        dict(valid, product="220"),
        dict(valid, symbols=[1]),
        dict(valid, symbols=["00593"]),
        dict(valid, symbols=[str(n).zfill(6) for n in range(61)]),
        dict(valid, symbols=[]),
        dict(valid, channel="overseas.stocks.trades", symbols=["AAPL"]),
    ]:
        compare(batch, encode([row]), 2)
    for body in [b"[]", b"{}", b'[{"channel":"X","channel":"Y"}]', b"["]:
        compare(batch, body, 2)
    for invalid in [
        ["--no-reconnect", "--list"],
        ["--seconds", "0"],
        ["--max-events", "01"],
        ["--list", "--dry-run"],
        ["--url", "invalid"],
    ]:
        compare(invalid, status=2)
    if tests:
        with tempfile.TemporaryDirectory() as directory:
            env = dict(os.environ, HANA_OFFLINE_LOCK_DIR=directory)
            limits = Limits(Path(directory))
            with limits.streams("fixture", 1)[0]:
                subprocess.run(
                    [str(tests), "--ignored", "--exact", "tests::shared_stream_slots"],
                    env=env,
                    timeout=12,
                    check=True,
                )
            slots = limits.streams("fixture", 2)
            for slot in slots:
                slot.close()
    print(
        "54 quote channels, 7 private channel exclusions, two shared connection slots"
    )


def worker():
    root = Path(os.environ["HANA_OFFLINE_LOCK_DIR"])
    limits = Limits(root)
    times = []
    for _ in range(13):
        with limits.slot("fixture"):
            times.append(ticks())
    print("slot_times=" + json.dumps(times))


def registration(binary):
    # Both languages must invalidate approvals for the same profile and product.
    with tempfile.TemporaryDirectory() as directory:
        limits = Limits(Path(directory))
        name = "p-fixture.010"

        def check(locked):
            env = dict(os.environ, HANA_OFFLINE_LOCK_DIR=directory)
            env.pop("HANA_OFFLINE_READER", None)
            if locked:
                env["HANA_OFFLINE_READER"] = "1"
            test = subprocess.run(
                [str(binary), "--ignored", "--exact", "tests::shared_registration"],
                env=env, capture_output=True, timeout=15, check=True,
            )
            assert b"1 passed" in test.stdout

        with limits.registration(name, change=True) as rev:
            assert rev == 1
        with limits.registration(name) as rev:
            assert rev == 1
            check(True)
        check(False)
        with limits.registration(name) as rev:
            assert rev == 2
        print("Python/Rust registration lock and revision OK")


def quota(binary):
    with tempfile.TemporaryDirectory() as directory:
        env = dict(os.environ, HANA_OFFLINE_LOCK_DIR=directory)
        commands = [
            [sys.executable, "-B", __file__, "--worker"],
            [str(binary), "--ignored", "--exact", "tests::shared_slots", "--nocapture"],
        ]
        children = [
            subprocess.Popen(
                cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
            for cmd in commands * 2
        ]
        times = []
        for proc in children:
            out, _ = proc.communicate(timeout=45)
            assert proc.returncode == 0
            stamp = re.search(rb"slot_times=(\[[0-9, ]+\])", out)
            assert stamp and len(json.loads(stamp[1])) == 13
            times.extend(json.loads(stamp[1]))
        times.sort()
        delta = min(b - a for a, b in zip(times, times[10:]))
        assert delta >= 1000, delta
        print(f"4 processes, {len(times)} calls, minimum span of 11 starts {delta} ms")


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        worker()
    else:
        parser = argparse.ArgumentParser()
        parser.add_argument("rust", type=Path)
        parser.add_argument("--rust-tests", type=Path)
        args = parser.parse_args()
        verify(args.rust.resolve())
        streams(
            args.rust.resolve(), args.rust_tests.resolve() if args.rust_tests else None
        )
        if args.rust_tests:
            registration(args.rust_tests.resolve())
            quota(args.rust_tests.resolve())
