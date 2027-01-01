"""Measure the complete CLI process. No API calls, network clients or account data."""

import argparse
import hashlib
import json
import math
import os
import platform
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from cases import CASH, ROOT
from run import commands, encode


def measure(implementations, count, repeats, warmups, fixture=None):
    body = json.loads((ROOT / "example.json").read_bytes())
    if count == 1:
        data = encode(body)
        opts = ["check", "--url", CASH, "--body", "-", "--json"]
    else:
        data = encode([{"url": CASH, "body": body}] * count)
        opts = ["check", "--batch", "-", "--json"]
    if fixture:
        opts += ["--snapshot", str(fixture), "--show-limits"]
    samples = {name: [] for name in implementations}
    reference = None
    pairs = list(implementations.items())
    with tempfile.TemporaryDirectory() as isolated:
        for i in range(warmups + repeats):
            for name, cmd in pairs if i % 2 == 0 else reversed(pairs):
                start = time.perf_counter_ns()
                proc = subprocess.run(
                    cmd + ["--no-config", *opts],
                    input=data,
                    capture_output=True,
                    env=dict(os.environ, PATH="", HOME=isolated, USERPROFILE=isolated),
                    check=True,
                    timeout=30,
                )
                elapsed = time.perf_counter_ns() - start
                report = json.loads(proc.stdout)
                if reference is None:
                    reference = report
                assert (
                    report == reference
                    and report["count"] == count
                    and report["ok"]
                    and not report["sent"]
                )
                assert report["invalid"] == report["review"] == 0
                if i >= warmups:
                    samples[name].append(elapsed)
    result = {"items": count, "input_sha256": hashlib.sha256(data).hexdigest()}
    if fixture:
        assert all(row["pricing"]["basis"] == "master" for row in reference["results"])
        if count > 1:
            assert (
                reference["results"][-1]["preflight"]["capacity"]["batch"]["after"]
                == "0"
            )
        result["snapshot_sha256"] = hashlib.sha256(fixture.read_bytes()).hexdigest()
        assert reference["mode"] == "snapshot" and reference["lookup_count"] == 0
    for name, ns in samples.items():
        result[name] = {
            "p50_ms": round(statistics.median(ns) / 1e6, 3),
            "p95_ms": round(sorted(ns)[math.ceil(0.95 * len(ns)) - 1] / 1e6, 3),
            "samples_ns": ns,
        }
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--rust", type=Path)
    p.add_argument("--out", type=Path)
    p.set_defaults(python_only=False)
    args = p.parse_args()
    cmds = commands(args)
    stats = {
        "os": platform.system(),
        "arch": platform.machine(),
        "python": platform.python_version(),
        "rustc": subprocess.check_output(["rustc", "--version"], text=True).split()[1]
        if not args.rust
        else "external",
        "repeats": 31,
        "warmups": 3,
        "cases": [],
    }
    for size in (1, 100, 500):
        row = measure(cmds, size, stats["repeats"], stats["warmups"])
        stats["cases"].append(row)
    fixture = ROOT / "snapshot.example.json"
    stats["snapshot"] = measure(cmds, 1, stats["repeats"], stats["warmups"], fixture)
    # @rule 같은 종목과 가격의 100건을 검사하고 마지막 주문에서 가용 현금을 모두 쓴다.
    count = 100
    with tempfile.TemporaryDirectory() as tmp:
        sample = json.loads(fixture.read_bytes())
        order = json.loads((ROOT / "example.json").read_bytes())
        qty = order["quantity"] * count
        total = order["price"] * qty
        for resp in sample["responses"]:
            if "buyable" in resp["data"]:
                resp["data"]["buyable"].update(
                    quantity=qty, min_amount=total, min_quantity=qty
                )
            if "balance" in resp["data"]:
                resp["data"]["balance"]["orderable_amount"] = total
        path = Path(tmp) / "bulk.json"
        path.write_bytes(encode(sample))
        stats["snapshot_bulk"] = measure(
            cmds, count, stats["repeats"], stats["warmups"], path
        )

    if args.out:
        args.out.write_bytes((json.dumps(stats, indent=2) + "\n").encode())
        for r in [*stats["cases"], stats["snapshot"], stats["snapshot_bulk"]]:
            print(
                f"snapshot {r['items']}" if "snapshot_sha256" in r else r["items"],
                *(
                    f"{lang}: {r[lang]['p50_ms']} / {r[lang]['p95_ms']} ms"
                    for lang in cmds
                ),
            )
    else:
        print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
