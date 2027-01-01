"""Local fixtures for cache integrity and the order-check subprocess boundary."""

import argparse
import contextlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import apsw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "order-check/checks"))
from preflight_cases import BASE, BODY, CASH, FAKE, SYMBOL, codes, payload

sys.path.insert(0, str(ROOT / "symbol-search/checks"))
import test_python as symbols
import cache_guard


def commands(name):
    folder = "order-check" if name.endswith("order-check") else "symbol-search"
    py = [sys.executable, "-B", str(ROOT / folder)]
    if args.python_dir:
        py = [str(args.python_dir / (name + suffix))]
    return (py, [str(args.rust_dir / (name + suffix))])


def invoke(command, home, options, *, env=None, data=b"", code=0, timeout=15):
    child_env = dict(os.environ, HOME=str(home), USERPROFILE=str(home),
                     TRADING_OPENAPI_HELPER_DIR=str(home / "no-helpers"), PYTHONUTF8="1")
    child_env.update(env or {})
    result = subprocess.run([*command, "--no-config", *options], env=child_env, cwd=home,
                            capture_output=True, input=data, timeout=timeout)
    if code is None:
        # Normal helper replies can still fail the KRX trading-hours check.
        assert result.returncode in (0, 1) and not result.stderr
        report = json.loads(result.stdout)
        assert report["ok"] is (result.returncode == 0)
        return report
    assert result.returncode == code, (command[0], options[0], code, result.returncode,
                                       result.stderr[:140])
    assert not (result.stdout if code == 2 else result.stderr)
    return json.loads(result.stderr if code == 2 else result.stdout)


def cache_cases(home):
    folder = home / ".hana-symbol"
    path = folder / "v1.sqlite3"
    with contextlib.closing(symbols.connect(folder)) as db:
        symbols.refresh(db, False, symbols.Fixture(), lambda: int(time.time()))
        ref = symbols.search(db, "005930")[0]
        assert db.execute("PRAGMA trusted_schema").fetchone() == (0,)
        assert db.execute("SELECT sqlite_version()").fetchone() == (apsw.sqlitelibversion(),)
    pristine = path.read_bytes()
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    with patch.object(apsw, "sqlitelibversion", return_value="3.53.9"):
        try:
            cache_guard.open_cache(path, readonly=True, timeout=250)
        except PermissionError:
            pass
        else:
            raise AssertionError("obsolete SQLite accepted")
    assert tuple(map(int, apsw.sqlitelibversion().split("."))) >= (3, 54, 0)
    search = ["search", "005930", "--offline", "--json"]
    options = ["check", "--url", CASH, "--body", "-", "--json", "--strict"]
    body = payload(dict(BODY, price=70000, symbol=ref["order_symbol"]))
    pairs = list(zip(commands("trading-openapi-symbol"), commands("trading-openapi-order-check")))

    def inspect(valid=False):
        for symbol, order in pairs:
            result = invoke(symbol, home, search, code=0 if valid else 2)
            if valid:
                assert result["results"][0]["order_symbol"] == ref["order_symbol"]
            else:
                assert result["error"] == "unsafe_cache"
            report = invoke(order, home, options, data=body, code=0 if valid else 1)
            row = report["results"][0]
            if valid:
                assert row["pricing"]["tick_size"] == "100"
            else:
                assert row["status"] == "review" and "cache_unavailable" in codes(row)
            assert report.get("lookup_count", 0) == 0 and not report["sent"]
            assert path.read_bytes() == pristine

    inspect(True)
    for name in cache_guard.FILES[1:]:
        aux = folder / name
        os.link(path, aux)
        inspect()
        aux.unlink()
        other = home / "aux"
        other.touch()
        os.link(other, aux)
        inspect()
        aux.unlink()
        other.unlink()
        if os.name != "nt":
            aux.symlink_to(home / "absent")
            inspect()
            aux.unlink()
    journal = folder / "v1.sqlite3-journal"
    journal.touch()
    for node in (folder, path, journal):
        if os.name == "nt":
            def acl(*options):
                subprocess.run([str(Path(os.environ["SystemRoot"]) / "System32/icacls.exe"),
                                str(node), *options], check=True, capture_output=True)
            acl("/grant", "*S-1-1-0:(W)")
            try:
                inspect()
            finally:
                acl("/remove:g", "*S-1-1-0")
        else:
            old = node.stat().st_mode
            node.chmod(0o777 if node == folder else 0o666)
            try:
                inspect()
            finally:
                node.chmod(old)
    journal.unlink()
    if os.name != "nt":
        for node in (path, folder):
            other = home / "saved"
            node.rename(other)
            node.symlink_to(other, target_is_directory=node == folder)
            try:
                inspect()
            finally:
                node.unlink()
                other.rename(node)
    inspect(True)
    print("X63-X66 cache OK. Python SQLite", apsw.sqlitelibversion(), flush=True)


def verify_cash_session(command, home, report, data):
    # The fixture is a KRX limit order. Replay the helper's exact KST time
    # without changing the machine clock or permitting real account queries.
    def replay(day, clock, code):
        snapshot = deepcopy(BASE)
        snapshot.update(as_of_date=day, as_of_time=clock)
        snapshot["responses"][0]["data"]["quote"].update(date=day, time=clock)
        source = home / "session.json"
        source.write_bytes(payload(snapshot))
        result = invoke(command, home, ["check", "--url", CASH, "--body", "-",
                        "--snapshot", str(source), "--json"], data=data, code=code)
        assert result["mode"] == "snapshot" and result["lookup_count"] == 0
        assert not result["sent"]
        return result["results"][0]

    opened = replay("20261229", "101500", 0)
    closed = replay("20261229", "203000", 1)
    assert opened["status"] == "pass" and not codes(opened)
    assert closed["status"] == "invalid" and "session_closed" in codes(closed)
    expected = replay(report["as_of_date"], report["as_of_time"], None)
    row = report["results"][0]
    assert codes(row) == codes(expected)
    assert codes(row) <= {"hours_review", "session_type", "session_closed"}
    assert row["status"] == expected["status"]
    assert report["ok"] == (row["status"] == "pass")
    assert row["preflight"]["instrument"]["listing"] == "normal"
    print("X92 KRX day/night and helper replay OK", command[0], row["status"], flush=True)


def helper_cases(command):
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        approved, alternative = home / "approved", home / "other"
        approved.mkdir(mode=0o700)
        alternative.mkdir(mode=0o700)
        options = ["check", "--url", CASH, "--body", "-", "--live",
                   "--profile", "preflight_case", "--json"]
        executable = "trading-openapi-secure"

        def program(folder, name, body):
            file = folder / name
            file.write_text("#!" + sys.executable + "\n" + body, encoding="utf8")
            file.chmod(0o700)
            return file

        marker = "from pathlib import Path\nPath(__file__).with_name('unexpected').touch()\n"
        for folder in (home, alternative):
            program(folder, executable, marker)
        env = dict(PATH=str(alternative), TRADING_OPENAPI_HELPER_DIR=str(approved),
                   CHECK_PRIVATE_VALUE="private-test", TRADING_OPENAPI_AUTH="test-only",
                   PYTHONSTARTUP=str(home / "unused"))
        data = payload(BODY)
        for raw in (str(home), "other", str(home / "missing")):
            report = invoke(command, home, options, data=data, code=1,
                            env=dict(env, TRADING_OPENAPI_HELPER_DIR=raw))
            assert "secure_missing" in codes(report["results"][0]) and report["lookup_count"] == 0
        program(approved, "trading-openapi-symbol", SYMBOL)
        fixture = approved / "sample.json"
        fixture.write_bytes(payload(BASE["responses"]))
        mode = approved / "mode"
        mode.write_text("normal")
        program(approved, executable, """
import os
from pathlib import Path
assert not (set(os.environ) & {"PYTHONPATH","PYTHONHOME","CHECK_PRIVATE_VALUE",
            "TRADING_OPENAPI_HELPER_DIR","TRADING_OPENAPI_AUTH","PYTHONSTARTUP"})
assert os.environ["PATH"] == "/usr/bin:/bin"
Path("clean").touch()
""" + FAKE)
        result = invoke(command, home, options, data=data, env=env, code=None)
        verify_cash_session(command, home, result, data)
        assert result["lookup_count"] == 4 and not result["sent"] and (approved / "clean").exists()
        assert not any((p / "unexpected").exists() for p in (home, alternative))
        program(approved, executable, """
import os, time, sys
from pathlib import Path
sys.stdin.buffer.read()
Path("pid").write_text(str(os.getpid()))
if Path("mode").read_text() == "large":
    sys.stdout.buffer.write(b"x" * (2 * 1024 * 1024 + 1))
    sys.stdout.buffer.flush()
time.sleep(90)
""")
        for kind in ("large", "timeout"):
            mode.write_text(kind)
            start = time.monotonic()
            report = invoke(command, home, options, data=data, env=env, code=1, timeout=60)
            elapsed = time.monotonic() - start
            assert "secure_failed" in codes(report["results"][0]) and not report["sent"]
            assert elapsed < 12 if kind == "large" else 44 <= elapsed < 57
            try:
                os.kill(int((approved / "pid").read_text()), 0)
            except ProcessLookupError:
                pass
            else:
                raise AssertionError("child still alive")
            print(command[0], kind, round(elapsed, 2), "s, child reaped", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rust-dir", type=Path, required=True)
    parser.add_argument("--python-dir", type=Path)
    parser.add_argument("--mock-helpers", action="store_true", help="POSIX, offline test host only")
    args = parser.parse_args()
    args.rust_dir = args.rust_dir.resolve(strict=True)
    if args.python_dir:
        args.python_dir = args.python_dir.resolve(strict=True)
    suffix = ".exe" if os.name == "nt" else ""
    with tempfile.TemporaryDirectory() as folder:
        cache_cases(Path(folder))
    if args.mock_helpers:
        assert os.name == "posix"
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(helper_cases, commands("trading-openapi-order-check")))
        print("X73-X76 OK")
