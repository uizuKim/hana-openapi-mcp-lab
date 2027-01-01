"""Measure full CLI process latency and one query on a running JSONL preview process."""

import argparse
import json
import math
import platform
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WARM = 3
RUNS = 31


def stats(seq):
    times = sorted(seq)
    return {
        "p50_ms": round(times[len(seq) // 2] / 1e6, 4),
        "p95_ms": round(times[math.ceil(len(seq) * 0.95) - 1] / 1e6, 4),
    }


def measure(binary, directory):
    commands = {
        "python": [
            sys.executable,
            "-B",
            str(ROOT / "python/trading_openapi_symbol.py"),
            "--no-config",
        ],
        "rust": [str(binary), "--no-config"],
    }
    flags = ["--offline", "--json", "--cache-dir", str(directory)]
    report = {
        "os": platform.system(),
        "arch": platform.machine(),
        "python_version": platform.python_version(),
        "rustc": subprocess.check_output(["rustc", "--version"], text=True).split()[1],
        "warmup": WARM,
        "runs": RUNS,
        "python": {},
        "rust": {},
    }
    children = {}
    try:
        for lang, cmd in commands.items():
            children[lang] = subprocess.Popen(
                [*cmd, "preview", *flags], stdin=subprocess.PIPE, stdout=subprocess.PIPE
            )
        for mode, q in [
            ("cli", "삼성전"),
            ("preview_prefix", "삼성전"),
            ("preview_initials", "ㅅㅅㅈㅈ"),
            ("preview_typo", "삼성전쟈"),
            ("preview_ticker", "AAPL"),
        ]:
            samples = {k: [] for k in commands}
            for i in range(WARM + RUNS):
                pair = []
                for lang in list(commands) if i % 2 == 0 else list(reversed(commands)):
                    t = time.perf_counter_ns()
                    if mode == "cli":
                        raw = subprocess.check_output(
                            [*commands[lang], "search", q, *flags], timeout=20
                        )
                    else:
                        proc = children[lang]
                        proc.stdin.write((q + "\n").encode())
                        proc.stdin.flush()
                        raw = proc.stdout.readline()
                    elapsed = time.perf_counter_ns() - t
                    row = json.loads(raw)
                    assert (
                        row["ok"]
                        and row["cache"]["downloads"] == 0
                        and len(row["results"]) <= 4
                    )
                    report["records"] = row["cache"]["total"]
                    pair.append(row)
                    if i >= WARM:
                        samples[lang].append(elapsed)
                assert pair[0] == pair[1], (mode, i)
            for lang in commands:
                report[lang][mode] = stats(samples[lang])
    finally:
        for proc in children.values():
            proc.stdin.close()
            proc.wait(timeout=20)
            proc.stdout.close()
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("--cache-dir", type=Path, default=Path.home() / ".hana-symbol")
    cfg = parser.parse_args()
    print(json.dumps(measure(cfg.binary.resolve(), cfg.cache_dir.resolve()), indent=2))
