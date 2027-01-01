"""Build both entry points and compare synthetic master files without using the network for data."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build(test):
    action = ["test", "--no-run"] if test else ["build"]
    result = subprocess.run(
        ["cargo", *action, "--locked", "--release", "--message-format=json"],
        cwd=ROOT / "rust",
        capture_output=False,
        stdout=subprocess.PIPE,
        check=True,
    )
    for row in map(json.loads, result.stdout.splitlines()):
        if (
            row.get("executable")
            and row["target"]["name"] == "trading-openapi-symbol"
            and row["profile"]["test"] == test
        ):
            return row["executable"]
    raise SystemExit("No matching Rust executable")


def main():
    p = argparse.ArgumentParser()
    p.add_argument(
        "--bench", action="store_true", help="Measure the existing master cache offline"
    )
    p.add_argument("--cache-dir", type=Path, default=Path.home() / ".hana-symbol")
    opts = p.parse_args()
    cli, tests = build(False), build(True)
    py = [sys.executable, "-B"]
    checks = [[*py, "test_python.py"], [tests], [*py, "interop.py", cli, tests]]
    if opts.bench:
        checks.append(
            [*py, "benchmark.py", cli, "--cache-dir", str(opts.cache_dir.resolve())]
        )
    for cmd in checks:
        subprocess.run(cmd, cwd=ROOT / "checks", check=True)


if __name__ == "__main__":
    main()
