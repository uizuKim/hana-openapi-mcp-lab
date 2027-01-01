"""Validate input locally. Only explicit --live may start the read-only helper."""

import json
import re
import sys

from build_info import show_version
from order_input import CATALOG, MESSAGES, PRODUCTS, Problem, load_jobs, resolve
from order_rules import validate
from preferences import SettingsError, prepare

HELP = """하나증권 매매 요청의 경로와 JSON 본문을 검사합니다. 주문을 보내지 않습니다.

trading-openapi-order-check list [--product 010|210|220] [--json]
trading-openapi-order-check describe --url PATH [--json]
trading-openapi-order-check config [show [--json]]
trading-openapi-order-check --version | -V [--json]  버전과 빌드 기준일(KST) 표시
trading-openapi-order-check --no-config COMMAND
trading-openapi-order-check check (--url PATH --body FILE | --batch FILE)
                       [--context FILE] [--product 010|210|220] [--strict] [--json]
                       [--live [--profile NAME] | --snapshot FILE] [--show-limits] [--market-alerts]

  list       주문·계좌 API 목록
  describe   필수값, 조건부 입력 기준, 허용값과 개발자센터 문서
  check      단건 본문 또는 url과 body를 담은 요청 배열 검사

  --body     JSON 객체 한 건
  --batch    JSON 배열 1~500건. 사전 검사에서는 통과한 지정가 매수를 입력 순서대로 차감합니다.
  --context  기준 시각, 원주문 등의 보조 정보. 국내주식 호가 단위는 종목 마스터로 판별합니다.
  --product  010 국내외주식, 210 국내파생, 220 해외파생
  --live     trading-openapi-symbol의 로컬 마스터와 trading-openapi-secure로 시세·계좌 여력을 조회합니다. 주문은 전송하지 않습니다.
  --profile  --live에서 사용할 trading-openapi-secure 프로필 (기본값 default)
  --snapshot 기준일·시각, 종목코드와 조회 응답이 담긴 파일로 사전 검사를 재현합니다.
  --show-limits  사전 검사에서 주문 가능 금액과 수량, 일괄 매수의 차감 전후 잔액과 부족액을 표시합니다.
  --market-alerts  국내주식의 관리종목, 투자주의·경고·위험, 투자주의환기, 단기과열, 정리매매도 조회합니다.
  --strict   확인이 필요한 요청이 남아도 종료 코드 1 반환
  --json     결과를 JSON으로 출력

표준 입력을 읽을 때는 파일명 자리에 - 를 한 번만 쓰세요. 입력 파일은 UTF-8입니다.
종료 코드 0은 통과, 1은 오류 또는 엄격 검사 경고, 2는 실행 오류입니다.
--live와 --snapshot은 항상 엄격 검사로 실행합니다.

예시
  trading-openapi-order-check describe --url /v1/domestic/stocks/orders/create
  trading-openapi-order-check check --url /v1/domestic/stocks/orders/create --body example.json
  trading-openapi-order-check check --batch batch.example.json --context context.example.json --strict --json"""


def arguments(args):
    if not args or args[0] not in ("check", "list", "describe"):
        raise Problem("usage")
    op = args[0]
    valid = {
        "check": {
            "url",
            "body",
            "batch",
            "product",
            "context",
            "strict",
            "live",
            "snapshot",
            "profile",
            "show-limits",
            "market-alerts",
        },
        "list": {"product"},
        "describe": {"url"},
    }[op]
    it = iter(args[1:])
    opts = {}
    for flag in it:
        name = flag.removeprefix("--")
        if not flag.startswith("--") or name in opts or name not in valid | {"json"}:
            raise Problem("usage")
        if name in ("json", "strict", "live", "show-limits", "market-alerts"):
            opts[name] = True
        else:
            v = next(it, None)
            if not v or v.startswith("--"):
                raise Problem("usage")
            opts[name] = v
    if "product" in opts and opts["product"] not in PRODUCTS:
        raise Problem("usage")
    if op == "describe" and "url" not in opts:
        raise Problem("usage")
    if op == "check":
        if set(opts) & {"url", "body", "batch"} not in ({"url", "body"}, {"batch"}):
            raise Problem("usage")
        if (
            sum(opts.get(n) == "-" for n in ("body", "batch", "context", "snapshot"))
            > 1
        ):
            raise Problem("usage")
        if ("live" in opts and "snapshot" in opts) or (
            {"show-limits", "market-alerts"}.intersection(opts)
            and not {"snapshot", "live"}.intersection(opts)
        ):
            raise Problem("usage")
        if "profile" in opts and (
            "live" not in opts
            or not re.fullmatch("[a-z0-9][a-z0-9_-]{0,47}", opts["profile"])
        ):
            raise Problem("usage")
    return op, opts


def emit(data):
    print(json.dumps(data, ensure_ascii=False, separators=(",", ":")))


def report(result):
    extended = "mode" in result
    sent = "주문 전송" if extended else "전송"
    if extended:
        from preflight import clock, lines

        print(
            f"사전 검사 · {result['as_of_date']} {clock(result['as_of_time'])} KST · {result['mode']} · API 조회 시도 {result['lookup_count']}건"
        )
    print(
        f"입력 {result['count']}건 · 오류 {result['invalid']}건 · 확인 필요 {result['review']}건 · {sent} 0건"
    )
    for r in result["results"]:
        state = {
            "pass": "사전 검사 통과" if extended else "입력 통과",
            "review": "확인 필요",
            "invalid": "주문 조건 불충족" if extended else "입력 오류",
        }[r["status"]]
        print(f"[{r['index']}] {state} · {r['api'] or '경로 확인'}")
        if "pricing" in r:
            pricing = r["pricing"]
            print(f"  {pricing['instrument']} · 호가 단위 {pricing['tick_size']}원")
        if "preflight" in r:
            for line in lines(r["preflight"]):
                print("  " + line)
        for key, kind in (("errors", "오류"), ("warnings", "확인")):
            for issue in r[key]:
                add = (
                    " (" + ", ".join(issue["expected"]) + ")"
                    if issue.get("expected")
                    else ""
                )
                print(
                    f"  {kind} {issue['field']} [{issue['code']}] {issue['message']}{add}"
                )
        for src in sorted({e["source"] for e in r["errors"] + r["warnings"]}):
            print("  " + src)


def main(args):
    if show_version(args):
        return 0
    if args in ([], ["-h"], ["--help"]) or (
        len(args) == 2
        and args[0] in ("list", "describe", "check")
        and args[1] in ("--help", "-h")
    ):
        print(HELP)
        return 0
    try:
        args = prepare(args)
    except SettingsError as exc:
        raise Problem(exc.args[0]) from None
    if args is None:
        return 0
    op, opts = arguments(args)
    if op == "list":
        items = [
            {"url": key, **{k: v for k, v in row.items() if k != "fields"}}
            for key, row in CATALOG.items()
            if not opts.get("product") or row["product"] in (None, opts["product"])
        ]
        if opts.get("json"):
            emit(items)
        else:
            for x in items:
                print(f"{x['product'] or '공통'}  {x['title']}  {x['url']}")
    elif op == "describe":
        path, _, ok = resolve(opts["url"], True)
        if not path:
            raise Problem("unknown_route")
        if not ok:
            raise Problem("order_id")
        spec = CATALOG[path]
        if opts.get("json"):
            emit({"url": path, **spec})
        else:
            print(f"{spec['title']} · POST {path}")
            if "order_id" in spec:
                print(f"  경로 order_id ({spec['order_id']})")

            def field_order(item):
                key, rule = item
                return (
                    key.startswith("account_"),
                    not rule.get("required"),
                    not rule.get("conditional"),
                    key,
                )

            for k, v in sorted(spec["fields"].items(), key=field_order):
                flag = (
                    "필수"
                    if v.get("required")
                    else "조건부"
                    if v.get("conditional")
                    else "선택"
                )
                parts = [f"  {flag} {k} ({v['type']})"]
                if v.get("choices"):
                    parts.append(" / ".join(v["choices"]))
                if "default" in v:
                    parts.append("기본값 " + v["default"])
                if "required_when" in v:
                    parts.append(v["required_when"])
                print(" · ".join(parts))
            print(spec["source"])
    else:
        jobs, contexts = load_jobs(opts)
        if "live" in opts or "snapshot" in opts:
            from preflight import run

            result = run(jobs, contexts, opts)
        else:
            result = validate(
                jobs, contexts, opts.get("product"), opts.get("strict", False)
            )
        if opts.get("json"):
            emit(result)
        else:
            report(result)
        return int(not result["ok"])
    return 0


def cli():
    for stream in (sys.stdout, sys.stderr):
        if not stream.isatty():
            stream.reconfigure(encoding="utf8")
    try:
        return main(sys.argv[1:])
    except Problem as exc:
        code = exc.args[0]
        print(
            json.dumps(
                {"ok": False, "sent": False, "error": code, "message": MESSAGES[code]},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2
    except KeyboardInterrupt:
        return 130
    except OSError:
        return 2


if __name__ == "__main__":
    sys.exit(cli())
