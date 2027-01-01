"""@rule JSON CLI와 로컬 MCP가 하나의 계산 함수를 공유한다."""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import logic

ROOT = Path(__file__).resolve().parent.parent
SPEC = json.loads((ROOT / "contract.json").read_text("utf-8"))
TOOL = SPEC["tool"]
SAMPLE = json.loads((ROOT / "sample.json").read_text("utf-8"))
KST = timezone(timedelta(hours=9))
MODERN = "2026-07-28"
LEGACY = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def validate(value, spec):
    kind = spec["type"]
    good = {
        "boolean": type(value) is bool,
        "integer": type(value) is int,
        "number": type(value) in (int, float),
        "string": isinstance(value, str),
        "array": isinstance(value, list),
        "object": isinstance(value, dict),
    }
    if not good[kind] or ("enum" in spec and value not in spec["enum"]):
        raise ValueError("invalid_argument")
    if (
        kind in ("integer", "number")
        and not spec["minimum"] <= value <= spec["maximum"]
    ):
        raise ValueError("out_of_range")
    if kind == "string" and (
        not value or len(value) > 80 or not value.isascii() or not value.isprintable()
    ):
        raise ValueError("invalid_text")
    if kind == "array":
        if not 1 <= len(value) <= spec["maxItems"]:
            raise ValueError("array_size")
        for v in value:
            validate(v, spec["items"])


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Quotes:
    """@rule contract.json에 정의된 조회 경로만 사용한다."""

    def __init__(self):
        self.token = os.environ.get("HANA_ACCESS_TOKEN")
        if not self.token:
            raise ValueError("missing_token")
        self.next_start = 0.0
        self.opener = urllib.request.build_opener(NoRedirect)

    def post(self, name, body):
        url = "https://openapi.hanaw.com:18443" + SPEC["paths"][name]
        req = urllib.request.Request(
            url,
            encode(body).encode(),
            {
                "Content-Type": "application/json",
                "Authorization": "Bearer " + self.token,
            },
        )
        time.sleep(max(0.0, self.next_start - time.monotonic()))
        self.next_start = time.monotonic() + 0.12
        try:
            with self.opener.open(req, timeout=10) as res:
                result = json.load(res)
        except urllib.error.HTTPError as exc:
            raise ValueError(f"http_{exc.code}") from None
        except (OSError, ValueError):
            raise ValueError("transport_error") from None
        # @edge HTTP 200이어도 조회 성공 코드가 없으면 계산을 멈춘다.
        if not isinstance(result, dict) or result.get("code") != "MC0000":
            raise ValueError("invalid_response")
        return result

    def rows(self, name, body, key, limit=0, max_pages=5):
        """@edge 요청한 행을 모으면 멈춘다. 같은 페이지 키가 다시 오면 오류를 반환한다."""
        output, seen = [], set()
        for _ in range(max_pages):
            page = self.post(name, body)
            items = page.get(key)
            if not isinstance(items, list):
                raise ValueError("missing_rows")
            # @edge 응답에 기준일 다음 거래가 섞여도 먼저 거른 뒤 요청 일수를 센다.
            if name == "flows":
                end = body["end_date"]
                items = [r for r in items if logic.date_key(r.get("date")) <= end]
            output.extend(items)
            cursor = page.get("next_cursor")
            if limit and len(output) >= limit:
                return output[:limit]
            if not cursor:
                return output
            if not isinstance(cursor, str) or cursor in seen:
                raise ValueError("cursor_cycle")
            seen.add(cursor)
            body = {**body, "cursor": cursor}
        raise ValueError("page_limit")


def run(args, allow_live=False):
    props = TOOL["inputSchema"]["properties"]
    if not isinstance(args, dict) or args.keys() - props.keys():
        raise ValueError("unknown_argument")
    options = {}
    for name, spec in props.items():
        if name in args or "default" in spec:
            value = args.get(name, spec.get("default"))
            validate(value, spec)
            options[name] = value
    live = options.pop("live", False)
    data = options.pop("data", None)
    if live and (not allow_live or data is not None):
        raise ValueError("live_disabled_or_mixed")
    if live:
        source = "live"
        data = logic.collect(options, Quotes(), datetime.now(KST))
    elif data is not None:
        source = "replay"
    else:
        source, data = "sample", SAMPLE
    return {"source": source, **logic.analyze(options, data)}


def safe_call(args, allow_live):
    try:
        result = run(args, allow_live)
        encode(result)
        return result, False
    except ValueError as exc:
        # @edge 오류는 허용한 식별자로만 반환하고 응답 원문과 헤더를 노출하지 않는다.
        msg = str(exc)
        return {"error": msg if msg in SPEC["errors"] else "invalid_data"}, True
    except (
        KeyError,
        IndexError,
        TypeError,
        ArithmeticError,
        OSError,
        AttributeError,
        RecursionError,
    ):
        return {"error": "invalid_data"}, True


def rpc(request, allow_live):
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        return {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "Invalid Request"},
        }
    if "id" not in request:
        return None
    msg = {"jsonrpc": "2.0", "id": request["id"]}
    params = request.get("params", {})
    method = request.get("method")
    info = {"name": TOOL["name"], "version": "0.2.0"}
    caps = {"tools": {}}
    if not isinstance(params, dict) or not isinstance(params.get("_meta", {}), dict):
        return {**msg, "error": {"code": -32602, "message": "Invalid params"}}
    version = params.get("_meta", {}).get("io.modelcontextprotocol/protocolVersion")
    if version and version not in [MODERN, *LEGACY]:
        return {
            **msg,
            "error": {
                "code": -32022,
                "message": "Unsupported protocol version",
                "data": {"supported": [MODERN, *LEGACY], "requested": version},
            },
        }
    if method == "initialize":
        v = params.get("protocolVersion")
        result = {
            "protocolVersion": v if v in LEGACY else LEGACY[0],
            "capabilities": caps,
            "serverInfo": info,
        }
    elif method == "server/discover":
        result = {
            "supportedVersions": [MODERN],
            "capabilities": caps,
            "resultType": "complete",
            "_meta": {"io.modelcontextprotocol/serverInfo": info},
            "ttlMs": 0,
            "cacheScope": "private",
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [TOOL]}
    elif method == "tools/call":
        if params.get("name") != TOOL["name"]:
            return {**msg, "error": {"code": -32602, "message": "Unknown tool"}}
        out, failed = safe_call(params.get("arguments", {}), allow_live)
        result = {
            "content": [{"type": "text", "text": encode(out)}],
            "structuredContent": out,
            "isError": failed,
        }
    else:
        return {**msg, "error": {"code": -32601, "message": "Method not found"}}
    if version == MODERN and method in ("tools/list", "tools/call"):
        result["resultType"] = "complete"
        if method == "tools/list":
            result.update(ttlMs=0, cacheScope="private")
    return {**msg, "result": result}


def main():
    parser = argparse.ArgumentParser(description=TOOL["description"])
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--input", help="JSON file, or - for stdin")
    group.add_argument("--mcp", action="store_true", help="MCP stdio")
    parser.add_argument(
        "--allow-live", action="store_true", help="Permit explicit live=true queries"
    )
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    if args.mcp:
        for line in sys.stdin.buffer:
            try:
                response = rpc(json.loads(line), args.allow_live)
                if response is not None:
                    print(encode(response), flush=True)
            except (ValueError, TypeError, RecursionError, UnicodeError):
                print(
                    encode(
                        {
                            "jsonrpc": "2.0",
                            "id": None,
                            "error": {"code": -32700, "message": "Parse error"},
                        }
                    ),
                    flush=True,
                )
        return
    try:
        raw = (
            sys.stdin.buffer.read()
            if args.input == "-"
            else Path(args.input).read_bytes()
            if args.input
            else b"{}"
        )
        result, failed = safe_call(json.loads(raw), args.allow_live)
    except (OSError, ValueError, RecursionError):
        result, failed = {"error": "invalid_input"}, True
    print(encode(result))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
