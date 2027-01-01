"""Replay X25 and X26 against a saved OpenAPI file. Never modify the original."""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROUTES = ROOT / "secure-request" / "tools" / "routes.py"
CATALOG = ROOT / "order-check" / "checks" / "catalog.py"
NIGHT = "/v1/domestic/derivatives/night-balance"
EXTRA = "/v1/domestic/derivatives/example-balance"
STOCK = "/v1/domestic/stocks/"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    args = parser.parse_args()
    source = args.spec.read_bytes()

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "openapi.json"

        def check(tool, name, expected=None):
            path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(tool), str(path)],
                capture_output=True, encoding="utf-8", timeout=30,
            )
            if expected is None:
                valid = result.returncode == 0
            else:
                valid = result.returncode != 0 and expected in result.stderr
            if not valid:
                raise AssertionError(f"{name}: {result.stdout}\n{result.stderr}")
            print(name, "rejected" if expected else "accepted")

        spec = json.loads(source)
        check(ROUTES, "original routes")
        check(CATALOG, "original catalog")
        paths = spec["paths"]
        operation = paths.pop(NIGHT)
        check(ROUTES, "missing night balance", "review new routes")
        paths[EXTRA] = operation
        check(ROUTES, "replaced route at same count", "route index differs")
        paths[NIGHT] = operation
        check(ROUTES, "additional route", "review new routes")

        spec = json.loads(source)
        order = spec["paths"][STOCK + "orders/create"]["post"]
        order["parameters"] = [
            p for p in order["parameters"] if p["name"].lower() != "x-signature"
        ]
        check(ROUTES, "missing signature", "review side effects")

        spec = json.loads(source)
        body = spec["paths"][NIGHT]["post"]["requestBody"]["content"]["application/json"]
        body["schema"]["properties"]["extra"] = {"type": "string"}
        check(ROUTES, "additional route field", "route index differs")
        check(CATALOG, "additional catalog field", "Review the request fields")

        spec = json.loads(source)
        listing = spec["paths"][STOCK + "orders/list"]["post"]
        listing["description"] = listing["description"].replace("30일", "31일")
        check(CATALOG, "changed period", "inclusive query period")

        spec = json.loads(source)
        content = spec["paths"][STOCK + "quotes/full"]["post"]["requestBody"]["content"]
        exchange = content["application/json"]["schema"]["properties"]["exchange"]
        exchange["description"] = exchange["description"].replace("KRX", "SOR")
        check(CATALOG, "changed ETF venue", "ETF quote exchange")


if __name__ == "__main__":
    main()
