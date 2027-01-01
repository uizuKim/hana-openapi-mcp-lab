"""trading-openapi-symbol CLI. Search and interactive preview use the same ranking function."""

import contextlib
import json
import os
import re
import shutil
try:
    from apsw import Error as DatabaseError
except ImportError:
    DatabaseError = ImportError

import sys
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

from build_info import show_version
from cache import connect, refresh
from instruments import ASSETS, Problem
from preferences import SettingsError, prepare
from search import normalize, search

HELP = """trading-openapi-symbol search QUERY [--limit 1..100] [--exact] [--asset TYPE] [--market CODE]
trading-openapi-symbol preview [--asset TYPE] [--market CODE]
trading-openapi-symbol update
trading-openapi-symbol status
trading-openapi-symbol config [show [--json]]    검색 조건과 출력 형식 설정
trading-openapi-symbol --version | -V [--json]  버전과 빌드 기준일(KST) 표시
trading-openapi-symbol --no-config COMMAND       저장한 기본값 건너뛰기
Options: --json --offline --cache-dir PATH
Assets: kr-stock kr-etf kr-index kr-future kr-option global-stock global-future fx indicator
Examples: trading-openapi-symbol search 삼성전자 | trading-openapi-symbol search AAPL --market NS
Preview shows up to four hits. For JSON Lines, pipe one query per line.
Update checks at most once per 24 hours. Status reads only the local cache."""

KST = timezone(timedelta(hours=9))
MATCH = {"exact": "일치", "prefix": "앞부분", "contains": "포함", "fuzzy": "유사"}
NAMES = {
    "kr-stock": "국내주식",
    "kr-etf": "ETF",
    "kr-index": "업종지수",
    "kr-future": "국내선물",
    "kr-option": "국내옵션",
    "global-stock": "해외주식",
    "global-future": "해외선물",
    "fx": "환율",
    "indicator": "지표",
}


def args(argv):
    if not argv or argv[0] not in ("search", "preview", "update", "status"):
        raise Problem("usage")
    op = argv[0]
    opts = {}
    i = 1
    while i < len(argv):
        a = argv[i]
        i += 1
        if not a.startswith("--") and op == "search" and "query" not in opts:
            opts["query"] = a
            continue
        key = a[2:].replace("-", "_")
        if not a.startswith("--") or "_" in a or key in opts:
            raise Problem("usage")
        if key in ("offline", "json") or (key == "exact" and op == "search"):
            opts[key] = True
        elif (
            key == "cache_dir"
            or (op in ("search", "preview") and key in ("asset", "market"))
            or (op == "search" and key == "limit")
        ):
            if i >= len(argv) or not argv[i] or argv[i].startswith("--"):
                raise Problem("usage")
            opts[key] = argv[i]
            i += 1
        else:
            raise Problem("usage")
    if op == "search" and (
        len(opts.get("query", "")) > 128
        or not 1 <= len(normalize(opts.get("query", ""))) <= 64
    ):
        raise Problem("invalid_query")
    if "asset" in opts and opts["asset"] not in ASSETS:
        raise Problem("invalid_asset")
    if "market" in opts:
        if not re.fullmatch("[a-zA-Z0-9]{1,12}", opts["market"]):
            raise Problem("invalid_market")
        opts["market"] = opts["market"].upper()
    if not re.fullmatch("[1-9][0-9]?|100", opts.get("limit", "4")):
        raise Problem("invalid_limit")
    if op == "update" and opts.get("offline"):
        raise Problem("usage")
    return op, opts


def stamp(t):
    return datetime.fromtimestamp(t, KST).strftime("%Y-%m-%d %H:%M:%S KST")


def human(row):
    asset = NAMES[row["asset"]]
    m = (
        row["market_name"]
        if row["asset"] == "global-stock"
        else "/".join(row["venues"])
    )
    code = row["quote_symbol"]
    side = row["order_symbol"]
    label = row["name"]
    if row["asset"] == "global-future":
        label += f" {row['name_en']}"
    parts = [label, f"{asset} {m}", f"시세 {code}"]
    if row["asset"] == "global-stock":
        parts.append("구독 " + row["stream_key"])
    if side:
        parts.append("주문 " + side)
    parts.append(MATCH[row["match"]])
    return " · ".join(parts)


def emit(obj):
    print(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), flush=True)


def columns(c):
    return 2 if unicodedata.east_asian_width(c) in "WF" else 1


def fit(line, width):
    used = 0
    out = []
    for c in line:
        used += columns(c)
        if used > width:
            break
        out.append(c)
    return "".join(out)


def preview_line(n, row, width):
    # @edge 종목코드를 중간에 자르면 다른 종목으로 오인할 수 있다. 좁은 창에서는 이름만 줄인다.
    prefix = f"{n}. "
    full = prefix + human(row)
    if fit(full, width) == full:
        return full
    market = "/".join(row["venues"])
    code = row["quote_symbol"]
    name = row["name"]
    key = f"{market} {code}"
    for tail in (f" · {key} · {MATCH[row['match']]}", f" · {key}"):
        room = width - len(prefix) - sum(map(columns, tail))
        if fit(name, room) == name:
            return prefix + name + tail
        if room >= 8:
            return prefix + fit(name, room - 1) + "…" + tail
    for line in (prefix + key, key, code):
        if len(line) <= width:
            return line
    return "…" if width else ""


@contextlib.contextmanager
def keys():
    if os.name == "nt":
        import ctypes
        import msvcrt

        kernel = ctypes.WinDLL("kernel32")
        mode = ctypes.c_ulong()
        handle = ctypes.c_void_p(msvcrt.get_osfhandle(sys.stdout.fileno()))
        if not kernel.GetConsoleMode(
            handle, ctypes.byref(mode)
        ) or not kernel.SetConsoleMode(handle, mode.value | 4):
            raise Problem("terminal_unavailable")

        def read():
            c = msvcrt.getwch()
            if c in ("\0", "\xe0"):
                msvcrt.getwch()
                return ""
            return c

        try:
            yield read
        finally:
            kernel.SetConsoleMode(handle, mode.value)
    else:
        import termios
        import tty

        fd = sys.stdin.fileno()
        saved = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            yield lambda: sys.stdin.read(1)
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, saved)


def interactive(lookup):
    """@rule 직접 입력할 때만 화면을 갱신한다. 파이프에는 터미널 제어 문자를 쓰지 않는다."""
    q = ""
    with keys() as read:
        print("종목명·초성·코드로 검색합니다. Enter 또는 Esc로 닫습니다.")
        print("\n" * 4 + "\x1b[4A", end="")
        try:
            while True:
                w = max(1, shutil.get_terminal_size().columns - 2)
                results = lookup(q) if normalize(q) else []
                lines = [preview_line(n, r, w) for n, r in enumerate(results, 1)]
                if q and not results:
                    lines = [fit("일치하는 종목이 없습니다.", w)]
                lines.extend([""] * (4 - len(lines)))
                prompt = fit("> " + q, w)
                print(
                    "\r\x1b[2K"
                    + prompt
                    + "".join("\n\r\x1b[2K" + line for line in lines)
                    + "\x1b[4A\r"
                    + prompt,
                    end="",
                    flush=True,
                )
                c = read()
                if c in ("\r", "\n", "\x03", "\x1b", "\x04"):
                    break
                if c in ("\x08", "\x7f"):
                    q = q[:-1]
                elif c and c.isprintable() and len(q) < 64:
                    q += c
        finally:
            print("\x1b[4B\r")


def main(argv):
    if show_version(argv):
        return 0
    if argv in ([], ["--help"], ["-h"]):
        print(HELP)
        return 0
    try:
        argv = prepare(argv)
    except SettingsError as exc:
        raise Problem(exc.args[0]) from None
    if argv is None:
        return 0
    op, o = args(argv)
    offline = bool(o.get("offline") or op == "status")
    directory = (
        Path(o["cache_dir"]) if "cache_dir" in o else Path.home() / ".hana-symbol"
    )
    with contextlib.closing(connect(directory, offline)) as db:
        info = refresh(db, offline=offline)
        if info["stale"]:
            print(
                f"이전 마스터를 사용합니다. 마지막 확인 {stamp(info['checked_at'])} ({info.get('warning', 'stale')})",
                file=sys.stderr,
            )
        if op in ("update", "status"):
            if o.get("json"):
                if op == "status":
                    info["sources"] = [
                        {
                            "file": s + ".cod.zip",
                            "last_modified": m,
                            "checked_at": c,
                            "zip_bytes": n,
                        }
                        for s, m, c, n in db.execute(
                            "SELECT source,modified,checked,size FROM archives ORDER BY source"
                        )
                    ]
                emit({"ok": "warning" not in info, "cache": info})
            else:
                print(
                    f"{info['total']:,}개 종목·지표  ·  파일 {info['files']}개  ·  다운로드 {info['downloads']}개"
                )
                print(
                    "마지막 확인",
                    stamp(info["checked_at"]),
                    "\n다음 확인",
                    stamp(info["next_check_at"]),
                )
            return int("warning" in info)

        def lookup(q):
            db.execute("BEGIN")
            try:
                return search(
                    db,
                    q,
                    int(o.get("limit", "4")),
                    o.get("asset"),
                    o.get("market"),
                    o.get("exact", False),
                )
            finally:
                db.execute("ROLLBACK")

        def answer(q):
            results = lookup(q)
            if o.get("json") or op == "preview":
                emit({"ok": True, "query": q, "results": results, "cache": info})
            else:
                print(f"마스터 확인 {stamp(info['checked_at'])}  ·  {len(results)}건")
                for i, r in enumerate(results, 1):
                    print(f"{i}. {human(r)}")
                if not results:
                    print("일치하는 종목이 없습니다.")

        if op == "search":
            answer(o["query"])
        elif sys.stdin.isatty() and sys.stdout.isatty() and not o.get("json"):
            interactive(lookup)
        else:
            for line in sys.stdin:
                if line.strip():
                    try:
                        answer(line.rstrip("\r\n"))
                    except Problem as exc:
                        emit({"ok": False, "error": exc.code})
        return 0


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if not stream.isatty():
            stream.reconfigure(encoding="utf8")
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
    except BrokenPipeError:
        sys.exit(1)
    except Problem as error:
        print(
            json.dumps({"ok": False, "error": error.code, "source": error.source}),
            file=sys.stderr,
        )
        sys.exit(2)
    except (OSError, DatabaseError, UnicodeError, ValueError):
        print(
            '{"ok":false,"error":"cache_or_input_error","source":null}', file=sys.stderr
        )
        sys.exit(2)
