"""Offline contract check. Supply a local copy of https://developers.hanaw.com/openapi.json."""

import argparse
import copy
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NOW = "2026-12-08T12:00:00+09:00"


def read_json(path):
    return json.loads(path.read_text("utf8"))


def load_module(path):
    sys.modules.pop("logic", None)
    sys.path.insert(0, str(path / "python"))
    try:
        spec = importlib.util.spec_from_file_location(
            "local_module", path / "python" / "main.py"
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path.pop(0)


def validate_request(operation, body):
    schema = operation["requestBody"]["content"]["application/json"]["schema"]
    fields = schema["properties"]
    assert isinstance(body, dict) and not body.keys() - fields.keys(), operation[
        "operationId"
    ]
    assert set(schema.get("required", [])) <= body.keys(), operation["operationId"]
    for name, value in body.items():
        spec = fields[name]
        assert spec["type"] == "string" and isinstance(value, str) and value, (
            operation["operationId"],
            name,
        )
        if "enum" in spec:
            assert value in spec["enum"], (operation["operationId"], name)
    if "cursor" in body:
        assert body["cursor"] == "offline-page-2"


def frames(_token, symbol, channels, _duration):
    # @rule 구독 요청의 채널과 종목만 검사하고 네트워크를 열지 않는다.
    assert symbol == "005930"
    if list(channels) == ["domestic.stocks.trades.krx"]:
        return [
            {
                "data": {
                    "trade_date": "20261208",
                    "trade_time": t,
                    "current_price": "10000",
                    "volume": "1",
                }
            }
            for t in ("103800", "103905", "104001")
        ]
    assert list(channels) == [
        "domestic.stocks.orderbook.krx",
        "domestic.stocks.orderbook.nxt",
    ]
    return [
        {
            "type": "message",
            "channel": ch,
            "symbol": symbol,
            "data": {
                "quote_received_time": "104000",
                "market_session": "20",
                "ask_price_1": "10000",
            },
        }
        for ch in channels
    ]


def rust_probe(path, fixture):
    # @rule 임시 실행 파일은 같은 logic.rs와 네트워크 기능이 없는 Quotes를 연결한다.
    with tempfile.TemporaryDirectory(prefix="hana-contract-") as tmp:
        root = Path(tmp)
        manifest = (path / "rust/Cargo.toml").read_text("utf8")
        manifest += '\n[[bin]]\nname = "probe-' + path.name + '"\npath = "probe.rs"\n'
        (root / "Cargo.toml").write_text(manifest, encoding="utf8")
        shutil.copyfile(path / "rust/Cargo.lock", root / "Cargo.lock")
        shutil.copyfile(path / "rust/src/logic.rs", root / "logic.rs")
        shutil.copyfile(Path(__file__).with_name("request_probe.rs"), root / "probe.rs")
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.upper().startswith("HANA_")
        }
        env["CARGO_TARGET_DIR"] = str(
            Path(env.get("CARGO_TARGET_DIR", ROOT / "target")).resolve()
        )
        response = subprocess.run(
            ["cargo", "run", "--offline", "--quiet", "--release", "--locked"],
            cwd=root,
            input=json.dumps(fixture).encode(),
            stdout=subprocess.PIPE,
            timeout=300,
            check=True,
            env=env,
        )
        return json.loads(response.stdout)


def check(path, paths, rust=False):
    mod = load_module(path)
    if not (path / "live.example.json").is_file():
        assert (
            not mod.SPEC["paths"]
            and "live" not in mod.TOOL["inputSchema"]["properties"]
        )
        return []
    args = read_json(path / "live.example.json")
    assert args.pop("live") is True
    params = {
        k: v["default"]
        for k, v in mod.TOOL["inputSchema"]["properties"].items()
        if k != "live" and "default" in v
    }
    params.update(args)
    subscriptions = []
    simulated_frames = []

    def capture(token, symbol, channels, duration):
        subscriptions.append([symbol, list(channels), duration])
        simulated_frames.extend(frames(token, symbol, channels, duration))
        return simulated_frames

    mod.logic.capture = capture
    calls = []
    responses = {}

    class LocalQuotes(mod.Quotes):
        def __init__(self):
            self.token = ""

        def post(self, name, body):
            endpoint = mod.SPEC["paths"][name]
            assert (
                endpoint.startswith("/v1/")
                and "orders" not in endpoint
                and "accounts" not in endpoint
            )
            op = paths[endpoint]["post"]
            validate_request(op, body)
            calls.append([endpoint, copy.deepcopy(body)])
            response = copy.deepcopy(
                op["responses"]["200"]["content"]["application/json"]["example"]
            )
            # @edge 연속조회 모듈은 첫 페이지 키 생략과 두 번째 페이지 인계까지 확인한다.
            response.pop("next_cursor", None)
            responses[name] = copy.deepcopy(response)
            if path.name.startswith("16-") and "cursor" not in body:
                response["next_cursor"] = "offline-page-2"
            return response

    mod.logic.collect(params, LocalQuotes(), datetime.fromisoformat(NOW))
    assert {endpoint for endpoint, _ in calls} == set(mod.SPEC["paths"].values()), (
        path.name
    )
    if path.name.startswith("16-"):
        assert len(calls) == 2 and calls[1][1] == {
            **calls[0][1],
            "cursor": "offline-page-2",
        }
    if path.name.startswith(("18-", "19-")):
        assert len(subscriptions) == 1
    if rust:
        fixture = {
            "params": params,
            "paths": mod.SPEC["paths"],
            "now": NOW,
            "responses": responses,
            "two_pages": path.name.startswith("16-"),
            "frames": simulated_frames,
        }
        expected = {"calls": calls, "subscriptions": subscriptions}
        assert rust_probe(path, fixture) == expected, path.name
    return calls


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument(
        "--rust",
        action="store_true",
        help="Compare Rust requests with Python. Requires a warmed Cargo cache.",
    )
    args = parser.parse_args()
    if not __debug__:
        parser.error("Run without -O.")
    paths = read_json(args.spec)["paths"]
    endpoints = set()
    total = 0
    for path in sorted(ROOT.glob("[0-9][0-9]-*")):
        calls = check(path, paths, args.rust)
        total += len(calls)
        endpoints.update(url for url, _ in calls)
        print(path.name, len(calls), "simulated REST calls", flush=True)
    print(total, "simulated requests across", len(endpoints), "REST endpoints")


if __name__ == "__main__":
    main()
