"""Named read-only queries through trading-openapi-secure, or strictly matched local responses."""

import json
import os
import re
import queue
import signal
import subprocess
import sysconfig
import threading
from decimal import Decimal
from pathlib import Path
from time import monotonic, time

from cache_guard import check_node, open_cache, prepare_cache, trusted_dir
from market_session import RULE
from order_input import (
    CATALOG,
    LIMIT,
    FractionLiteral,
    Problem,
    day,
    invalid_number,
    parse_json,
    read_json,
    resolve,
)


def decimal_text(value):
    if not value:
        return "0"
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def numeric(value):
    # @rule 현재가·가격제한은 문자열, 계좌 조회는 JSON 숫자다. 빈 값과 0을 구분한다.
    if isinstance(value, str):
        if len(value) > 48 or not re.fullmatch(r"-?[0-9]+(?:[.][0-9]+)?", value):
            return None
        value = Decimal(value)
    return value if not invalid_number(value) else None


def encode(value):
    if isinstance(value, Decimal):
        if invalid_number(value):
            raise Problem("snapshot_invalid")
        return decimal_text(value)
    if isinstance(value, dict):
        return (
            "{"
            + ",".join(encode(k) + ":" + encode(value[k]) for k in sorted(value))
            + "}"
        )
    if isinstance(value, list):
        return "[" + ",".join(map(encode, value)) + "]"
    return json.dumps(value, ensure_ascii=False)


def master_index(rows):
    # @source https://developers.hanaw.com/apis/symbol-master
    # @rule 우선주와 해외선물은 주문코드 일부를 잘라 시세코드로 쓸 수 없다.
    index = {}
    for row in rows:
        if not isinstance(row, dict):
            raise Problem("snapshot_invalid")
        order = row.get("order_symbol")
        quote = row.get("quote_symbol")
        asset = row.get("asset")
        venues = row.get("venues")
        if not (
            isinstance(order, str)
            and re.fullmatch("[A-Za-z0-9]{1,20}", order)
            and isinstance(quote, str)
            and re.fullmatch("[A-Za-z0-9]{1,20}", quote)
            and isinstance(asset, str)
            and asset in RULE["master_assets"]
            and isinstance(venues, list)
            and venues
            and all(isinstance(v, str) and v for v in venues)
        ):
            raise Problem("snapshot_invalid")
        group, length = RULE["master_assets"][asset]
        if (length and len(quote) != length) or (group, order) in index:
            raise Problem("snapshot_invalid")
        index[group, order] = row
    return index


def local_symbols(keys):
    if not keys:
        return {}
    exe = executable("trading-openapi-symbol")
    if not exe:
        return {}
    names = sorted(
        {order for group, order in keys if re.fullmatch("[A-Za-z0-9]{1,20}", order)}
    )
    index = {}
    for i in range(0, len(names), 100):
        batch = names[i : i + 100]
        try:
            raw = exchange(
                exe,
                ["--no-config", "preview", "--offline", "--json"],
                ("\n".join(batch) + "\n").encode(),
            )
            replies = [parse_json(x) for x in raw.splitlines()]
            if len(replies) != len(batch):
                continue
            for sym, item in zip(batch, replies):
                if (
                    not isinstance(item, dict)
                    or item.get("ok") is not True
                    or item.get("query") != sym
                    or not isinstance(item.get("results"), list)
                    or not isinstance(item.get("cache"), dict)
                    or item["cache"].get("stale") is not False
                ):
                    continue
                # @edge 미리보기의 유사 검색 결과와 오래된 캐시는 사용하지 않는다.
                rows = [
                    r
                    for r in item["results"]
                    if isinstance(r, dict) and r.get("order_symbol") == sym
                ]
                try:
                    index.update(master_index(rows))
                except Problem:
                    continue
        except (OSError, ValueError, Problem, subprocess.TimeoutExpired):
            continue
    return index


def cached_stocks(path, codes):
    # @source https://developers.hanaw.com/apis/symbol-master
    # @rule trading-openapi-symbol의 v1 색인은 읽기 전용으로 연다. 한 트랜잭션에서 갱신 시각과 표준코드를 대조한다.
    import apsw
    from contextlib import closing

    index = {}
    query = """
        SELECT i.asset, i.payload FROM terms t JOIN instrument i ON i.id=t.id
        WHERE t.term=? AND i.asset IN ('kr-stock','kr-etf') LIMIT 2
    """
    try:
        with closing(open_cache(path, readonly=True, timeout=250)) as db:
            db.execute("BEGIN")
            stamp = db.execute("SELECT checked FROM stamp WHERE id=1").fetchone()
            if not stamp or type(stamp[0]) is not int:
                return None
            if not 0 <= int(time()) - stamp[0] < 86400:
                return {}
            for _, sym in codes:
                rows = db.execute(query, (sym,)).fetchall()
                if len(rows) != 1:
                    continue
                asset, raw = rows[0]
                if not isinstance(raw, str) or len(raw.encode()) > 8192:
                    continue
                try:
                    row = parse_json(raw.encode())
                    if (
                        isinstance(row, dict)
                        and row.get("order_symbol") == sym
                        and row.get("asset") == asset
                    ):
                        index.update(master_index([row]))
                except Problem:
                    continue
    except (apsw.Error, UnicodeError, ValueError):
        return None
    return index


def stock_master(jobs):
    # @source https://developers.hanaw.com/apis/symbol-master
    # @field order_symbol (string)
    # @official 표준종목코드
    # @rule 주문 본문에서 국내주식의 표준코드만 추려 로컬 색인을 한 번 조회한다.
    codes = set()
    for job in jobs:
        if not isinstance(job, dict) or not isinstance(job.get("body"), dict):
            continue
        route, _, valid = resolve(job.get("url"))
        sym = job["body"].get("symbol")
        if (
            valid
            and CATALOG[route]["asset"] == "kr-stock"
            and isinstance(sym, str)
            and re.fullmatch("[A-Z0-9]{12}", sym)
        ):
            codes.add(("KS", sym))
    if not codes:
        return {}
    try:
        home = Path.home()
        if not home.is_absolute():
            return None
        path = prepare_cache(home / ".hana-symbol")
    except FileNotFoundError:
        return local_symbols(codes)
    except (OSError, RuntimeError):
        return None
    # Only a missing database may use the helper fallback. Never retry an unsafe path.
    try:
        return cached_stocks(path, codes)
    except (OSError, RuntimeError, ImportError):
        return None


def stock_type(master, symbol):
    # @rule ETF 별도 파일과 병합한 분류를 먼저 쓴다. KR7만으로는 주식·ETF를 구별할 수 없다.
    # @edge kr-stock에는 ETN도 있다. 마스터에 없는 코드와 미분류 유형은 추정하지 않는다.
    if not isinstance(symbol, str) or not re.fullmatch("[A-Z0-9]{12}", symbol):
        return None
    ref = master.get(("KS", symbol))
    if not ref:
        return None
    if ref["asset"] == "kr-etf":
        return "ETF"
    if ref["asset"] == "kr-stock":
        return RULE["stock_classes"].get(symbol[:3])
    return None


def snapshot(filename):
    obj = read_json(filename)
    if not isinstance(obj, dict) or set(obj) - {"symbols"} != {
        "as_of_date",
        "as_of_time",
        "responses",
    }:
        raise Problem("snapshot_invalid")
    d = day(obj["as_of_date"])
    t = obj["as_of_time"]
    rows = obj["responses"]
    if (
        not d
        or not isinstance(t, str)
        or not re.fullmatch(r"(?:[01][0-9]|2[0-3])[0-5][0-9][0-5][0-9]", t)
        or not isinstance(rows, list)
        or len(rows) > 3000
    ):
        raise Problem("snapshot_invalid")
    bank = {}
    for item in rows:
        if (
            not isinstance(item, dict)
            or set(item) != {"url", "body", "data"}
            or not isinstance(item["url"], str)
            or item["url"] not in RULE["reads"]
            or not all(isinstance(item[k], dict) for k in ("body", "data"))
        ):
            raise Problem("snapshot_invalid")
        key = (item["url"], encode(item["body"]))
        if key in bank:
            raise Problem("snapshot_invalid")
        bank[key] = item["data"]
    symbols = obj.get("symbols", [])
    if not isinstance(symbols, list) or len(symbols) > 500:
        raise Problem("snapshot_invalid")
    return d, t, bank, master_index(symbols)


def executable(name):
    # A caller may pin a separate trusted installation. Never search PATH or the CWD.
    if name not in ("trading-openapi-secure", "trading-openapi-symbol"):
        return None
    try:
        raw = os.environ.get("TRADING_OPENAPI_HELPER_DIR")
        root = Path(raw if raw is not None else sysconfig.get_path("scripts"))
        if not root.is_absolute():
            return None
        directory = trusted_dir(root, system=True)
        if directory.samefile(Path.cwd()):
            return None
        path = directory / (name + (".exe" if os.name == "nt" else ""))
        check_node(path, directory=False, system=True)
        return path if os.access(path, os.X_OK) else None
    except (OSError, ValueError, RuntimeError):
        return None


def helper_env():
    allowed = (
        "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "SYSTEMROOT", "WINDIR",
        "LANG", "LC_ALL", "LC_CTYPE", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS",
    )
    env = {name: os.environ[name] for name in allowed if name in os.environ}
    env["PATH"] = str(Path(env.get("SYSTEMROOT", r"C:\Windows")) / "System32") if os.name == "nt" else "/usr/bin:/bin"
    env["PYTHONUTF8"] = "1"
    return env


def exchange(exe, args, payload, *, timeout=45):
    # Drain and feed both pipes concurrently. A slow reader cannot extend the deadline.
    end = monotonic() + timeout
    results = queue.Queue(maxsize=2)
    child = subprocess.Popen(
        [str(exe), *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, cwd=exe.parent, env=helper_env(),
        start_new_session=os.name != "nt",
    )

    def transfer(stream, data):
        try:
            with stream:
                if data is None:
                    result = stream.read(LIMIT + 1)
                else:
                    stream.write(data)
                    result = b""
        except (ValueError, OSError):
            result = None
        results.put(result)

    try:
        for stream, data in ((child.stdin, payload), (child.stdout, None)):
            threading.Thread(target=transfer, args=(stream, data), daemon=True).start()
        raw = b""
        for _ in range(2):
            chunk = results.get(timeout=max(0, end - monotonic()))
            if chunk is None or len(chunk) > LIMIT:
                raise Problem("secure_failed")
            raw = chunk or raw
        if child.wait(timeout=max(0, end - monotonic())) not in (0, 1):
            raise Problem("secure_failed")
        return raw
    except (queue.Empty, subprocess.TimeoutExpired, RuntimeError):
        raise Problem("secure_failed") from None
    finally:
        if child.returncode is None:
            try:
                if os.name == "nt":
                    child.kill()
                else:
                    os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait()


def request(exe, profile, batch):
    args = [
        "--no-config",
        "--profile",
        profile,
        "request",
        "--batch",
        "-",
        "--format",
        "json",
        "--mode",
        "async",
        "--jobs",
        "4",
        "--sign",
        "all",
    ]
    reply = parse_json(exchange(exe, args, encode(batch).encode()))
    if not isinstance(reply, list) or len(reply) != len(batch):
        raise Problem("secure_failed")
    return reply


class Reader:
    def __init__(self, profile, bank, started):
        self.started = started
        self.profile = profile
        self.bank = bank
        self.cache = {}
        self.count = 0
        self.failure = None

    def fetch(self, plans):
        # @rule 요청에서 들어온 URL을 실행하지 않는다. 조회 전용 목록의 경로만 사용한다.
        pending = {}
        for url, body in plans:
            if url not in RULE["reads"] or "orders/" in url:
                raise Problem("usage")
            key = (url, encode(body))
            if key not in self.cache:
                pending[key] = body
        if not pending:
            return
        if self.bank is not None:
            for key in pending:
                self.store(key, self.bank.get(key), "snapshot_missing")
            return
        if not self.failure:
            exe = executable("trading-openapi-secure")
            if exe is None:
                self.failure = "secure_missing"
        keys = list(pending)
        for start in range(0, len(keys), 12):
            chunk = keys[start : start + 12]
            if monotonic() - self.started > 60:
                self.failure = "observation_expired"
            if not self.failure:
                batch = [
                    {"id": "r" + str(i), "url": k[0], "body": pending[k]}
                    for i, k in enumerate(chunk)
                ]
                try:
                    result = request(exe, self.profile, batch)
                    self.count += sum(
                        row["attempts"]
                        for row in result
                        if isinstance(row, dict)
                        and type(row.get("attempts")) is Decimal
                        and row["attempts"] in (1, 2)
                    )
                    self.count = int(self.count)
                except (OSError, ValueError, Problem, subprocess.TimeoutExpired):
                    self.failure = "secure_failed"
            for i, key in enumerate(chunk):
                if self.failure:
                    self.cache[key] = (None, self.failure)
                    continue
                row = result[i]
                data = row.get("data") if isinstance(row, dict) else None
                if (
                    not isinstance(row, dict)
                    or row.get("id") != "r" + str(i)
                    or row.get("index") != i
                    or isinstance(row.get("index"), (bool, FractionLiteral))
                    or row.get("product") != RULE["reads"][key[0]]["product"]
                ):
                    self.cache[key] = (None, "secure_failed")
                elif row.get("error") == "product_not_configured":
                    self.cache[key] = (None, "profile_missing")
                elif (
                    type(row.get("attempts")) is not Decimal
                    or row["attempts"] not in (1, 2)
                    or row.get("ok") is not True
                    or row.get("http_status") != 200
                    or isinstance(row.get("http_status"), FractionLiteral)
                    or row.get("error") is not None
                    or not isinstance(data, dict)
                    or row.get("code") != data.get("code")
                ):
                    self.cache[key] = (None, "api_rejected")
                else:
                    self.store(key, data, "api_rejected")

    def store(self, key, data, missing):
        if data is None:
            self.cache[key] = (None, missing)
        elif data.get("code") != RULE["reads"][key[0]]["code"]:
            code = data.get("code")
            self.cache[key] = (
                None,
                code
                if code in ("XB2167", "XB2162", "TS0520", "TS1023")
                else "api_rejected",
            )
        else:
            self.cache[key] = (data, None)

    def get(self, url, body):
        return self.cache[(url, encode(body))]
