"""Both binaries read the same local index, then build it independently from ZIP fixtures."""

import argparse
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))
from cache import DAY, connect, refresh
from test_python import ROOT, Fixture, archive, row

QUERIES = [
    "삼성전자",
    "삼성전",
    "ㅅㅅㅈㅈ",
    "삼성전쟈",
    "삼성잔자",
    "삼전",
    "하이닉스",
    "ㅎㅇㄴㅅ",
    "SK 하이닉스",
    "네이버",
    "035420",
    "AAPL",
    "NSaapl",
    "에플",
    "애플",
    "NVIDA",
    "NVDA",
    "엔비디야",
    "BRK.B",
    "ESH7",
    "ESH27",
    "미니 S&P 500",
    "원달러",
    "0000D0",
    "1234",
    "예시",
    "?",
    "ZZYZZX",
]


def read_index(directory):
    with contextlib.closing(connect(directory, True)) as db:
        state = db.execute("SELECT total,revision FROM stamp").fetchone()
        instruments = [
            json.loads(x[0])
            for x in db.execute("SELECT payload FROM instrument ORDER BY id")
        ]
        terms = list(
            db.execute("SELECT term,id,kind,priority,n FROM terms ORDER BY term,id")
        )
        return state, instruments, terms


def invoke(cmd, home, params, stdin="", expected=0):
    r = subprocess.run(
        cmd + ["--no-config", *params, "--cache-dir", str(home)],
        input=stdin.encode(),
        capture_output=True,
        timeout=90,
    )
    assert r.returncode == expected, (
        params,
        r.returncode,
        r.stderr.decode("utf8", "replace")[:300],
    )
    return [
        json.loads(line)
        for line in (r.stdout if not expected else r.stderr).splitlines()
    ]


def check(binary, tests):
    cmds = [[sys.executable, "-B", str(ROOT / "python/trading_openapi_symbol.py")], [str(binary)]]
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        py, rs = d / "from-python", d / "from-rust"
        remote = Fixture()
        for name, body in remote.data.items():
            (d / (name + ".cod.zip")).write_bytes(body)
        now = int(time.time())
        with contextlib.closing(connect(py)) as db:
            refresh(db, False, remote, lambda: now)
        env = dict(
            os.environ,
            SYMBOL_FIXTURES=str(d),
            SYMBOL_CHECK_DIR=str(rs),
            SYMBOL_SAMPLE_TIME=str(now),
        )
        subprocess.run(
            [str(tests), "--exact", "tests::local_index", "--ignored"],
            check=True,
            env=env,
            timeout=90,
        )
        assert read_index(py) == read_index(rs)
        seq = "\n".join(QUERIES) + "\n"
        ref = None
        for home in (py, rs):
            for cmd in cmds:
                result = invoke(cmd, home, ["preview", "--json", "--offline"], seq)
                if ref is None:
                    ref = result
                assert result == ref and len(result) == len(QUERIES)
                assert result[0]["results"][0]["quote_symbol"] == "005930"
                assert result[3]["results"][0]["match"] == "fuzzy"
                assert all(len(v.get("results", [])) <= 4 for v in result)
                assert (
                    result[-2]["error"] == "invalid_query" and not result[-1]["results"]
                )
                checked = invoke(cmd, home, ["update", "--json"])[0]["cache"]
                assert (
                    checked["downloads"]
                    == checked["header_probes"]
                    == checked["head_requests"]
                    == 0
                )
                one = invoke(
                    cmd,
                    home,
                    [
                        "search",
                        "1234",
                        "--market",
                        "ts",
                        "--exact",
                        "--json",
                        "--offline",
                    ],
                )[0]
                assert (
                    len(one["results"]) == 1
                    and one["results"][0]["market_code"] == "TS"
                )
                assert (
                    invoke(cmd, home, ["search", "a", "--limit", "0"], expected=2)[0][
                        "error"
                    ]
                    == "invalid_limit"
                )
                assert (
                    invoke(cmd, d / "empty", ["search", "a", "--offline"], expected=2)[
                        0
                    ]["error"]
                    == "cache_missing"
                )
        print("Equal independent indices. Equal preview rows:", 4 * len(QUERIES))

        # @rule 같은 시각에 만든 두 캐시에서 24시간이 지난 뒤 변경된 ETF 명부만 교체한다.
        newer = archive("etfcode", row(49, (0, "123456="), (7, "신규 펀드")))
        (d / "etfcode.cod.zip").write_bytes(newer)
        remote.data["etfcode"] = newer
        remote.tags["etfcode"] = "v2"
        with contextlib.closing(connect(py)) as db:
            updated = refresh(db, False, remote, lambda: now + DAY)
            assert updated["downloads"] == 1
        subprocess.run(
            [str(tests), "--exact", "tests::local_update", "--ignored"],
            check=True,
            env=env,
            timeout=90,
        )
        assert read_index(py) == read_index(rs)
        for home, cmd in zip((rs, py), cmds):
            found = invoke(
                cmd, home, ["search", "신규펀드", "--offline", "--exact", "--json"]
            )[0]
            assert [r["quote_symbol"] for r in found["results"]] == ["123456"]
        print("Both implementations refreshed only the changed ETF master at 24 hours.")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("tests", type=Path)
    args = p.parse_args()
    check(args.binary.resolve(), args.tests.resolve())
