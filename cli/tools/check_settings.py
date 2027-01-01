"""Exercise per-tool settings in a temporary home. No accounts or network access."""

import argparse
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ["secure-request", "symbol-search", "order-check"]
ENTER = b"\r"
ESC = b"\x1b"
DOWN = b"\x1b[B"
RIGHT = b"\x1b[C"


def check_copies():
    for file in ("python/cache_guard.py", "rust/src/cache_guard.rs"):
        assert (ROOT / "symbol-search" / file).read_bytes() == (ROOT / "order-check" / file).read_bytes()
    # @rule 세 패키지를 개별 설치해도 설정 처리와 키보드 동작은 같아야 한다.
    for f in ("python/preferences.py", "rust/src/preferences.rs"):
        assert len({(ROOT / tool / f).read_bytes() for tool in TOOLS}) == 1


def run(command, *args, code=0, data=b""):
    p = subprocess.run(
        [*command, *args], check=False, input=data, capture_output=True, timeout=20
    )
    assert p.returncode == code, (command[0], args[:2], p.returncode, p.stderr[:150])
    if code == 2:
        return json.loads(p.stderr or p.stdout)["error"]
    return p.stdout


def show(command):
    return json.loads(run(command, "config", "show", "--json"))


def write(path, record):
    path.write_text(json.dumps(record), encoding="utf8")


def invalid_files(cmd, path, record):
    row = next(iter(record["values"]))
    valid = json.dumps(record)
    samples = [
        "",
        " " * 16385,
        valid[:-1] + ', "version":1}',
        valid.replace('"values": {', '"values": {"' + row + '":"bad",'),
        json.dumps(dict(record, tool="other")),
        json.dumps(dict(record, version=True)),
        json.dumps(dict(record, values={})),
        json.dumps(dict(record, values={**record["values"], row: "unexpected"})),
        json.dumps(dict(record, values={**record["values"], "allow_order": "on"})),
        json.dumps(dict(record, unknown=True)),
    ]
    for text in samples:
        path.write_text(text, encoding="utf8")
        assert run(cmd, "config", "show", code=2) == "invalid_settings"
        assert path.read_text(encoding="utf8") == text
    path.unlink()
    if os.name == "posix":
        other = path.with_suffix(".original")
        write(other, record)
        path.symlink_to(other)
        assert run(cmd, "config", "show", code=2) == "unsafe_settings"
        path.unlink()
        os.link(other, path)
        assert run(cmd, "config", "show", code=2) == "unsafe_settings"
        path.unlink()
        other.unlink()


def check_secure(cmd, path, record):
    raw = record["values"]
    raw.update(
        mode="async",
        jobs="3",
        format="jsonl",
        sign="required",
        seconds="30",
        max_events="50",
        reconnect="off",
    )
    write(path, record)
    assert show(cmd)["values"] == raw
    assert not show(cmd + ["--profile", "another"])["saved"]
    assert (
        run(cmd, "--profile", "../invalid", "config", "show", code=2)
        == "invalid_profile"
    )
    bulk = [
        "request",
        "--batch",
        ROOT / "secure-request/bulk.example.json",
        "--dry-run",
    ]
    results = [json.loads(line) for line in run(cmd, *bulk).splitlines()]
    assert len(results) == 2 and all(r["dry_run"] and not r["signed"] for r in results)
    overridden = json.loads(
        run(cmd, *bulk, "--mode", "sync", "--format", "json", "--sign", "all")
    )
    assert all(r["signed"] for r in overridden)
    assert json.loads(run(cmd, "--no-config", *bulk)) == overridden
    # @edge 주문 승인을 설정으로 전달할 수 없으며, 필수 서명은 해제할 수 없다.
    order = [
        "request",
        "--url",
        "/v1/domestic/stocks/orders/create",
        "--body",
        ROOT / "order-check/example.json",
        "--dry-run",
    ]
    assert json.loads(run(cmd, *order))["signed"]
    stream = [
        "stream",
        "--batch",
        ROOT / "secure-request/streams.example.json",
        "--dry-run",
    ]
    assert json.loads(run(cmd, *stream, "--seconds", "2"))["count"] == 5
    assert run(cmd, "stream", "--list") == run(cmd, "--no-config", "stream", "--list")
    assert not (Path.home() / ".hana-secure-v1").exists()


def check_symbol(cmd, path, record):
    sys.path.insert(0, str(ROOT / "symbol-search/checks"))
    from test_python import Fixture, connect, refresh

    cache = Path.home() / ".hana-symbol"
    with contextlib.closing(connect(cache)) as db:
        refresh(db, False, Fixture(), lambda: int(time.time()))
    raw = record["values"]
    raw.update(asset="kr-stock", limit="1", offline="on", output="json")
    write(path, record)
    assert len(json.loads(run(cmd, "search", "삼성", "--offline"))["results"]) == 1
    assert (
        len(
            json.loads(run(cmd, "search", "삼성", "--offline", "--limit", "4"))[
                "results"
            ]
        )
        == 4
    )
    assert (
        len(
            json.loads(run(cmd, "preview", "--offline", data="삼성\n".encode()))[
                "results"
            ]
        )
        == 4
    )
    assert not json.loads(run(cmd, "search", "AAPL", "--offline"))["results"]
    assert json.loads(
        run(cmd, "search", "AAPL", "--asset", "global-stock", "--offline")
    )["results"]
    assert json.loads(run(cmd, "--no-config", "search", "AAPL", "--offline", "--json"))[
        "results"
    ]
    raw.update(exact="on")
    write(path, record)
    assert not json.loads(run(cmd, "search", "삼성전쟈", "--offline"))["results"]


def check_order(cmd, path, record):
    raw = record["values"]
    raw.update(strict="on", product="210", output="json")
    write(path, record)
    assert all(row["product"] in (None, "210") for row in json.loads(run(cmd, "list")))
    assert any(
        row["product"] == "010"
        for row in json.loads(run(cmd, "list", "--product", "010"))
    )
    example = json.loads((ROOT / "order-check/batch.example.json").read_bytes())[2]
    sample = json.dumps([example]).encode()
    result = json.loads(run(cmd, "check", "--batch", "-", data=sample, code=1))
    assert result["review"] == 1 and result["invalid"] == 0 and not result["sent"]
    assert not result["ok"]
    assert dict(result, ok=True) == json.loads(
        run(cmd, "--no-config", "check", "--batch", "-", "--json", data=sample)
    )


def settings_cases(cmd, other, schema, path):
    tool = schema["tool"]
    help_text = run(cmd, "--help").decode()
    assert "config" in help_text and tool in help_text
    assert run(cmd, "config", code=2) == "terminal_required"
    assert run(cmd, "config", "unknown", code=2) == "usage"
    initial = show(cmd)
    assert initial == json.loads(run(cmd, "/config", "--json"))
    assert initial["tool"] == tool and not initial["saved"]
    assert not path.exists()
    fields = [r for tab in schema["tabs"] for r in tab["rows"] if "choices" in r]
    assert initial["values"] == {r["id"]: r["choices"][0][0] for r in fields}
    assert len(fields) == len(initial["values"])
    assert not any(
        r["option"]
        in {
            "--profile",
            "--allow-order",
            "--url",
            "--body",
            "--batch",
            "--yes",
            "--force",
        }
        for r in fields
    )
    record = {k: initial[k] for k in ("version", "tool", "values")}
    record["tool"] = schema.get("storage_id", tool)
    path.parent.mkdir(exist_ok=True)
    invalid_files(cmd, path, record)
    {
        "trading-openapi-secure": check_secure,
        "trading-openapi-order-check": check_order,
        "trading-openapi-symbol": check_symbol,
    }[tool](cmd, path, record)
    saved = show(cmd)
    assert saved["saved"]
    # On Windows this also compares both readers without requiring a PTY.
    before = path.read_bytes()
    assert show(other) == saved and path.read_bytes() == before
    path.unlink()


def terminal(cmd, steps, expected=0, size=(24, 96)):
    import fcntl
    import pty
    import select
    import signal
    import struct
    import termios

    pid, fd = pty.fork()
    if not pid:
        fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", *size, 0, 0))
        os.environ.update(TERM="xterm-256color", NO_COLOR="1")
        os.environ.pop("LINES", None)
        os.environ.pop("COLUMNS", None)
        os.execv(cmd[0], [*cmd, "config"])
    output = bytearray()
    try:
        deadline = time.monotonic() + 12
        cursor = 0
        while time.monotonic() < deadline:
            if not select.select([fd], [], [], 0.1)[0]:
                continue
            try:
                data = os.read(fd, 16384)
            except OSError:
                break
            if not data:
                break
            output += data
            if steps and steps[0][0].encode() in output[cursor:]:
                _, keys = steps.pop(0)
                cursor = len(output)
                if callable(keys):
                    keys = keys()
                os.write(fd, keys)
        assert time.monotonic() < deadline, "terminal timeout"
        _, status = os.waitpid(pid, 0)
        pid = 0
        assert not steps, (cmd[0], steps[0][0])
        assert os.waitstatus_to_exitcode(status) == expected, (
            cmd[0],
            status,
            output[-120:],
        )
        assert b"\x1b[?25h" in output and b"\x1b[?1049l" in output
        assert b"\x1b[1;36m" not in output
        assert termios.tcgetattr(fd)[3] & termios.ECHO
        return output
    finally:
        os.close(fd)
        if pid:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)


def screen_cases(cmd, other, schema, path):
    first = schema["tabs"][0]["rows"][0]
    value = first["choices"][1][0]
    start = schema["tool"] + "  ·  " + schema["title"] + " 환경설정"
    changed = "변경 1건"
    review = "저장 전 확인"
    terminal(cmd, [("창을 넓혀 주세요", RIGHT + b"s" + ENTER + ESC)], size=(7, 28))
    assert not path.exists()
    terminal(cmd, [(start, RIGHT), (changed, b"s"), (review, ESC), (changed, ESC)])
    assert not path.exists()
    terminal(cmd, [(start, b"\x03")], 130)
    if len(schema["tabs"]) > 1:
        terminal(cmd, [(start, b"\t"), ("[" + schema["tabs"][1]["label"] + "]", ESC)])
    terminal(
        cmd,
        [
            (start, ENTER),
            ("Enter 적용", DOWN + ENTER),
            (changed, b"s"),
            (review, ENTER),
        ],
    )
    doc = json.loads(path.read_bytes())
    assert (
        set(doc) == {"tool", "version", "values"}
        and doc["tool"] == schema.get("storage_id", schema["tool"])
        and doc["values"][first["id"]] == value
    )
    assert show(other)["values"] == doc["values"]
    assert path.stat().st_mode & 0o077 == 0

    def concurrent_save():
        path.unlink()
        return ENTER

    conflict = terminal(
        cmd, [(start, b"r"), (changed, b"s"), (review, concurrent_save)], 2
    )
    assert b"settings_changed" in conflict and not path.exists()
    write(path, doc)
    terminal(other, [(start, b"r"), (changed, b"s"), (review, ENTER)])
    assert show(cmd)["values"][first["id"]] == first["choices"][0][0]
    assert not list(path.parent.glob(".write-*"))
    path.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument(
        "--rust-dir",
        type=Path,
        help="Directory containing the three Rust release binaries",
    )
    options.add_argument("--python-only", action="store_true")
    parser.add_argument(
        "--python-dir", type=Path, help="Directory containing the three installed Python entry points"
    )
    params = parser.parse_args()
    check_copies()
    for tool in TOOLS:
        root = ROOT / tool
        schema = json.loads((root / "config.schema.json").read_bytes())
        name = schema["tool"]
        exe = name + (".exe" if os.name == "nt" else "")
        if params.python_dir:
            commands = [[str((params.python_dir / exe).resolve(strict=True))]]
        else:
            commands = [[sys.executable, "-B", str(root)]]
        if not params.python_only:
            binary = (params.rust_dir or root / "target/release") / exe
            assert binary.is_file(), binary
            commands.append([str(binary.resolve())])
        for n, cmd in enumerate(commands):
            with tempfile.TemporaryDirectory() as home:
                os.environ.update(
                    HOME=home,
                    USERPROFILE=home,
                    PYTHONUTF8="1",
                    PYTHONDONTWRITEBYTECODE="1",
                )
                path = (
                    Path(home)
                    / ".hana-cli"
                    / (
                        schema.get("storage_id", name)
                        + (".default" if tool == "secure-request" else "")
                        + ".json"
                    )
                )
                other = commands[(n + 1) % len(commands)]
                settings_cases(cmd, other, schema, path)
                if os.name == "posix":
                    screen_cases(cmd, other, schema, path)
                print(
                    name,
                    ("Python", "Rust")[n],
                    "settings OK",
                    "PTY OK" if os.name == "posix" else "",
                    flush=True,
                )


if __name__ == "__main__":
    main()
