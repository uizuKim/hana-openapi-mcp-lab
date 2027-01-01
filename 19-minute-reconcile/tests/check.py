"""Verify all four interfaces, including negative and replay cases. No network."""

import json
import sys
from contextlib import ExitStack
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bench"))


def get(obj, path):
    for k in path.split("."):
        obj = obj[int(k)] if isinstance(obj, list) else obj[k]
    return obj


def check_pages():
    sys.path.insert(0, str(ROOT / "python"))
    from logic import minute_rows

    day = "20261208"
    first = {"date": day, "time": "090100"}
    last = {"date": day, "time": "090200"}
    past = {"date": "20261207", "time": "090100"}

    def read(pages):
        def post(body):
            request, response = pages.pop(0)
            assert body == request
            return response

        result = minute_rows({}, day, 541, 542, post)
        assert not pages
        return result

    assert read([({}, {"candles": [last, first], "next_cursor": "more"})]) == [
        last,
        first,
    ]
    assert read(
        [
            ({}, {"candles": [{"date": day, "time": "090300"}], "next_cursor": "a"}),
            ({"cursor": "a"}, {"candles": [past, first], "next_cursor": "b"}),
        ]
    ) == [first]
    assert read([({}, {"candles": [last]})]) == [last]
    for response, error in [
        ({"candles": [first, first]}, "duplicate_date"),
        ({"candles": [{**first, "date": "20261209"}]}, "invalid_date"),
        ({"candles": [{**first, "date": "20261301"}]}, "invalid_date"),
        ({"candles": [{**first, "time": "090101"}]}, "invalid_time"),
        ({"candles": [], "next_cursor": False}, "cursor_cycle"),
        ({"candles": [], "next_cursor": "a"}, "cursor_cycle"),
        ({}, "missing_rows"),
    ]:
        try:
            minute_rows({}, day, 541, 542, lambda _: response)
        except ValueError as exc:
            assert str(exc) == error
        else:
            raise AssertionError(error)
    cursors = iter(range(65))
    try:
        minute_rows(
            {},
            day,
            541,
            542,
            lambda _: {"candles": [], "next_cursor": str(next(cursors))},
        )
    except ValueError as exc:
        assert str(exc) == "page_limit" and not list(cursors)
    else:
        raise AssertionError("page_limit")


def main():
    from compare import COMMANDS, NAME, SPEC, cli, client

    check_pages()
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
