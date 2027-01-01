"""Check a local copy of the developer center. This tool performs no HTTP requests."""

import argparse
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://developers.hanaw.com/"
SPEC = BASE + "openapi.json"
GUIDE = BASE + "apis/order-api-guide"
POLICY = BASE + "guides/order-policy"
# @source https://developers.hanaw.com/apis/order-api-guide
# @rule 문서 본문에서 코드 목록으로 제시한 필드도 OpenAPI의 enum과 같은 방식으로 점검한다.
CHOICES = {
    "transaction_type": ["00", "01", "02", "03", "04", "05", "06"],
    "market": ["0", "1", "2"],
    "credit_type": ["01", "03", "05", "11", "33", "55", "88"],
    "credit_type_group": list("0123456789"),
    "exchange": ["CBOE", "CFE", "CME", "EUREX", "HKEX", "NSE", "OPRA", "SGX"],
}
AREAS = {
    "domestic/stocks": ("kr-stock", "010"),
    "overseas/stocks": ("global-stock", "010"),
    "domestic/derivatives": ("kr-derivative", "210"),
    "overseas/derivatives": ("global-derivative", "220"),
    "accounts/transactions": ("account", None),
}
CONDITIONAL = {
    "price",
    "quantity",
    "account_product_code",
    "account_reference_number",
    "account_password",
    "loan_id",
    "loan_date",
    "stop_price",
    "position_id",
    "expiry_date",
}


def condition(url, name):
    # @source https://developers.hanaw.com/openapi.json
    # @rule x-conditional은 조건의 존재만 표시한다. 실제 입력 조건은 개별 API의 필드 설명을 따른다.
    if name.startswith("account_"):
        return "주문대리인이 위임받은 계좌를 지정할 때"
    if name == "price":
        if "/overseas/stocks/" in url:
            return "원주문이 가격을 받는 유형일 때 (LIMIT, LOC, LOO 등)"
        if "/domestic/derivatives/" in url and url.endswith("/replace"):
            return "order_type이 LIMIT 또는 CONDITIONAL_LIMIT일 때"
        return "order_type이 LIMIT일 때"
    if name == "quantity":
        return url.rsplit("/", 1)[1] + "_type이 PARTIAL일 때"
    if name in ("loan_date", "loan_id"):
        return "상환 코드 11·33·55·88일 때 loan_id와 loan_date 중 하나 이상"
    return {
        "expiry_date": "time_in_force가 GTD일 때",
        "stop_price": "order_type이 STOP일 때",
        "position_id": "close_method가 DESIGNATED일 때",
    }[name]


def field_rule(url, name, item, required):
    result = {"type": item["type"]}
    assert item["type"] in {"string", "number"}
    if required:
        result["required"] = True
    if item.get("x-conditional"):
        assert name in CONDITIONAL and not required, name
        result["conditional"] = True
        result["required_when"] = condition(url, name)
    if "enum" in item:
        result["choices"] = item["enum"]
    elif name in CHOICES or name.startswith("is_"):
        choices = ["Y", "N"] if name.startswith("is_") else CHOICES[name]
        assert all(("`" + v + "`") in item["description"] for v in choices), name
        result["choices"] = choices
    if "default" in item:
        result["default"] = item["default"]
    return result


def documents(folder):
    paths = {}
    for p in sorted((folder / "apis").rglob("*.md")):
        head = p.read_text("utf8")
        hit = re.search(r"`POST (/v1/[a-z0-9_/{}-]+)`", head)
        if not head.startswith("# POST ") or not hit:
            continue
        url = hit[1]
        if url in paths:
            raise ValueError("duplicate endpoint: " + url)
        paths[url] = (p, head)
    return paths


def request_fields(url, op):
    schema = op["requestBody"]["content"]["application/json"]["schema"]
    fields = {
        n: field_rule(url, n, v, n in schema.get("required", []))
        for n, v in schema["properties"].items()
    }
    # @source https://developers.hanaw.com/apis/error-handling
    # 날짜 형식이 그대로여도 설명에 명시된 기간 제한은 바뀔 수 있다.
    if "start_date" in fields:
        text = " ".join(op.get("description", "").split())
        if "end_date" not in fields or "시작일과 종료일을 포함해 최대 30일" not in text:
            raise ValueError(f"Review the inclusive query period for {url}")
    return fields


def check_spec(spec):
    """Check the published request fields without downloading Markdown pages."""
    catalog = json.loads((ROOT / "catalog.json").read_bytes())
    operations = {
        url: methods["post"]
        for url, methods in spec["paths"].items()
        if set(methods.get("post", {}).get("tags", [])).intersection(("주문", "계좌"))
    }
    if operations.keys() != catalog.keys():
        raise ValueError("Review the order and account paths")
    for url, op in operations.items():
        if request_fields(url, op) != catalog[url]["fields"]:
            raise ValueError(f"Review the request fields for {url}")
        ids = [p for p in op.get("parameters", []) if p["in"] == "path"]
        actual = [(p["name"], p["schema"]["type"], p["required"]) for p in ids]
        expected = catalog[url].get("order_id")
        if actual != ([("order_id", expected, True)] if expected else []):
            raise ValueError(f"Review the order identifier for {url}")
    print(len(operations), "order and account paths match the request catalog")


def generate(folder):
    paths = documents(folder)
    spec = json.loads((folder / "openapi.json").read_bytes())
    table = {}
    examples = []
    for url, m in spec["paths"].items():
        op = m.get("post", {})
        if not set(op.get("tags", [])).intersection(("주문", "계좌")):
            continue
        page, text = paths[url]
        title = text.splitlines()[0].removeprefix("# POST ").strip()
        asset, product = AREAS["/".join(url.split("/")[2:4])]
        content = op["requestBody"]["content"]["application/json"]
        fields = request_fields(url, op)
        # @edge 조건부 필수는 표에서 optional로 표시한다. 세부 조건은 별도로 적용한다.
        rows = re.findall(
            r"^\| `(\w+)` \| (string|number) \| (required|optional) \|",
            text.split("## Request Body\n", 1)[1].split("## Responses", 1)[0],
            re.MULTILINE,
        )
        assert {k: (t, r == "required") for k, t, r in rows} == {
            k: (v["type"], v.get("required", False)) for k, v in fields.items()
        }, url
        action = url.rsplit("/", 1)[1]
        rule = {
            "title": title,
            "asset": asset,
            "product": product,
            "category": op["tags"][0],
            "action": action if action in ("create", "cancel", "replace") else "read",
            "source": BASE + page.relative_to(folder).with_suffix("").as_posix(),
            "fields": fields,
        }
        example_url = url
        for param in op.get("parameters", []):
            if param["in"] == "path":
                assert param["name"] == "order_id" and param["required"]
                rule["order_id"] = param["schema"]["type"]
                example_url = url.replace("{order_id}", str(param["example"]))
        assert ("{order_id}" in url) == ("order_id" in rule)
        table[url] = rule
        example = content["example"]
        assert set(example) <= fields.keys() and not any(
            f.startswith("account_") for f in example
        )
        examples.append({"url": example_url, "body": example})
    assert len(table) == 57 and sum(r["action"] != "read" for r in table.values()) == 22
    return table, examples


def render(table):
    return (
        "{\n"
        + ",\n".join(
            "  "
            + json.dumps(k)
            + ": "
            + json.dumps(v, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
            for k, v in sorted(table.items())
        )
        + "\n}\n"
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("docs", type=Path, help="OpenAPI JSON file or full documentation directory")
    p.add_argument(
        "--write", action="store_true", help="Regenerate catalog.json for review"
    )
    args = p.parse_args()
    if args.docs.is_file():
        if args.write:
            p.error("--write requires the full documentation directory")
        from preflight_cases import verify_contracts

        spec = json.loads(args.docs.read_bytes())
        check_spec(spec)
        verify_contracts(spec)
        return
    table, _ = generate(args.docs)
    data = render(table)
    dest = ROOT / "catalog.json"
    if args.write:
        dest.write_bytes(data.encode("utf8"))
    elif dest.read_text("utf8") != data:
        raise SystemExit(
            "The request catalog changed. Review the schema and conditional rules."
        )
    print(
        len(table),
        "paths,",
        sum(len(t["fields"]) for t in table.values()),
        "fields,",
        hashlib.sha256(data.encode()).hexdigest(),
    )


if __name__ == "__main__":
    main()
