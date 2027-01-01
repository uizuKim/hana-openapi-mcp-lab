"""Verify all four interfaces, including negative and replay cases. No network."""

import json
import sys
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bench"))


def get(obj, path):
    for k in path.split("."):
        obj = obj[int(k)] if isinstance(obj, list) else obj[k]
    return obj


def check_history_requests():
    """@rule 장 구간별 요청 본문과 다음 페이지로 넘기는 조건을 함께 확인한다."""
    sys.path.insert(0, str(ROOT / "python"))
    from main import Quotes, logic

    class LocalQuotes(Quotes):
        def __init__(self):
            self.calls = []

        def post(self, name, body):
            assert name == "trades"
            self.calls.append(dict(body))
            return {
                "trades": [{}],
                "next_cursor": "page-2" if len(self.calls) == 1 else "",
            }

    def check(clock, expected, gaps=None, day="2026-12-29"):
        now = datetime.fromisoformat(f"{day}T{clock}+09:00")
        observation = (
            {}
            if gaps is None
            else {
                "date": now.strftime("%Y%m%d"),
                "symbol": "005930",
                "exchange": "KRX",
                "gaps": gaps,
            }
        )
        opts = {"symbol": "005930", "row_limit": 2, "observation": observation}
        api = LocalQuotes()
        data = logic.collect(opts, api, now)
        first = {"symbol": "005930", "exchange": "KRX", "time_type": expected}
        assert api.calls == [first, {**first, "cursor": "page-2"}], (clock, api.calls)
        assert data["gaps"] == (gaps or [])

    def gap(before, after):
        def point(t):
            return {"trade_date": "20261229", "trade_time": t} if t else None

        return {"before": point(before), "after": point(after)}

    regular, all_trades = "REGULAR", "ALL_EXCEPT_EXPECTED"
    check("08:59:59", all_trades)
    check("09:00:00", regular)
    check("12:00:00", regular, [])
    check("15:30:00", regular)
    check("15:30:01", all_trades)
    check("12:00:00", all_trades, day="2027-01-02")
    daytime = gap("090000", "153000")
    check("16:00:00", regular, [daytime, gap("101510", "101513")])
    check("10:00:00", all_trades, [gap("083500", "090001")])
    check("16:00:00", all_trades, [daytime, gap("152959", "154001")])
    check("10:00:00", all_trades, [gap("095501", None)])
    stale = gap("095501", "095505")
    stale["before"]["trade_date"] = "20261228"
    check("10:00:00", all_trades, [stale])


def main():
    from compare import COMMANDS, NAME, SPEC, cli, client

    check_history_requests()
    cases = json.loads((ROOT / "tests/cases.json").read_text("utf8"))
    cases += [
        {"args": {"extra": True}, "error": "unknown_argument"},
        {
            "args": {"live": True},
            "error": "live_disabled_or_mixed"
            if "live" in SPEC["inputSchema"]["properties"]
            else "unknown_argument",
        },
    ]
    with ExitStack() as stack:
        cs = {k: stack.enter_context(client(k)) for k in COMMANDS}
        for c in cs.values():
            meta = {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientCapabilities": {},
            }
            assert (
                "2026-07-28"
                in c.request("server/discover", {"_meta": meta})["result"][
                    "supportedVersions"
                ]
            )
            assert c.request("tools/list", {"_meta": meta})["result"]["tools"] == [SPEC]
            assert c.request(
                "tools/call", {"_meta": meta, "name": NAME, "arguments": {}}
            )["result"]["structuredContent"] == c.call({})
            assert (
                c.request("tools/call", {"name": "invalid"})["error"]["code"] == -32602
            )
            assert c.request("unknown", {})["error"]["code"] == -32601
            assert json.loads(c.wire(b"{"))["error"]["code"] == -32700
            assert c.request("ping", {})["result"] == {}
        for index, case in enumerate(cases):
            args = case["args"]
            outputs = [
                value for k, c in cs.items() for value in (cli(k, args), c.call(args))
            ]
            v = outputs[0]
            assert outputs == [v] * 4, (index, outputs)
            if "error" in case:
                assert v == {"error": case["error"]}, (index, v)
            else:
                assert "error" not in v and v["source"] == (
                    "replay" if "data" in args else "sample"
                ), (index, v)
                for key, expected in case["check"].items():
                    assert get(v, key) == expected, (index, key, expected, v)
    print(NAME, len(cases), "cases x 4 interfaces OK")


if __name__ == "__main__":
    main()
