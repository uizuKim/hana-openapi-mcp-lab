"""Run both implementations offline. Optional measurements and native vault checks."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PYTHON = [sys.executable, "-B"]


def build(test):
    target = ["test", "--no-run"] if test else ["build"]
    cmd = ["cargo", *target, "--locked", "--release", "--message-format=json"]
    proc = subprocess.run(cmd, cwd=ROOT / "rust", check=True, stdout=subprocess.PIPE)
    for line in proc.stdout.splitlines():
        data = json.loads(line)
        if (
            data.get("executable")
            and data["target"]["name"] == "trading-openapi-secure"
            and data["profile"]["test"] == test
        ):
            return data["executable"]
    raise SystemExit("Cannot locate the Rust executable")


def check_fills_consumer(binary, tests):
    """Connect the CLI subprocess to the Rust engine with an in-memory broker."""
    with tempfile.TemporaryDirectory(prefix="hs-", dir="/tmp" if sys.platform == "darwin" else None) as home:
        env = dict(os.environ, HANA_TEST_BINARY=str(binary), HANA_TEST_HOME=home)
        name = "engine::tests::external_fills_consumer"
        result = subprocess.run(
            [tests, "--ignored", "--exact", name], env=env, cwd=HERE, timeout=25,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        print(result.stdout, end="")
        result.check_returncode()
        if "1 passed" not in result.stdout:
            raise RuntimeError("External fills consumer test did not run")


def check_cli_cases(binary):
    with tempfile.TemporaryDirectory() as root:
        report = Path(root) / "cli-cases.json"
        subprocess.run(
            [*PYTHON, "cli_cases.py", binary, "--report", report], cwd=HERE, check=True
        )
        subprocess.run([*PYTHON, "check_cli_lists.py", report], cwd=HERE, check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--native-store",
        action="store_true",
        help="Create and remove a throwaway vault entry",
    )
    parser.add_argument("--bench", action="store_true", help="Report local performance")
    opts = parser.parse_args()
    binary, tests = build(False), build(True)
    commands = [
        [*PYTHON, "test_python.py"],
        [*PYTHON, "test_stream.py"],
        [tests],
        [*PYTHON, "engine.py", binary, *(["--bench"] if opts.bench else [])],
        [*PYTHON, "interop.py", binary, "--rust-tests", tests],
    ]
    if opts.native_store:
        commands.append([*PYTHON, "native_store.py", binary])
    if opts.bench:
        commands.append([*PYTHON, "benchmark.py", binary, tests])
    check_cli_cases(binary)
    for cmd in commands:
        subprocess.run(cmd, cwd=HERE, check=True)
    check_fills_consumer(binary, tests)


if __name__ == "__main__":
    main()
