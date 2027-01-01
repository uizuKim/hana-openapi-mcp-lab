"""Synthetic requests with independent expectations for both CLIs."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TABLE = json.loads((ROOT / "catalog.json").read_bytes())
CASH = "/v1/domestic/stocks/orders/create"
CREDIT = "/v1/domestic/stocks/credit-orders/create"
FUTURE = "/v1/domestic/derivatives/orders/create"
NIGHT = "/v1/domestic/derivatives/night-orders/create"
US = "/v1/overseas/stocks/orders/create"
GLOBAL = "/v1/overseas/derivatives/orders/create"
PERIOD = "/v1/domestic/stocks/period-scheduled-orders/create"
SYMBOLS = {
    "kr-stock": "KR7005930003",
    "kr-derivative": "KR4100000000",
    "global-stock": "DEMO",
    "global-derivative": "ESH27",
}
ORIGINAL = {
    "order_id": "70001",
    "remaining_quantity": 2,
    "filled_quantity": 0,
    "time_in_force": "FAS",
}


def sample(path):
    api = TABLE[path]
    asset = api["asset"]
    fields = api["fields"]
    b = {}
    for name, rule in fields.items():
        if not rule.get("required") and name != "price":
            continue
        if "choices" in rule:
            b[name] = rule["choices"][0]
        elif name == "symbol":
            b[name] = SYMBOLS[asset]
        elif name.endswith("date"):
            b[name] = "20261103"
        elif name == "quantity":
            b[name] = 2
        elif name in ("price", "kospi200_index"):
            b[name] = 350
        else:
            raise AssertionError((path, name))
    c = {"as_of_date": "20261103"}
    if "schedule_start_date" in b:
        b["schedule_start_date"] = b["schedule_end_date"] = "20261104"
        c["next_business_date"] = "20261104"
    if asset == "kr-stock":
        c["instrument"] = "STOCK"
    if asset == "kr-derivative":
        c["instrument"] = "KOSPI200_FUTURE"
    if asset.startswith("global"):
        c["tick_size"] = 0.01
    if "{order_id}" in path:
        c["original"] = {
            **ORIGINAL,
            **{
                n: v
                for n, v in b.items()
                if n in ("order_type", "exchange", "order_date", "symbol")
            },
        }
    return {
        "url": path.replace("{order_id}", "70001"),
        "body": b,
        "product": api["product"] or "010",
    }, c


def case(path, expected="pass", values=None, omit=(), context=None):
    job, meta = sample(path)
    job["body"].update(values or {})
    for key in omit:
        job["body"].pop(key, None)
    return job, meta if context is None else context, expected


def contracts():
    for path, api in TABLE.items():
        yield case(path)
        yield case(path, "body.extra/unknown", {"extra": True})
        for name, f in api["fields"].items():
            field = "body." + name + "/"
            yield case(path, field + f["type"], {name: True})
            if "choices" in f:
                yield case(path, field + "choice", {name: "INVALID"})
            if f.get("required"):
                yield case(path, field + "required", omit=[name])
            if not f.get("conditional"):
                continue
            if name.startswith("account_"):
                yield case(
                    path, field + "agent_required", context={"account_role": "AGENT"}
                )
            elif name == "quantity":
                yield case(
                    path,
                    field + "partial",
                    {api["action"] + "_type": "PARTIAL"},
                    [name],
                )
            elif name in ("loan_id", "loan_date"):
                yield case(
                    path,
                    "body.loan_id/loan_repay",
                    {"side": "SELL", "credit_type": "11"},
                )
                yield case(
                    path,
                    field + "loan_new",
                    {name: 9 if name == "loan_id" else "20261001"},
                )
            elif name == "price":
                yield case(path, field + "price_required", omit=[name])
            elif name == "stop_price":
                yield case(
                    path, field + "stop_required", {"order_type": "STOP"}, ["price"]
                )
            elif name == "expiry_date":
                yield case(path, field + "gtd_date", {"time_in_force": "GTD"})
            elif name == "position_id":
                yield case(path, field + "position", {"close_method": "DESIGNATED"})
            else:
                raise AssertionError((path, name))
        if "{order_id}" in path:
            job, _ = sample(path)
            yield job, {}, "?context.original/origin_missing"
            yield job, {"original": {"order_id": 70002}}, "url.order_id/origin_mismatch"
            yield {**job, "url": path}, {}, "url.order_id/order_id"


def cash_matrix():
    # @source https://developers.hanaw.com/apis/domestic-stock/orders/create-order
    # @rule 3개 거래소와 주문 유형 4종, 유효 조건 4종의 조합을 전부 확인한다.
    for path in (CASH, CREDIT):
        for venue in ("KRX", "NXT", "SOR"):
            for kind in ("LIMIT", "MARKET", "PRE_MARKET", "AFTER_HOURS_CLOSE"):
                for tif in ("", "IOC", "FOK", "GTP"):
                    body = {"exchange": venue, "order_type": kind}
                    if tif:
                        body["time_in_force"] = tif
                    allowed = {
                        "KRX": {"", "IOC", "FOK"},
                        "SOR": {"", "IOC"},
                        "NXT": {"", "GTP"} if kind == "LIMIT" else {"IOC", "FOK"},
                    }[venue]
                    if kind == "PRE_MARKET" or kind == "AFTER_HOURS_CLOSE":
                        allowed = (
                            {""}
                            if venue == "KRX"
                            or (
                                venue == "NXT"
                                and path == CASH
                                and kind == "AFTER_HOURS_CLOSE"
                            )
                            else set()
                        )
                    expect = (
                        "pass"
                        if tif in allowed
                        else "body.time_in_force/tif"
                        if allowed
                        else "body.order_type/exchange_type"
                    )
                    yield case(path, expect, body, [] if kind == "LIMIT" else ["price"])


def policy_cases():
    yield from cash_matrix()
    yield case(
        CASH,
        "context.tick_size/tick_conflict",
        {"price": 70000},
        context={"instrument": "STOCK", "tick_size": 1},
    )
    yield case(
        CASH, values={"price": 70000}, context={"instrument": "STOCK", "tick_size": 100}
    )
    for t, code in [
        ("084959", "pass"),
        ("085000", "body.exchange/TS1224"),
        ("090029", "body.exchange/TS1224"),
        ("090030", "pass"),
        ("151959", "pass"),
        ("152000", "body.exchange/TS1225"),
        ("153000", "body.order_type/clock"),
        ("154000", "pass"),
        ("200000", "?context.as_of_time/hours_review"),
    ]:
        yield case(CASH, code, {"exchange": "NXT"}, context={"as_of_time": t})
    yield case(
        CASH,
        "body.order_type/TS1222",
        {"exchange": "NXT", "order_type": "MARKET", "time_in_force": "IOC"},
        ["price"],
        {"as_of_time": "080000"},
    )
    yield case(
        CASH,
        "body.time_in_force/TS2709",
        {"exchange": "NXT", "time_in_force": "GTP"},
        context={"as_of_time": "100000"},
    )
    for venue, time, code in [("KRX", "153959", "TS1244"), ("NXT", "160000", "TS1243")]:
        yield case(
            CASH,
            "body.order_type/" + code,
            {"exchange": venue, "order_type": "AFTER_HOURS_CLOSE"},
            ["price"],
            {"as_of_time": time},
        )
    yield case(
        CASH,
        "body.order_type/TS2715",
        {"order_type": "MARKET"},
        ["price"],
        {"as_of_time": "160000"},
    )
    for value in (
        1,
        1999,
        2000,
        4995,
        5000,
        19990,
        20000,
        49950,
        50000,
        199900,
        200000,
        499500,
        500000,
    ):
        yield case(CASH, values={"price": value})
    for value in (1999.5, 2001, 5005, 20010, 50050, 200100, 500500):
        yield case(CASH, "body.price/tick", {"price": value})
    for kind in ("ETN", "ETF"):
        yield case(CASH, values={"price": 50005}, context={"instrument": kind})
    yield case(CASH, "?body.price/tick_context", {"price": 50005}, context={})
    yield case(
        CASH, "body.quantity/elw_lot", {"quantity": 9}, context={"instrument": "ELW"}
    )
    yield case(
        CASH,
        "body.order_type/elw_type",
        {"quantity": 10, "order_type": "MARKET"},
        ["price"],
        {"instrument": "ELW"},
    )
    yield case(CASH, "body.price/price_forbidden", {"order_type": "MARKET", "price": 0})
    yield case(CASH, "body.quantity/positive", {"quantity": 0})
    yield case(CASH, "body.quantity/whole", {"quantity": 1.2})
    yield case(CASH, "body.symbol/symbol12", {"symbol": "005930"})
    yield case(
        CASH,
        "body.account_password/delegate",
        {"account_password": "dummy-private-input"},
    )
    yield case(
        CASH,
        "?context.account_role/encrypted",
        {
            k: "dummy-private-input"
            for k in TABLE[CASH]["fields"]
            if k.startswith("account_")
        },
        context={"account_role": "AGENT"},
    )
    for credit, side in [
        ("01", "BUY"),
        ("03", "BUY"),
        ("05", "SELL"),
        ("11", "SELL"),
        ("33", "SELL"),
        ("55", "BUY"),
        ("88", "SELL"),
    ]:
        order = {"credit_type": credit, "side": side}
        if not credit.startswith("0"):
            order["loan_date"] = "20260228"
        yield case(CREDIT, values=order)
        yield case(
            CREDIT,
            "body.side/credit_side",
            {**order, "side": "SELL" if side == "BUY" else "BUY"},
        )
    yield case(
        CREDIT,
        "body.exchange/credit_sor",
        {"side": "SELL", "credit_type": "05", "exchange": "SOR"},
    )
    yield case(PERIOD, "body.price_offset/price_offset", {"price_offset": "1.00"})
    yield case(PERIOD, "body.max_price/price_pair", {"min_price": 100})
    yield case(
        PERIOD, "body.max_price/price_range", {"min_price": 200, "max_price": 100}
    )
    yield case(PERIOD, values={"schedule_end_date": "20261203"})
    yield case(
        PERIOD,
        "body.schedule_end_date/schedule_days",
        {"schedule_end_date": "20261204"},
    )
    yield case(
        PERIOD,
        "body.schedule_start_date/next_business",
        {"schedule_start_date": "20261103"},
    )
    yield case(PERIOD, "?body.schedule_start_date/calendar", context={})
    yield case(
        PERIOD,
        "body.order_type/exchange_type",
        {"exchange": "NXT", "order_type": "MARKET"},
        ["price"],
    )
    yield case(PERIOD, "body.time_in_force/tif", {"time_in_force": "GTP"})
    yield case(US, "body.price/us_precision", {"price": 1.001})
    yield case(US, "body.price/us_precision", {"price": 0.12345})
    yield case(US, "?body.price/us_tick", {"price": 0.1234}, context={})
    yield case(US, values={"price": 0.1234}, context={"tick_size": 0.0001})
    yield case(US, "?body.price/tick_missing", {"market": "HKEX"}, context={})
    yield case(US, "?body.quantity/fraction_review", {"quantity": 0.5})
    yield case(US, "body.symbol/local_length", {"symbol": "ABCDEFGHIJKLM"})
    yield case(
        US,
        "body.wrap_plan_number/wrap",
        {"wrap_plan_number": 1},
        context={"wrap": False},
    )
    yield case(FUTURE, "body.price/tick", {"price": 301.01})
    yield case(
        FUTURE,
        "body.order_type/limit_only",
        {"order_type": "MARKET"},
        ["price"],
        {"instrument": "STOCK_OPTION"},
    )
    yield case(NIGHT, "body.symbol/night", context={"instrument": "KTB5_FUTURE"})
    for time in ("060000", "174959"):
        yield case(
            NIGHT,
            "context.as_of_time/night_hours",
            context={"instrument": "USD_FUTURE", "as_of_time": time},
        )
    for time in ("175000", "055959"):
        yield case(NIGHT, context={"instrument": "KOSPI200_FUTURE", "as_of_time": time})
    yield case(GLOBAL, "body.symbol/contract_year", {"symbol": "ESH7"})
    yield case(GLOBAL, "body.price/precision", {"price": 5.123456789})
    yield case(GLOBAL, "body.stop_price/stop_forbidden", {"stop_price": 1})
    yield case(GLOBAL, "body.position_id/no_position", {"position_id": "7"})
    yield case(GLOBAL, "body.expiry_date/fas_date", {"expiry_date": "20261230"})
    yield case(
        GLOBAL,
        "body.expiry_date/expiry",
        {"time_in_force": "GTD", "expiry_date": "20261102"},
    )
    yield case(
        GLOBAL,
        "body.time_in_force/gtd_market",
        {"order_type": "MARKET", "time_in_force": "GTD"},
        ["price"],
    )
    yield case(
        GLOBAL,
        values={
            "order_type": "STOP",
            "stop_price": 355,
            "time_in_force": "GTD",
            "expiry_date": "20261105",
            "close_method": "DESIGNATED",
            "position_id": "7",
        },
        omit=["price"],
    )
    yield case(
        "/v1/overseas/derivatives/orders/{order_id}/cancel",
        "body.quantity/full_remaining",
        {"quantity": 1},
    )
    for path, api in TABLE.items():
        if api["action"] == "replace":
            job, c = sample(path)
            yield (
                job,
                {**c, "original": {**c["original"], "filled_quantity": 1}},
                "context.original.filled_quantity/filled",
            )
            if api["asset"] == "kr-derivative":
                yield (
                    job,
                    {**c, "original": {**c["original"], "time_in_force": "IOC"}},
                    "context.original.time_in_force/fas_only",
                )
        for scope in ("cancel_type", "replace_type"):
            if scope in api["fields"]:
                yield case(path, "body.quantity/all", {"quantity": 2})
                yield case(
                    path, "body.quantity/remaining", {scope: "PARTIAL", "quantity": 3}
                )
        if "start_date" in api["fields"]:
            # @source https://developers.hanaw.com/apis/error-handling
            # 시작일·종료일 포함 30일. 평년 2월과 31일인 달을 모두 검사한다.
            for start, end, expect in [
                ("20260101", "20260101", "pass"),
                ("20260102", "20260101", "body.end_date/date_range"),
                ("20240131", "20240230", "body.end_date/date"),
                ("20240131", "20240229", "pass"),
                ("20240201", "20240301", "pass"),
                ("20240201", "20240302", "body.end_date/month"),
                ("20240301", "20240330", "pass"),
                ("20251220", "20260118", "pass"),
                ("20260131", "20260301", "pass"),
                ("20260131", "20260302", "body.end_date/month"),
                ("20260201", "20260302", "pass"),
                ("20261001", "20261030", "pass"),
                ("20261001", "20261031", "body.end_date/month"),
                ("20261001", "20261101", "body.end_date/month"),
                ("20260101", "20260202", "body.end_date/month"),
            ]:
                yield case(path, expect, {"start_date": start, "end_date": end})
    yield case(
        "/v1/domestic/derivatives/trade-summary",
        "body.end_date/future_date",
        {"end_date": "20261104"},
    )
