"""Rebuild the reviewed route index from a local Hana OpenAPI JSON file."""

import argparse
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def product_for(path):
    """@source https://developers.hanaw.com/guides/apply
    @field product
    @rule 이 CLI는 국내·해외주식과 지표에 010, 국내파생에 210, 해외파생에 220을 기본 연결한다.
    @edge 계좌 거래내역은 경로로 대상 계좌를 구분할 수 없어 상품 코드가 필요하다.
    """
    if path == "/v1/accounts/transactions/list":
        return None
    if path.startswith("/v1/domestic/derivatives/"):
        return "210"
    if path.startswith("/v1/overseas/derivatives/"):
        return "220"
    if path == "/v1/domestic/indices" or path.startswith(
        (
            "/v1/domestic/indices/",
            "/v1/domestic/stocks/",
            "/v1/overseas/stocks/",
            "/v1/domestic/markets/",
            "/v1/overseas/markets/",
        )
    ):
        return "010"
    raise ValueError("Review account selection for new route")


def route_index(doc):
    if doc["servers"][0]["url"] != "https://openapi.hanaw.com:18443":
        raise ValueError("origin changed")
    routes = {}
    for path, methods in sorted(doc["paths"].items()):
        if path in ("/v1/oauth2/token", "/v1/oauth2/revoke"):
            continue
        if set(methods) != {"post"} or not path.startswith("/v1/"):
            raise ValueError("review methods")
        op = methods["post"]
        headers = {
            p["name"].lower()
            for p in op["parameters"]
            if p["in"] == "header" and p["required"]
        }
        signed = "x-signature" in headers
        if signed != path.endswith(("/create", "/replace", "/cancel")):
            raise ValueError("review side effects")
        if signed and not {"x-signature", "x-timestamp", "x-nonce"} <= headers:
            raise ValueError("review signature headers")
        if "authorization" not in headers:
            raise ValueError("review authorization")
        schema = op["requestBody"]["content"]["application/json"]["schema"]
        fields = schema.get("properties", {})
        extras = set(schema.get("required", [])) - fields.keys()
        if extras or any(
            f["type"] not in ("number", "string") for f in fields.values()
        ):
            raise ValueError("review schema")
        routes[path] = {
            "product": product_for(path),
            "signed": signed,
            "required": sorted(schema.get("required", [])),
            "types": {k: v["type"] for k, v in sorted(fields.items())},
            "choices": {k: v["enum"] for k, v in sorted(fields.items()) if "enum" in v},
        }
    if len(routes) != 168 or sum(r["signed"] for r in routes.values()) != 22:
        raise ValueError("review new routes before publishing")
    for product, total, orders in (
        ("010", 118, 13),
        ("210", 30, 6),
        ("220", 19, 3),
        (None, 1, 0),
    ):
        selected = [r for r in routes.values() if r["product"] == product]
        if len(selected) != total or sum(r["signed"] for r in selected) != orders:
            raise ValueError("review account routing")
    return routes


def check_comments(doc):
    order = doc["paths"]["/v1/domestic/stocks/orders/create"]["post"]
    issue = doc["paths"]["/v1/oauth2/token"]["post"]
    fields = {
        p["name"]: (p["schema"]["type"], p["description"])
        for p in order["parameters"]
        if p["name"].startswith("x-")
    }
    for op, status in [(order, "201"), (issue, "200")]:
        schema = op["responses"][status]["content"]["application/json"]["schema"]
        properties = schema.get("allOf", [schema])[0]["properties"]
        for name in ("code", "request_id", "expires_in", "expires_date"):
            if name in properties:
                fields[name] = properties[name]["type"], properties[name]["description"]
    for folder, suffix in [("python", "py"), ("rust/src", "rs")]:
        found = set()
        for stem in ("auth", "client", "protocol"):
            source = (ROOT / folder / f"{stem}.{suffix}").read_text("utf-8")
            for name, kind, quote in re.findall(
                r"@field ([\w-]+) \((\w+)\)\n(?:[ /]+)@official ([^\n]+)", source
            ):
                if (
                    name not in fields
                    or fields[name][0] != kind
                    or not fields[name][1].startswith(quote)
                ):
                    raise ValueError(f"Review {name} in {folder}")
                found.add(name)
        if len(found) != 7 or found != set(fields):
            raise ValueError(f"Review official field comments in {folder}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("spec", type=Path)
    parser.add_argument(
        "--output", type=Path, help="Write a candidate to a separate file"
    )
    args = parser.parse_args()
    doc = json.loads(args.spec.read_text(encoding="utf-8"))
    routes = route_index(doc)
    check_comments(doc)
    lines = [
        "  " + json.dumps(k) + ": " + json.dumps(v, separators=(",", ":"))
        for k, v in routes.items()
    ]
    data = ("{\n" + ",\n".join(lines) + "\n}\n").encode("ascii")
    if args.output:
        with args.output.open("xb") as out:
            out.write(data)
    elif (ROOT / "routes.json").read_bytes() != data:
        raise SystemExit("The route index differs. Review before updating the digest.")
    print(
        f"{len(routes)} routes, 22 mandatory signatures, 7 field comments per language,",
        hashlib.sha256(data).hexdigest(),
    )


if __name__ == "__main__":
    main()
