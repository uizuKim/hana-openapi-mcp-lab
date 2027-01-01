"""Local benchmark. Runs without network access or credentials. Run from the module directory."""

import argparse
import json
import math
import os
import platform
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
SPEC = json.loads((ROOT / "contract.json").read_text("utf8"))["tool"]
NAME = SPEC["name"]
ENV = {k: v for k, v in os.environ.items() if not k.upper().startswith("HANA_")}
ENV.update(PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
BIN = (
    Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "rust/target"))
    / "release"
    / (NAME.replace("_", "-") + (".exe" if os.name == "nt" else ""))
)
COMMANDS = {
    "python": [sys.executable, "-B", str(ROOT / "python/main.py")],
    "rust": [str(BIN)],
}


def compact(obj):
    return json.dumps(
        obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


def cli(lang, args):
    p = subprocess.run(
        COMMANDS[lang] + ["--input", "-"],
        env=ENV,
        input=compact(args),
        capture_output=True,
        timeout=45,
    )
    assert p.returncode in (0, 1), p.stderr[:500]
    return json.loads(p.stdout)


class Client:
    def __init__(self, lang):
        self.p = subprocess.Popen(
            COMMANDS[lang] + ["--mcp"],
            env=ENV,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        self.i = 0

    def wire(self, msg):
        self.p.stdin.write(msg + b"\n")
        self.p.stdin.flush()
        return self.p.stdout.readline()

    def request(self, method, params):
        self.i += 1
        msg = {"jsonrpc": "2.0", "id": self.i, "method": method, "params": params}
        reply = json.loads(self.wire(compact(msg)))
        assert reply["id"] == self.i and reply["jsonrpc"] == "2.0", reply
        return reply

    def initialize(self):
        ack = self.request(
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "local-check", "version": "1"},
            },
        )
        assert ack["result"]["protocolVersion"] == "2025-11-25"
        self.p.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        assert self.request("tools/list", {})["result"]["tools"] == [SPEC]

    def call(self, args):
        result = self.request("tools/call", {"name": NAME, "arguments": args})["result"]
        value = result["structuredContent"]
        assert json.loads(result["content"][0]["text"]) == value
        assert result["isError"] == ("error" in value)
        return value

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=10)
        self.p.stdout.close()
        assert self.p.returncode == 0


@contextmanager
def client(lang):
    c = Client(lang)
    try:
        c.initialize()
        yield c
    finally:
        c.close()


def stats(samples):
    ordered = sorted(samples)
    return {
        "n": len(samples),
        "p50_ms": round(median(ordered), 5),
        "p95_ms": round(ordered[math.ceil(0.95 * len(ordered)) - 1], 5),
    }


def peak_kib(pid):
    if sys.platform.startswith("linux"):
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmHWM:"):
                return int(line.split()[1])
    if os.name == "nt":
        import psutil

        return round(psutil.Process(pid).memory_info().peak_wset / 1024)
    return None


def cli_time(lang, payload):
    proc = subprocess.Popen(
        COMMANDS[lang] + ["--input", "-"],
        env=ENV,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    result, _ = proc.communicate(input=payload, timeout=45)
    assert proc.returncode == 0
    return result


def cli_peak(lang, payload):
    if sys.platform.startswith("linux") and Path("/usr/bin/time").exists():
        # @rule GNU time이 측정 대상을 시작해 부모 Python의 메모리 사용량이 결과에 섞이지 않게 한다.
        child = subprocess.run(
            ["/usr/bin/time", "-f", "%M", *COMMANDS[lang], "--input", "-"],
            env=ENV,
            input=payload,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            check=True,
            timeout=60,
        )
        return int(child.stderr.strip().splitlines()[-1])
    return None


def main():
    from workload import workload

    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--calls", type=int, default=200)
    parser.add_argument("--warmup", type=int, default=20)
    opts = parser.parse_args()
    assert min(opts.calls, opts.rounds) > 0 and opts.warmup >= 0
    data = workload(json.loads((ROOT / "sample.json").read_text("utf8")))
    assert not data.get("live")
    args = compact(data)
    ref = cli("python", data)
    assert "error" not in ref and ref == cli("rust", data)
    report = {
        "module": NAME,
        "python_version": platform.python_version(),
        "rustc": subprocess.check_output(["rustc", "--version"], text=True).strip(),
        "os": platform.system() + " " + platform.machine(),
        "input_bytes": len(args),
        **vars(opts),
    }
    results = {
        lang: {"start": [], "cli": [], "mcp": [], "peak": [], "cli_peak": []}
        for lang in COMMANDS
    }
    for index in range(opts.rounds):
        for lang in list(COMMANDS)[:: (-1 if index % 2 else 1)]:
            row = results[lang]
            start = time.perf_counter_ns()
            result = cli_time(lang, args)
            row["cli"].append((time.perf_counter_ns() - start) / 1e6)
            assert json.loads(result) == ref
            row["cli_peak"].append(cli_peak(lang, args) or 0)
            start = time.perf_counter_ns()
            with client(lang) as c:
                row["start"].append((time.perf_counter_ns() - start) / 1e6)
                assert c.call(data) == ref
                call = compact(
                    {
                        "jsonrpc": "2.0",
                        "method": "tools/call",
                        "params": {"name": NAME, "arguments": data},
                    }
                )[:-1]
                for i in range(opts.warmup + opts.calls):
                    request = call + b',"id":' + str(1000 + i).encode() + b"}"
                    start = time.perf_counter_ns()
                    answer = c.wire(request)
                    elapsed = (time.perf_counter_ns() - start) / 1e6
                    assert answer
                    if i >= opts.warmup:
                        row["mcp"].append(elapsed)
                parsed = json.loads(answer)
                assert (
                    parsed["id"] == 1000 + i
                    and parsed["result"]["structuredContent"] == ref
                )
                row["bytes"] = len(
                    parsed["result"]["content"][0]["text"].encode("utf8")
                )
                row["peak"].append(peak_kib(c.p.pid) or 0)
    for lang, row in results.items():
        report[lang] = {
            "cli": stats(row["cli"]),
            "start": stats(row["start"]),
            "mcp": stats(row["mcp"]),
            "rps": round(1000 * len(row["mcp"]) / sum(row["mcp"]), 1),
            "peak_kib": max(row["peak"]) or None,
            "cli_peak_kib": max(row["cli_peak"]) or None,
            "text_bytes": row["bytes"],
        }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
