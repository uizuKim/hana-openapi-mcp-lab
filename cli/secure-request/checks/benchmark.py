"""Process duration and local signature cost. Uses no account or HTTP connection."""

import argparse
import json
import math
import platform
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
from protocol import encode, signature


def stats(values):
    seq = sorted(values)
    return {
        "p50_ms": round(seq[len(seq) // 2] / 1e6, 6),
        "p95_ms": round(seq[math.ceil(0.95 * len(seq)) - 1] / 1e6, 6),
    }


def signatures(binary):
    example = json.loads((ROOT / "checks/signature.json").read_text("utf-8"))
    params = (
        example["example_key"],
        example["path"],
        example["body"].encode(),
        example["timestamp"],
        example["nonce"],
    )
    assert signature(*params) == example["signature"]
    values = []
    for i in range(34):
        start = time.perf_counter_ns()
        for _ in range(2000):
            signature(*params)
        elapsed = time.perf_counter_ns() - start
        if i >= 3:
            values.append(elapsed // 2000)
    proc = subprocess.run(
        [str(binary), "--exact", "bench::sign_sample", "--ignored", "--nocapture"],
        capture_output=True,
        check=True,
        timeout=45,
    )
    found = re.search(rb"sign_times_ns=(\[[0-9, ]+\])", proc.stdout)
    assert found
    rust = json.loads(found[1])
    assert len(rust) == len(values) == 31
    return stats(values), stats(rust)


def measure(cmd, args, data, n):
    start = time.perf_counter_ns()
    proc = subprocess.run(
        cmd + ["--no-config", "stream" if n == 60 else "request", "--dry-run", *args],
        input=data,
        capture_output=True,
        timeout=30,
        check=True,
    )
    elapsed = time.perf_counter_ns() - start
    value = json.loads(proc.stdout)
    if n == 60:
        assert value["count"] == 60 and [
            link["count"] for link in value["connections"]
        ] == [30, 30]
    elif n == 1:
        assert value["ok"] and value["signed"]
    else:
        assert len(value) == n and all(
            row["index"] == i and row["ok"] and row["signed"]
            for i, row in enumerate(value)
        )
    return elapsed


def run(rust, checks):
    commands = {
        "python": [sys.executable, "-B", str(ROOT / "python/trading_openapi_secure.py")],
        "rust": [str(rust)],
    }
    single = (ROOT / "example.json").read_bytes()
    url = "/v1/domestic/stocks/quotes/full"
    batch = encode(
        [{"id": i, "url": url, "body": json.loads(single)} for i in range(100)]
    )
    sample = json.loads((ROOT / "mixed.example.json").read_text("utf-8"))
    mixed = encode([dict(sample[i % 4], id=i) for i in range(100)])
    streams = encode(
        [
            {
                "channel": "domestic.stocks.trades.krx",
                "symbols": [f"{i:06}" for i in range(60)],
            }
        ]
    )
    report = {
        "os": platform.system(),
        "arch": platform.machine(),
        "python_version": platform.python_version(),
        "rustc": subprocess.check_output(["rustc", "--version"], text=True).split()[1],
        "runs": 31,
        "warmup": 3,
        "unit": "ms",
        "signatures_per_run": 2000,
        "python": {},
        "rust": {},
    }
    for name, args, data, n in [
        ("single", ["--url", url, "--body", "-"], single, 1),
        ("sync100", ["--batch", "-", "--mode", "sync"], batch, 100),
        ("async100", ["--batch", "-", "--mode", "async", "--jobs", "4"], batch, 100),
        ("mixed100", ["--batch", "-", "--mode", "async", "--jobs", "4"], mixed, 100),
        ("stream60", ["--batch", "-"], streams, 60),
    ]:
        values = {k: [] for k in commands}
        for i in range(34):
            keys = list(commands)
            if i % 2:
                keys.reverse()
            for k in keys:
                elapsed = measure(commands[k], args, data, n)
                if i >= 3:
                    values[k].append(elapsed)
        for k in commands:
            report[k][name] = stats(values[k])
    report["python"]["signature"], report["rust"]["signature"] = signatures(checks)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("rust", type=Path)
    parser.add_argument("rust_tests", type=Path)
    opts = parser.parse_args()
    print(json.dumps(run(opts.rust.resolve(), opts.rust_tests.resolve()), indent=2))
