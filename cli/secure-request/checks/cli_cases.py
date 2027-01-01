"""Offline use cases for the shipped Rust binary. Uses a private home and random profiles."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import secrets
import subprocess
import sys
import tempfile
import time

from engine import ROOT, EngineGrants, local_client, provision

MIXED = json.loads((ROOT / "mixed.example.json").read_bytes())
QUOTE = MIXED[0]["url"]
CREATE = "/v1/domestic/stocks/orders/create"
DAY_BALANCE = "/v1/domestic/derivatives/balance"
NIGHT_BALANCE = "/v1/domestic/derivatives/night-balance"
BUY = json.loads(json.loads((ROOT / "checks/signature.json").read_bytes())["body"])
BATCH = "request --batch - --dry-run"
TRADES = "domestic.stocks.trades.krx"
FILLS = {
    "domestic.stocks.orders": ("010", "국내주식"),
    "overseas.stocks.orders": ("010", "해외주식"),
    "domestic.derivatives.orders.day": ("210", "국내파생 주간"),
    "domestic.derivatives.orders.night": ("210", "국내파생 야간"),
    "overseas.derivatives.orders.fills": ("220", "해외파생"),
}
FAKE = "test-only-" + secrets.token_hex(8)


def encode(value):
    if value is None:
        return b""
    if isinstance(value, str):
        return value.encode()
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


def single(url):
    return f"request --url {url} --body - --dry-run"


def preview(url, body, product="010", order=False, signed=True, index=0, ident=0):
    return dict(ok=True, dry_run=True, method="POST", id=ident, index=index, path=url,
                fields=sorted(body), body_bytes=len(encode(body)), product=product,
                order=order, signed=signed)


def mixed(signed=True):
    return [preview(row["url"], row["body"], product, signed=signed, index=i, ident=row["id"])
            for i, (row, product) in enumerate(zip(MIXED, ["010", "010", "210", "220"]))]


class Cases:
    def __init__(self, cli, home):
        self.home = Path(home)
        self.cli = str(cli)
        self.profile = "case-" + secrets.token_hex(5)
        self.env = dict(os.environ, HOME=home, USERPROFILE=home)
        self.flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.rows = []
        self.process = None
        self.group = ""
        self.status = dict(ok=True, profile=self.profile, orders_enabled=False, subscriptions=[])

    def command(self, args, other=False):
        return [self.cli, "--profile", self.profile + ("x" if other else ""), *args.split()]

    def run(self, args, data=None, other=False):
        r = subprocess.run(self.command(args, other), cwd=self.home, env=self.env,
                           input=encode(data), capture_output=True, timeout=15,
                           creationflags=self.flags)
        if FAKE.encode() in r.stdout + r.stderr:
            raise AssertionError("synthetic credential echoed")
        return r

    def record(self, key, title, cmd, expected, actual, *, data=None, reject=False, code=None):
        def render(x):
            return (json.dumps(x, ensure_ascii=False) if not isinstance(x, str) else x
                    ).replace(FAKE, "<테스트 전용>").replace(self.profile, "demo")

        if any(r["id"] == key for r in self.rows):
            raise ValueError(key)
        ok = expected == actual and (code is None or code == (2 if reject else 0))
        row = dict(id=key, group=self.group, title=title, command=cmd,
                   expected=render(expected), actual=render(actual), passed=ok,
                   negative=reject, exit_code=code)
        if data is not None:
            row["input"] = render(data)
        self.rows.append(row)
        if not ok:
            print(f"FAIL {key}: exit={code}, expected={row['expected'][:300]}, "
                  f"actual={row['actual'][:300]}", file=sys.stderr)

    def check(self, key, title, args, expected, data=None, *, index=None, jsonl=False,
              other=False, select=None):
        reject = isinstance(expected, str)
        if reject:
            expected = dict(ok=False, error=expected, index=index)
        r = self.run(args, data, other)
        errors_to_stderr = reject and args.startswith(("stream ", "fills "))
        payload, extra = (r.stderr, r.stdout) if errors_to_stderr else (r.stdout, r.stderr)
        try:
            if extra:
                raise ValueError("unexpected output on second stream")
            if jsonl:
                value = sorted(map(json.loads, payload.splitlines()), key=lambda item: item["index"])
            else:
                value = json.loads(payload)
            if select:
                value = select(value)
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            value = {"output_error": str(exc), "output": payload[:200].decode(errors="replace")}
        name = "demox" if other else "demo"
        self.record(key, title, f"trading-openapi-secure --profile {name} {args}", expected, value,
                    data=data, reject=reject, code=r.returncode)

    def config(self):
        self.group = "설정과 프로필"
        c = self.check
        defaults = dict(mode="sync", format="json", jobs="4", sign="all", reconnect="on",
                        max_events="none", seconds="none")
        base = dict(tool="trading-openapi-secure", version=1, values=defaults)
        c("C01", "새 프로필의 기본 설정", "config show --json",
          dict(base, saved=False, profile=self.profile))
        c("C02", "비대화형 환경에서 앱 키 등록 차단", "configure --product 010",
          "terminal_required")
        folder = self.home / ".hana-cli"
        folder.mkdir(mode=0o700, exist_ok=True)
        path = folder / f"hana-secure.{self.profile}.json"
        custom = dict(base, values=dict(defaults, mode="async", jobs="2", format="jsonl",
                                        sign="required"))
        path.write_bytes(encode(dict(custom, tool="hana-secure")))
        if os.name != "nt":
            path.chmod(0o600)
        c("C03", "저장한 비동기·JSONL 설정 읽기", "config show --json",
          dict(custom, saved=True, profile=self.profile))
        c("C04", "다른 프로필은 기본값 유지", "config show --json",
          dict(base, saved=False, profile=self.profile + "x"), other=True)
        c("C05", "저장한 형식·서명 정책 적용", BATCH, mixed(False), MIXED, jsonl=True)
        c("C06", "명령 옵션으로 저장값 덮어쓰기", BATCH + " --mode sync --format json --sign all",
          mixed(), MIXED)
        c("C07", "저장값을 한 번만 건너뛰기", "--no-config " + BATCH, mixed(), MIXED)
        c("C08", "다음 요청에 저장값 다시 적용", BATCH, mixed(False), MIXED, jsonl=True)
        path.write_bytes(encode(dict(custom, tool="hana-secure", allow_order=True)))
        c("C09", "일반 설정에 주문 허용 필드 삽입 차단", BATCH, "invalid_settings", MIXED)
        c("C10", "잘못된 설정을 건너뛰고 조회 준비", "--no-config " + BATCH, mixed(), MIXED)
        path.unlink()

    def requests(self):
        self.group = "시세와 계좌 조회"
        c = self.check
        for number, (name, row, product) in enumerate(zip(
                ("국내주식", "해외주식", "국내파생", "해외파생"), MIXED,
                ("010", "010", "210", "220")), 1):
            url, body = row["url"], row["body"]
            c(f"Q{number:02}", f"{name} 시세 요청 준비", single(url), preview(url, body, product), body)
        history = "/v1/accounts/transactions/list"
        data = dict(start_date="20261201", end_date="20261225", is_cma="N", transaction_type="ALL")
        c("Q05", "계좌 거래내역의 상품 코드 누락", single(history), "product_required", data)
        c("Q06", "국내파생 계좌 거래내역 준비", single(history) + " --product 210",
          preview(history, data, "210"), data)
        c("Q07", "상품과 시세 경로 불일치", single(QUOTE) + " --product 220", "product_mismatch",
          MIXED[0]["body"])
        c("Q08", "임의 외부 URL 차단", single("https://example.invalid/x"), "invalid_url", {})
        c("Q09", "등록되지 않은 경로 거부", single("/v1/unknown/path"), "unknown_route", {})
        c("Q10", "국내파생 야간 예탁금·잔고 조회 준비", single(NIGHT_BALANCE) + " --sign required",
          preview(NIGHT_BALANCE, {}, "210", signed=False), {})
        c("Q11", "야간 잔고 조회의 상품 불일치", single(NIGHT_BALANCE) + " --product 010",
          "product_mismatch", {})
        c("Q12", "야간 잔고 조회의 미등록 필드", single(NIGHT_BALANCE),
          "unknown_field", {"extra": "no"})
        self.group = "일괄 처리"
        c("B01", "혼합 상품을 입력 순서대로 처리", BATCH, mixed(), MIXED)
        c("B02", "비동기 JSONL에서 ID와 인덱스로 4건 매칭",
          BATCH + " --mode async --jobs 4 --format jsonl", mixed(), MIXED, jsonl=True)
        c("B03", "동기 모드에서 작업 수 지정 거부", BATCH + " --jobs 4", "usage", MIXED)
        c("B04", "동시 작업 수 11 거부", BATCH + " --mode async --jobs 11", "usage", MIXED)
        c("B05", "두 번째 요청의 필수값 누락으로 전체 중단", BATCH, "missing_field",
          [MIXED[0], dict(MIXED[1], body={})], index=1)
        c("B06", "중복 요청 ID 감지", BATCH, "duplicate_id", [MIXED[0]] * 2, index=1)
        c("B07", "빈 배열 거부", BATCH, "batch_size", [])
        items = [dict(MIXED[0], id=i) for i in range(501)]
        wanted = [preview(QUOTE, row["body"], index=i, ident=i) for i, row in enumerate(items[:-1])]
        c("B08", "500건의 ID·인덱스·본문 길이·상품 확인", BATCH + " --mode async --jobs 10",
          {"count": 500, "all_match": True}, items[:-1],
          select=lambda rows: {"count": len(rows), "all_match": rows == wanted})
        c("B09", "501건 일괄 요청 거부", BATCH, "batch_size", items)
        c("B10", "잘린 JSON 거부", BATCH, "invalid_json", '[{"id":')
        c("B11", "조회·주문 혼합 시 주문만 필수 서명", BATCH + " --sign required",
          [mixed(False)[0], preview(CREATE, BUY, order=True, index=1, ident="buy")],
          [MIXED[0], dict(id="buy", url=CREATE, body=BUY)])

    def orders(self):
        self.group = "주문 작성과 차단"
        c = self.check
        root = "/v1/domestic/stocks/orders/123456/"
        kr = dict(symbol=BUY["symbol"], exchange="KRX")
        future = dict(symbol="A0173000", side="BUY", order_type="LIMIT", price=350, quantity=1)
        orders = [
            ("국내주식 지정가 매수", CREATE, BUY, "010"),
            ("국내주식 시장가 매도", CREATE,
             dict(kr, order_type="MARKET", side="SELL", quantity=2), "010"),
            ("잔량 전부 가격 정정", root + "replace",
             dict(kr, order_type="LIMIT", replace_type="ALL", price=71000), "010"),
            ("일부 수량 정정", root + "replace",
             dict(kr, order_type="LIMIT", replace_type="PARTIAL", price=71000, quantity=3), "010"),
            ("일부 취소", root + "cancel", dict(kr, cancel_type="PARTIAL", quantity=3), "010"),
            ("전량 취소", root + "cancel", dict(kr, cancel_type="ALL"), "010"),
            ("미국 주식 지정가 매수", "/v1/overseas/stocks/orders/create",
             dict(symbol="NVDA", market="US", order_type="LIMIT", side="BUY", quantity=1, price=120), "010"),
            ("국내파생 주간 주문", "/v1/domestic/derivatives/orders/create", future, "210"),
            ("국내파생 야간 주문", "/v1/domestic/derivatives/night-orders/create", future, "210"),
            ("해외파생 주문", "/v1/overseas/derivatives/orders/create",
             dict(future, symbol="ESH7", price=6000), "220"),
        ]
        for i, (name, url, body, product) in enumerate(orders, 1):
            c(f"O{i:02}", name, single(url) + " --sign required",
              preview(url, body, product, order=True), body)
        cmd = single(CREATE)
        c("O11", "매매 구분 오류", cmd, "invalid_field", dict(BUY, side="INVALID"))
        c("O12", "문자열 수량 거부", cmd, "invalid_field", dict(BUY, quantity="1"))
        c("O13", "정의되지 않은 필드 거부", cmd, "unknown_field", dict(BUY, extra=1))
        c("O14", "중복 필드 거부", cmd, "duplicate_field", '{"side":"BUY","side":"SELL"}')
        body = dict(BUY, account_password=FAKE)
        c("O15", "표준 입력으로 받은 모의 비밀번호를 출력에서 제외", cmd,
          preview(CREATE, body, order=True), body)
        (self.home / "test-only.json").write_bytes(encode(body))
        c("O16", "파일에서 비밀번호 읽기 거부", cmd.replace("--body -", "--body test-only.json"),
          "password_requires_pipe")
        # No opt-in switch, no credentials. The CLI must stop before preflight.
        c("O17", "주문 허용 옵션 없이는 전송 차단", f"request --url {CREATE} --body -",
          "order_blocked", BUY)

    def realtime(self):
        self.group = "실시간 시세"
        c = self.check

        def catalog(value):
            rows = value["channels"]
            keys = {v["channel"] for v in rows}
            return dict(count=len(keys), total=len(rows), private=sorted(keys.intersection(FILLS)),
                        products=sorted({v["product"] for v in rows}))

        c("S01", "공개 시세 목록에서 계좌 체결 채널 제외", "stream --list",
          dict(count=54, total=54, private=[], products=["010", "210", "220"]), select=catalog)
        c("S02", "주식 시세 채널만 조회", "stream --list --product 010",
          dict(count=12, total=12, private=[], products=["010"]), select=catalog)
        c("S03", "국내주식·지수·프로그램 매매 묶음 구독 계획", "stream --batch - --dry-run",
          dict(count=5, connections=1, channels=4),
          json.loads((ROOT / "streams.example.json").read_bytes()),
          select=lambda v: dict(count=v["count"], connections=len(v["connections"]),
                                channels=len(v["connections"][0]["subscriptions"])))
        c("S04", "한 채널의 같은 종목은 한 번만 등록", f"stream --channel {TRADES} "
          "--symbols 005930,005930 --dry-run", ["005930"],
          select=lambda v: v["connections"][0]["subscriptions"][0]["symbols"])
        for i, sizes in enumerate(([30], [30, 1], [30, 30], None), 5):
            n = sum(sizes) if sizes else 61
            symbols = [str(100000 + k) for k in range(n)]
            plan = [dict(channel=TRADES, symbols=symbols)]
            if sizes:
                expected = dict(count=n, sizes=sizes, all_symbols=True)
                def select(value):
                    sockets = value["connections"]
                    received = [s for x in sockets for y in x["subscriptions"] for s in y["symbols"]]
                    return dict(count=value["count"], sizes=[x["count"] for x in sockets],
                                all_symbols=received == symbols)
                c(f"S{i:02}", f"시세 {n}종목 연결 분배", "stream --batch - --dry-run",
                  expected, plan, select=select)
            else:
                c(f"S{i:02}", "시세 61종목 구독 한도 초과", "stream --batch - --dry-run",
                  "subscription_limit", plan, index=0)
        c("S09", "공개 시세 명령으로 내 체결 조회 차단",
          "stream --channel domestic.stocks.orders --symbols 005930 --dry-run",
          "channel_not_allowed", index=0)
        self.group = "내 주문 체결"
        c("F01", "계좌 체결 채널과 상품 코드 대조", "fills --list",
          {k: v[0] for k, v in FILLS.items()},
          select=lambda v: {x["channel"]: x["product"] for x in v["channels"]})
        for i, (channel, (code, market)) in enumerate(FILLS.items(), 2):
            c(f"F{i:02}", f"{market} 체결 수신 준비", f"fills --channel {channel} --dry-run",
              dict(ok=True, channel=channel, product=code, dry_run=True, event_type="ORDER_FILLED"))
        c("F07", "내 체결 명령에 공개 시세 채널 지정", f"fills --channel {TRADES} --dry-run",
          "channel_not_allowed")
        cmd = "fills --channel domestic.stocks.orders"
        c("F08", "주식 체결 채널에 파생상품 코드 지정", cmd + " --product 210 --dry-run",
          "product_mismatch")
        c("F09", "수신 제한 시간 0 거부", cmd + " --seconds 0 --dry-run", "usage")
        c("F10", "허용되지 않는 건수 표기 거부", cmd + " --max-events 01 --dry-run", "usage")
        c("F11", "엔진 없이 수신 요청 시 오류만 표준 오류로 반환", cmd + " --seconds 1",
          "engine_unavailable")

    def start(self, key, title):
        previous = getattr(self, "grants", None)
        self.grants = EngineGrants({"operator": ["stop"]})
        self.process = subprocess.Popen(
            self.command("engine start --grants-stdin"), cwd=self.home, env=self.env, creationflags=self.flags,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        provision(self.process, self.grants)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and self.process.poll() is None:
            state = self.run("engine status")
            if state.returncode == 0 and not state.stderr:
                if previous:
                    old = self.run("engine stop --auth-stdin", previous.cli_input("operator").decode())
                    assert old.returncode == 2 and json.loads(old.stdout)["error"] == "permission_denied"
                self.record(key, title, "trading-openapi-secure --profile demo engine start --grants-stdin\n"
                            "trading-openapi-secure --profile demo engine status", self.status,
                            json.loads(state.stdout))
                return
            time.sleep(0.05)
        raise RuntimeError(f"engine not ready: {key}")

    def stop(self, key, title):
        r = self.run("engine stop --auth-stdin", self.grants.cli_input("operator").decode())
        out, err = self.process.communicate(timeout=10)
        socket = self.home / ".hana-secure-v1" / f"engine-{self.profile}.sock"
        self.record(key, title, "trading-openapi-secure --profile demo engine stop --auth-stdin",
                    dict(reply={"event": "stopping", "ok": True}, engine_exit=0,
                         started="engine_started", clean=True),
                    dict(reply=json.loads(r.stdout), engine_exit=self.process.returncode,
                         started=json.loads(out).get("event"),
                         clean=not (err or r.stderr or socket.exists())), code=r.returncode)

    def cleanup(self):
        if self.process is not None and self.process.poll() is None:
            self.process.kill()
            self.process.communicate(timeout=5)

    def ipc(self, messages):
        replies = []
        with local_client(self.profile, self.home) as stream:
            for msg in messages:
                stream.write(encode(msg) + b"\n")
                stream.flush()
                replies.append(json.loads(stream.readline()))
        return replies

    def resident(self):
        self.group = "상주 엔진·외부 연동"
        c = self.check
        c("E01", "기동 전 상태 확인", "engine status", "engine_unavailable")
        c("E02", "무인 주문 허용 기동 거부", "engine start --allow-order", "terminal_required")
        self.start("E03", "주문 차단·구독 0건으로 기동")
        c("E04", "같은 프로필 중복 실행 차단", "engine start", "engine_already_running")
        c("E05", "다른 프로필에서 접근 분리", "engine status", "engine_unavailable", other=True)
        c("E06", "엔진 경유 혼합 조회 4건", BATCH + " --engine --mode async --jobs 4",
          mixed(), MIXED)
        c("E07", "엔진 매수 미리보기와 단독 실행 결과 대조", single(CREATE) + " --engine",
          preview(CREATE, BUY, order=True), BUY)
        balances = [DAY_BALANCE, NIGHT_BALANCE]
        c("E15", "엔진 경유 주간·야간 잔고 조회", BATCH + " --engine --sign required",
          [preview(url, {}, "210", signed=False, index=i, ident=i) for i, url in enumerate(balances)],
          [dict(url=url, body={}) for url in balances])
        c("E08", "엔진 경유 시에도 전송 동의 없는 주문 거부",
          f"request --engine --url {CREATE} --body -", "order_blocked", BUY)
        c("E09", "체결 수신 계획만 점검", "fills --channel domestic.stocks.orders --dry-run",
          dict(ok=True, channel="domestic.stocks.orders", product="010", dry_run=True,
               event_type="ORDER_FILLED"))
        c("E10", "조회·주문 준비 후 자동 구독과 주문 상태가 없는지 확인",
          "engine status", self.status)
        messages = [dict(op="status"), dict(op="preview", url=CREATE, input=encode(BUY).decode()),
                    dict(op="preview", url=QUOTE, input=encode(MIXED[0]["body"]).decode())]
        replies = [self.status, preview(CREATE, BUY, order=True), preview(QUOTE, MIXED[0]["body"])]
        self.record("E11", "단일 IPC 연결로 상태·주문·시세 순차 확인", "IPC · JSONL",
                    replies, self.ipc(messages), data=messages)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(self.ipc, [messages] * 4))
        self.record("E12", "외부 클라이언트 4개의 응답 12건 대조", "IPC · JSONL × 4",
                    dict(clients=4, replies=12, match=True),
                    dict(clients=len(results), replies=sum(map(len, results)),
                         match=all(x == replies for x in results)), data=messages)
        bad = [dict(op="unknown")]
        self.record("E13", "알 수 없는 IPC 명령 거부", "IPC · JSONL",
                    [{"ok": False, "error": "invalid_command", "index": None}],
                    self.ipc(bad), data=bad, reject=True)
        c("E14", "잘못된 클라이언트 종료 후 엔진 정상 응답", "engine status", self.status)
        self.group = "종료와 장애 복구"
        self.stop("R01", "정상 종료와 통신 경로 정리")
        c("R02", "엔진 종료 후 직접 전송으로 우회하지 않음", BATCH + " --engine",
          "engine_unavailable", MIXED)
        c("R03", "엔진 없이 단독 조회 준비 가능", single(QUOTE),
          preview(QUOTE, MIXED[0]["body"]), MIXED[0]["body"])
        self.start("R04", "동일 프로필 재기동")
        self.cleanup()  # Kill only the child we just started, simulating a crash.
        c("R05", "테스트 엔진 강제 종료 감지", "engine status", "engine_unavailable")
        self.start("R06", "비정상 종료 후 같은 프로필 복구")
        c("R07", "복구 후 주문 미리보기 재확인", single(CREATE) + " --engine",
          preview(CREATE, BUY, order=True), BUY)
        self.stop("R08", "복구한 엔진 정상 종료")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cli", type=Path)
    parser.add_argument("--report", type=Path)
    opts = parser.parse_args()
    cli = opts.cli.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="hs-", dir="/tmp" if sys.platform == "darwin" else None) as home:
        suite = Cases(cli, home)
        try:
            suite.config()
            suite.requests()
            suite.orders()
            suite.realtime()
            suite.resident()
        finally:
            suite.cleanup()
    rows = suite.rows
    count = sum(row["passed"] for row in rows)
    rejected = sum(row["negative"] for row in rows)
    result = dict(os=platform.system(), version=platform.mac_ver()[0] or platform.release(),
                  arch=platform.machine(), utc=datetime.now(timezone.utc).isoformat(),
                  sha256=hashlib.sha256(cli.read_bytes()).hexdigest(),
                  cases_sha256=hashlib.sha256(encode(rows)).hexdigest(),
                  cases=len(rows), passed=count, negative=rejected)
    print(json.dumps(result))
    if opts.report:
        opts.report.write_text(json.dumps(dict(result, rows=rows), ensure_ascii=False, indent=2),
                               encoding="utf-8")
    if count != len(rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
