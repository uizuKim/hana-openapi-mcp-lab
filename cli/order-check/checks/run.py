"""Run local checks against Python source and an optional release build of Rust."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import cases
import preflight_cases
from cases import CASH, GLOBAL, ROOT, TABLE


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


def commands(args):
    cmds = {"python": [sys.executable, "-B", str(ROOT)]}
    if args.python_only:
        return cmds
    binary = args.rust
    if binary is None:
        manifest = ROOT / "Cargo.toml"
        subprocess.run(
            [
                "cargo",
                "build",
                "--locked",
                "--release",
                "--manifest-path",
                str(manifest),
            ],
            check=True,
        )
        target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
        binary = (
            target
            / "release"
            / ("trading-openapi-order-check.exe" if os.name == "nt" else "trading-openapi-order-check")
        )
    cmds["rust"] = [str(binary.resolve(strict=True))]
    return cmds


class Suite:
    def __init__(self, cmds, folder):
        self.cmds = cmds
        self.folder = folder
        self.calls = 0
        self.items = 0

    def run(self, options, data=b"", *, rc=None, raw=False):
        self.calls += 1
        results = []
        for language, base in self.cmds.items():
            proc = subprocess.run(
                [*base, *options],
                check=False,
                input=data,
                capture_output=True,
                cwd=self.folder,
                env=dict(
                    os.environ, HOME=str(self.folder), USERPROFILE=str(self.folder)
                ),
                timeout=35,
            )
            code = proc.returncode
            assert code in (0, 1, 2) and (rc is None or code == rc), (
                language,
                self.calls,
                code,
                rc,
            )
            assert not proc.stdout if code == 2 else not proc.stderr, (
                language,
                self.calls,
            )
            text = (
                (proc.stderr if code == 2 else proc.stdout)
                .decode("utf8")
                .replace("\r\n", "\n")
            )
            assert "dummy-private-input" not in text and "9988776600" not in text
            payload = text if raw else json.loads(text)
            if not raw and options[0] == "check":
                assert payload["sent"] is False and payload["ok"] == (code == 0)
                if code != 2:
                    assert payload["count"] == len(payload["results"])
                    assert all(
                        r["index"] == i for i, r in enumerate(payload["results"])
                    )
                    for row in payload["results"]:
                        assert row["ok"] == (
                            row["status"] == "pass"
                            if "preflight" in row
                            else row["status"] != "invalid"
                        )
                        for issue in row["errors"] + row["warnings"]:
                            assert issue["message"] and issue["source"].startswith(
                                "https://developers.hanaw.com/"
                            )
            if not raw and "--live" in options and code != 2:
                # The two processes can start in different seconds.
                assert len(payload["as_of_time"]) == 6
                payload.pop("as_of_time")
            results.append((code, payload))
        assert all(item == results[0] for item in results), (
            "cross-language mismatch",
            self.calls,
        )
        if options[0] == "check" and not raw:
            self.items += results[0][1].get("count", 0)
        return results[0][1]

    def cases(self, iterator):
        tests = list(iterator)
        for start in range(0, len(tests), 500):
            jobs, ctx, expected = zip(*tests[start : start + 500], strict=True)
            f = self.folder / "contexts.json"
            f.write_bytes(encode(ctx))
            errors = sum(s != "pass" and not s.startswith("?") for s in expected)
            reviews = sum(s.startswith("?") for s in expected)
            result = self.run(
                ["check", "--batch", "-", "--context", str(f), "--json"],
                encode(jobs),
                rc=int(errors > 0),
            )
            for row, want in zip(result["results"], expected, strict=True):
                kind = (
                    "pass"
                    if want == "pass"
                    else "review"
                    if want.startswith("?")
                    else "invalid"
                )
                assert row["status"] == kind, (
                    start + row["index"],
                    row["url"],
                    want,
                    row["status"],
                )
                if kind != "pass":
                    entries = row["warnings" if kind == "review" else "errors"]
                    got = [x["field"] + "/" + x["code"] for x in entries]
                    assert want.lstrip("?") in got, (
                        start + row["index"],
                        row["url"],
                        want,
                        got,
                    )
            assert (result["invalid"], result["review"]) == (errors, reviews)
        return len(tests)

    def cli(self):
        help_text = self.run(["--help"], rc=0, raw=True)
        assert "trading-openapi-order-check" in help_text and "보조 정보" in help_text
        for name in ("list", "describe", "check"):
            assert self.run([name, "--help"], rc=0, raw=True) == help_text
        rows = self.run(["list", "--json"], rc=0)
        assert len(rows) == 57 and sum(r["action"] != "read" for r in rows) == 22
        assert sum(len(spec["fields"]) for spec in TABLE.values()) == 415
        for product, n in [("010", 30), ("210", 20), ("220", 9)]:
            assert len(self.run(["list", "--product", product, "--json"], rc=0)) == n
        for path, spec in TABLE.items():
            desc = self.run(["describe", "--url", path, "--json"], rc=0)
            assert desc == {"url": path, **spec}
        assert "조건부 price" in self.run(["describe", "--url", CASH], rc=0, raw=True)
        assert (
            self.run(["describe", "--url", "https://invalid.example" + CASH], rc=2)[
                "error"
            ]
            == "unknown_route"
        )
        for wrong in [
            ["--batch", "-", "--body", "-"],
            ["--batch", "-", "--context", "-"],
            ["--url", CASH],
            ["--batch", "-", "--json", "--json"],
            ["--batch", "-", "--product", "10"],
            ["--send"],
        ]:
            assert self.run(["check", *wrong], rc=2)["error"] == "usage"
        args = ["check", "--url", CASH, "--body"]
        assert (
            self.run(args + ["dummy-private-input.json"], rc=2)["error"] == "unreadable"
        )
        good = (ROOT / "example.json").read_bytes()
        result = self.run(args + ["-", "--json", "--strict"], good, rc=0)
        assert result["results"][0]["signature_required"]
        self.run(args + ["-", "--json", "--product", "220"], good, rc=1)
        self.run(
            [
                "check",
                "--url",
                "https://openapi.hanaw.com:18443" + CASH,
                "--body",
                "-",
                "--json",
            ],
            good,
            rc=0,
        )
        self.run(args + ["-", "--json"], b"\xef\xbb\xbf" + good, rc=0)
        self.run(args + ["-", "--json"], b"null", rc=1)
        sample = ["check", "--batch", str(ROOT / "batch.example.json")]
        result = self.run([*sample, "--json"], rc=1)
        assert (result["invalid"], result["review"]) == (1, 3)
        result = self.run(
            [*sample, "--context", str(ROOT / "context.example.json")], rc=1, raw=True
        )
        assert (
            "확인 필요 0건" in result
            and "IOC, FOK" in result
            and "full_remaining" in result
        )
        assert (
            self.run([*sample, "--context", "-"], b"[]", rc=2)["error"]
            == "context_count"
        )

    def malformed(self):
        check = ["check", "--url", CASH, "--body", "-", "--json"]
        for data in (
            b"",
            b'{"symbol":"dummy-private-input","symbol":42}',
            rb'{"q":1,"\u0071":2}',
            rb'{"nested":[{"x":2,"x":1}]}',
            b'{"$serde_json::private::Number":"1"}',
            b'{"q":NaN}',
            b'{"q":Infinity}',
            b"1e9999999",
            b"0e-9999999",
            b"1" * 129,
            b"[" * 33 + b"1" + b"]" * 33,
            b"\xff",
            rb'{"x":"\uD800"}',
            b"{}{}",
        ):
            assert self.run(check, data, rc=2)["error"] == "invalid_json"
        assert (
            self.run(check, b" " * (2 * 1024 * 1024 + 1), rc=2)["error"] == "input_size"
        )
        batch = ["check", "--batch", "-", "--json"]
        for items in ([], {}, [{}] * 501):
            assert self.run(batch, encode(items), rc=2)["error"] == "batch_size"
        order = {"url": CASH, "body": json.loads((ROOT / "example.json").read_bytes())}
        assert self.run(batch, encode([order] * 500), rc=0)["count"] == 500
        variants = [
            ({"body": {}}, "bad_item"),
            ({**order, "id": True}, "invalid_id"),
            ({**order, "id": 3.0}, "invalid_id"),
            ({**order, "id": 9007199254740992}, "invalid_id"),
            ({**order, "product": "220"}, "product"),
            ({**order, "url": CASH + "?q=dummy-private-input"}, "unknown_route"),
            ({**order, "url": "https://invalid.example" + CASH}, "unknown_route"),
            ({**order, "body": {"x" + str(i): 1 for i in range(65)}}, "unknown"),
            (
                {
                    **order,
                    "id": "dummy-private-input",
                    "body": {"account_password": "dummy-private-input"},
                },
                "delegate",
            ),
            (
                {**order, "url": "/v1/domestic/stocks/orders/9988776600/cancel"},
                "unknown",
            ),
            ({**order, "id": "11"}, None),
            (order, "duplicate_id"),
            (
                {
                    **order,
                    "url": "/v1/domestic/stocks/orders/" + "가" * 200 + "/cancel",
                },
                "unknown_route",
            ),
            (
                {**order, "url": "/v1/domestic/stocks/orders/１２３/cancel"},
                "unknown_route",
            ),
        ]
        rows = self.run(batch, encode([j for j, _ in variants]), rc=1)["results"]
        for r, (_, code) in zip(rows, variants, strict=True):
            if code:
                assert code in {e["code"] for e in r["errors"]}, (r["index"], code)
            else:
                assert r["ok"]
        price = b'{"symbol":"ESH27","side":"BUY","order_type":"LIMIT","quantity":1,"price":100.000000000000000001}'
        result = self.run(
            ["check", "--url", GLOBAL, "--body", "-", "--json"], price, rc=1
        )
        assert "precision" in [e["code"] for e in result["results"][0]["errors"]]
        pending = encode(
            [cases.sample("/v1/domestic/stocks/orders/{order_id}/cancel")[0]]
        )
        for extra, status in [([], 0), (["--strict"], 1)]:
            r = self.run(batch + extra, pending, rc=status)
            assert r["review"] == 1 and r["invalid"] == 0
        for meta, code in [
            ({"tick_size": 0}, "positive"),
            ({"instrument": "UNKNOWN"}, "choice"),
            ({"as_of_time": "240000"}, "time"),
            ({"as_of_date": "20250229"}, "date"),
            ({"original": [1]}, "object"),
            ({"wrap": 1}, "boolean"),
            ({"unknown": None}, "unknown"),
        ]:
            opts = [
                "check",
                "--url",
                CASH,
                "--body",
                str(ROOT / "example.json"),
                "--json",
                "--context",
                "-",
            ]
            row = self.run(opts, encode(meta), rc=1)["results"][0]
            assert code in [e["code"] for e in row["errors"]]


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--python-only", action="store_true")
    group.add_argument("--rust", type=Path)
    parser.add_argument(
        "--docs",
        type=Path,
        help="Directory containing openapi.json and apis/ with Markdown API pages",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        # Never resolve a real sibling CLI during a fixture-only run.
        os.environ["TRADING_OPENAPI_HELPER_DIR"] = str(Path(folder) / "uninstalled")
        suite = Suite(commands(args), Path(folder))
        suite.cli()
        n = suite.cases(cases.contracts())
        m = suite.cases(cases.policy_cases())
        suite.malformed()
        print("preflight cases", preflight_cases.compare(suite))
        if args.docs:
            import catalog

            spec = json.loads((args.docs / "openapi.json").read_bytes())
            preflight_cases.verify_contracts(spec, args.docs)
            table, examples = catalog.generate(args.docs)
            assert table == TABLE
            out = suite.run(["check", "--batch", "-", "--json"], encode(examples), rc=0)
            assert out["invalid"] == 0 and out["count"] == 57
            print("official examples", out["count"], "review", out["review"])
        print(
            {
                "implementations": list(suite.cmds),
                "commands_per_cli": suite.calls,
                "contracts": n,
                "policy": m,
                "json_rows_per_cli": suite.items,
            }
        )


if __name__ == "__main__":
    main()
