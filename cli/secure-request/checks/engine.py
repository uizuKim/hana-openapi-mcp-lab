"""Exercise the single trading-openapi-secure binary and its local IPC without broker calls."""

import argparse
import io
import json
import math
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from functools import lru_cache

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
from engine_access import EngineGrants


def provision(process, grants):
    process.stdin.write(grants.start_input)
    process.stdin.close()
    process.stdin = None



@lru_cache(maxsize=1)
def windows_sid():
    identity = subprocess.check_output(
        [str(Path(os.environ["SystemRoot"]) / "System32/whoami.exe"), "/user", "/fo", "csv", "/nh"],
        timeout=5, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return re.search(rb"S-1-(?:\d+-)+\d+", identity).group().decode("ascii")


def windows_pipe(profile):
    import _winapi
    import msvcrt

    path = rf"\\.\pipe\hana-engine-v1-{windows_sid()}-{profile}"
    # CRT open() maps a busy pipe to EINVAL. Only retry ERROR_PIPE_BUSY at
    # connection time, matching the Rust client. Never resend a command.
    for attempt in range(50):
        try:
            handle = _winapi.CreateFile(path, _winapi.GENERIC_READ | _winapi.GENERIC_WRITE,
                                        0, 0, _winapi.OPEN_EXISTING, 0, 0)
            break
        except OSError as exc:
            if exc.winerror != _winapi.ERROR_PIPE_BUSY or attempt == 49:
                raise
            time.sleep(0.01)
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
    except OSError:
        _winapi.CloseHandle(handle)
        raise
    return os.fdopen(fd, "r+b", buffering=0)


@contextmanager
def local_client(profile, home):
    """Local test client. Send only public fixture data on this connection."""
    if sys.platform == "win32":
        with windows_pipe(profile) as pipe, io.BufferedRWPair(pipe, pipe) as stream:
            yield stream
    else:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(5)
            sock.connect(str(Path(home) / ".hana-secure-v1" / f"engine-{profile}.sock"))
            with sock.makefile("rwb") as stream:
                yield stream


def check_persistent_client(stream, run, args, bench):
    sample = json.loads((ROOT / "checks/signature.json").read_bytes())
    command = [*args, "request", "--url", sample["path"], "--body", "-", "--dry-run"]
    body = sample["body"].encode()
    expected = run(command, body)
    assert expected["order"] and expected["dry_run"]
    preview = json.dumps({"op": "preview", "url": sample["path"], "input": sample["body"]}).encode()

    def exchange(data):
        stream.write(data + b"\n")
        stream.flush()
        return json.loads(stream.readline())

    assert exchange(b'{"op":"status"}')["subscriptions"] == []
    assert exchange(preview) == expected
    assert exchange(preview) == expected
    if not bench:
        return
    samples = {"cli_process": [], "persistent_ipc": []}
    for i in range(34):
        for kind in (list(samples) if i % 2 == 0 else list(reversed(samples))):
            before = time.perf_counter_ns()
            result = run(command, body) if kind == "cli_process" else exchange(preview)
            elapsed = time.perf_counter_ns() - before
            assert result == expected
            if i >= 3:
                samples[kind].append(elapsed)
    report = {"operation": "order_preview_only", "runs": 31, "warmup": 3, "platform": sys.platform}
    for kind, values in samples.items():
        values.sort()
        report[kind] = {
            "p50_ms": values[len(values) // 2] / 1e6,
            "p95_ms": values[math.ceil(0.95 * len(values)) - 1] / 1e6,
        }
    print(json.dumps(report))


def verify(cli, bench=False):
    profile = "ipc-test-" + secrets.token_hex(5)
    with tempfile.TemporaryDirectory() as root:
        env = dict(os.environ, HOME=root, USERPROFILE=root)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        args = [cli, "--profile", profile]
        start = [*args, "engine", "start"]

        def run(cmd, payload=None, expected=0, stderr=False):
            r = subprocess.run(
                cmd, input=payload, capture_output=True, timeout=10,
                env=env, creationflags=flags,
            )
            assert r.returncode == expected, (cmd, r.returncode, r.stdout, r.stderr)
            return json.loads(r.stderr if stderr else r.stdout)

        channels = run([*args, "fills", "--list"])["channels"]
        assert len(channels) == 5
        for row in channels:
            check = run([*args, "fills", "--channel", row["channel"], "--dry-run"])
            assert check["product"] == row["product"] and check["event_type"] == "ORDER_FILLED"
        assert run([*args, "fills", "--channel", "domestic.stocks.trades.krx", "--dry-run"],
                   expected=2, stderr=True)["error"] == "channel_not_allowed"
        assert run([*start, "--allow-order"], expected=2)["error"] == "terminal_required"
        assert run([*start, "--invalid"], expected=2)["error"] == "usage"
        grants = EngineGrants({"operator": ["stop"], "reader": ["read"]})
        process = subprocess.Popen(
            [*start, "--grants-stdin"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=env, creationflags=flags,
        )
        try:
            provision(process, grants)
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise AssertionError(process.communicate())
                r = subprocess.run([*args, "engine", "status"], capture_output=True,
                                   timeout=5, env=env, creationflags=flags)
                if r.returncode == 0:
                    break
                time.sleep(0.05)
            assert r.returncode == 0, (r.stdout, r.stderr)
            status = json.loads(r.stdout)
            assert status == {"ok": True, "orders_enabled": False, "profile": profile,
                              "subscriptions": []}
            assert run(start, expected=2)["error"] == "engine_already_running"
            assert run([cli, "--no-config", *args[1:], "engine", "status"]) == status
            assert run([cli, "--profile", profile + "x", "engine", "status"],
                       expected=2)["error"] == "engine_unavailable"
            with local_client(profile, root) as stream:
                check_persistent_client(stream, run, args, bench)
            body = (ROOT / "mixed.example.json").read_bytes()
            request = [*args, "request", "--batch", "-", "--mode", "async", "--jobs", "4", "--dry-run"]
            assert run([*request, "--engine"], body) == run(request, body)
            assert run([*args, "engine", "status"]) == status
            with local_client(profile, root) as stream:
                grants.authenticate("reader", stream)
                stream.write(b'{"op":"stop"}\n')
                stream.flush()
                assert json.loads(stream.readline())["error"] == "permission_denied"
            assert run([*args, "engine", "stop"], expected=1)["error"] == "permission_denied"
            assert run([*request, "--engine", "--auth-stdin"], grants.cli_input("reader", body)) == run(request, body)
            assert run([*args, "engine", "stop", "--auth-stdin"], grants.cli_input("operator"))["event"] == "stopping"
            assert process.wait(timeout=10) == 0
            assert run([*request, "--engine"], body, expected=2)["error"] == "engine_unavailable"
        finally:
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=5)
    print("trading-openapi-secure engine start/status/stop and local IPC OK (offline)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("cli", type=Path)
    parser.add_argument("--bench", action="store_true")
    options = parser.parse_args()
    verify(str(options.cli.resolve()), options.bench)
