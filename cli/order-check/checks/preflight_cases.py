"""Cross-language preflight cases with deterministic local quotes and account limits."""

import json
import os
import sqlite3
import sys
import time
from copy import deepcopy

from cases import CASH, CREDIT, FUTURE, GLOBAL, NIGHT, ROOT, TABLE, US

RULES = json.loads((ROOT / "preflight.json").read_bytes())
BASE = json.loads((ROOT / "snapshot.example.json").read_bytes())
BODY = json.loads((ROOT / "example.json").read_bytes())


def payload(value):
    return json.dumps(value, ensure_ascii=False).encode()


def record(url, body, **data):
    return {
        "url": url,
        "body": body,
        "data": {"code": RULES["reads"][url]["code"], **data},
    }


def codes(row):
    return {issue["code"] for issue in row["errors"] + row["warnings"]}


def compare(s):
    initial = s.calls
    snap = s.folder / "market.json"
    ctx = s.folder / "extra.json"

    def check(
        body=BODY,
        source=BASE,
        expected="pass",
        code=None,
        url=CASH,
        meta=None,
        show=False,
        raw=False,
        alerts=False,
    ):
        snap.write_bytes(payload(source))
        opts = ["check", "--url", url, "--body", "-", "--snapshot", str(snap)]
        if meta is not None:
            ctx.write_bytes(payload(meta))
            opts += ["--context", str(ctx)]
        if alerts:
            opts.append("--market-alerts")
        if show:
            opts.append("--show-limits")
        if not raw:
            opts.append("--json")
        r = s.run(opts, payload(body), raw=raw, rc=0 if expected == "pass" else 1)
        if raw:
            return r
        assert r["mode"] == "snapshot" and r["lookup_count"] == 0
        x = r["results"][0]
        assert x["status"] == expected, (url, expected, codes(x))
        if isinstance(code, set):
            assert codes(x) == code, (url, code, codes(x))
        else:
            assert not code or code in codes(x), (url, code, codes(x))
        return x["preflight"]

    a = check()
    assert a["instrument"]["quote_symbol"] == "005930"
    delegated = dict(
        BODY,
        **{
            k: "dummy-private-input"
            for k in TABLE[CASH]["fields"]
            if k.startswith("account_")
        },
    )
    for job, context in (
        (delegated, {"account_role": "AGENT"}),
        (BODY, {"wrap": True}),
    ):
        info = check(
            body=job, meta=context, expected="review", code="account_scope", show=True
        )
        assert info["instrument"] == info["capacity"] == {}
    check(meta={"instrument": "ETF"}, expected="invalid", code="instrument_conflict")
    exchange_fund = deepcopy(BASE)
    exchange_fund["symbols"][0].update(
        asset="kr-etf",
        order_symbol="KR70000D0009",
        quote_symbol="0000D0",
        venues=["KRX"],
    )
    exchange_fund["responses"][0]["body"]["symbol"] = "0000D0"
    exchange_fund["responses"][0]["data"]["quote"]["symbol"] = "0000D0"
    exchange_fund["responses"][2]["body"].update(symbol="KR70000D0009", price=70005)
    fund = dict(BODY, symbol="KR70000D0009", price=70005)
    check(fund, exchange_fund, meta={"instrument": "ETF"})
    check(fund, exchange_fund)
    check(dict(fund, exchange="NXT"), exchange_fund, "invalid", "venue_mismatch")
    # SOR 주문과 잔고·지정내역은 그대로 두고 상세 시세만 KRX로 제공한다.
    sor_fund = dict(fund, exchange="SOR")
    sor_market = deepcopy(exchange_fund)
    for part in sor_market["responses"]:
        if "exchange" in part["body"] and not part["url"].endswith("/quotes/full"):
            part["body"]["exchange"] = "SOR"
    for meta in (None, {"instrument": "ETF"}):
        info = check(sor_fund, sor_market, "review", {"venue_mismatch"}, meta=meta, alerts=True)
        assert info["instrument"]["limits"] == ["49000", "91000"]
        assert info["market"]["sessions"] == ["KRX 정규장 접속매매", "NXT 메인마켓"]
    credit_market = deepcopy(sor_market)
    credit_market["responses"][2] = record(
        "/v1/domestic/stocks/credit-buyable",
        sor_market["responses"][2]["body"],
        credit_buyable={"quantity": 3, "amount": 210015, "min_amount": 210015, "min_quantity": 3},
    )
    info = check(
        dict(sor_fund, credit_type="01"), credit_market, "review", {"venue_mismatch"}, CREDIT
    )
    assert info["instrument"]["limits"] == ["49000", "91000"]
    wrong_venue = deepcopy(sor_market)
    wrong_venue["responses"][0]["body"]["exchange"] = "SOR"
    check(sor_fund, wrong_venue, "review", {"venue_mismatch", "snapshot_missing"})
    check(
        fund,
        exchange_fund,
        "invalid",
        "instrument_conflict",
        meta={"instrument": "STOCK"},
    )
    setup = deepcopy(BASE)
    for part in setup["responses"]:
        if "exchange" in part["body"]:
            part["body"]["exchange"] = "SOR"
    info = check(dict(BODY, exchange="SOR"), setup)
    assert info["market"]["sessions"] == ["KRX 정규장 접속매매", "NXT 메인마켓"]
    check(
        dict(BODY, exchange="SOR", time_in_force="IOC"),
        dict(setup, as_of_time="152000"),
        "invalid",
        "session_condition",
    )
    setup["symbols"][0]["venues"] = ["KRX"]
    check(dict(BODY, exchange="SOR"), setup, "review", "venue_mismatch")
    check(source=dict(BASE, symbols=[]), expected="review", code="symbol_mapping")
    x = deepcopy(BASE)
    x["symbols"][0].update(
        order_symbol="KR7005931001", quote_symbol="005935", venues=["KRX"]
    )
    x["responses"][0]["body"]["symbol"] = "005935"
    x["responses"][0]["data"]["quote"]["symbol"] = "005935"
    x["responses"][2]["body"]["symbol"] = "KR7005931001"
    preferred = dict(BODY, symbol="KR7005931001")
    assert check(preferred, x)["instrument"]["quote_symbol"] == "005935"
    check(dict(preferred, exchange="NXT"), x, "invalid", "venue_mismatch")
    check(source=x, expected="review", code="symbol_mapping")
    x["responses"][0]["body"]["symbol"] = "005931"
    check(preferred, x, "review", "snapshot_missing")
    assert a["instrument"]["limits"] == ["49000", "91000"]
    assert a["market"]["allowed_order_types"] == ["LIMIT", "MARKET"]
    assert set(a["capacity"]) == {"basis", "currency"}
    c = check(show=True)["capacity"]
    assert (
        c["order_amount"] == "140000"
        and c["min_amount"] == "350000"
        and c["quantity"] == "10"
    )
    assert "350,000" not in check(raw=True)
    assert "미수 없는 금액 350,000" in check(show=True, raw=True)
    for t in (
        "083000",
        "085959",
        "090000",
        "151959",
        "152000",
        "152959",
        "160000",
        "195959",
    ):
        x = deepcopy(BASE)
        x["as_of_time"] = t
        x["responses"][0]["data"]["quote"]["time"] = t
        check(source=x)
    for t in (
        "075959",
        "082959",
        "153000",
        "153959",
        "154000",
        "155959",
        "200000",
        "235959",
    ):
        check(
            source=dict(BASE, as_of_time=t),
            expected="invalid",
            code="session_type" if "154000" <= t < "160000" else "session_closed",
        )
    check(
        source=dict(BASE, as_of_date="20261227"),
        expected="invalid",
        code="session_closed",
    )
    check(meta={"trading_day": False}, expected="invalid", code="session_closed")
    check(meta={"as_of_time": "101501"}, expected="invalid", code="clock_mismatch")
    check(meta={"market_code": "NS"}, expected="invalid", code="preflight_context")
    check(
        body=dict(BODY, time_in_force="IOC"),
        source=dict(BASE, as_of_time="152000"),
        expected="invalid",
        code="session_condition",
    )
    check(body=dict(BODY, quantity=5))
    check(body=dict(BODY, quantity=6), expected="review", code="settlement_risk")
    check(body=dict(BODY, quantity=11), expected="invalid", code="quantity_exceeded")
    for price in (48950, 49000, 91000, 91100):
        x = deepcopy(BASE)
        x["responses"][2]["body"]["price"] = price
        if price in (49000, 91000):
            check(dict(BODY, price=price), x)
        else:
            check(dict(BODY, price=price), x, "invalid", "outside_limits")
    for k, v, exp in [
        ("symbol", "000660", "quote_mismatch"),
        ("date", "20261228", "quote_day"),
        ("time", "256010", "quote_day"),
        ("time", "101501", "quote_day"),
        ("lower_limit_price", "0", "limit_unavailable"),
        ("upper_limit_price", "40000", "limit_unavailable"),
        ("upper_limit_price", "", "limit_unavailable"),
        ("lower_limit_price", True, "limit_unavailable"),
        ("listing_status_name", "관리종목", "status_review"),
        ("listing_status_name", "dummy-private-input", "status_review"),
        ("listing_status_name", "거래정지", "halted"),
        ("listing_status_name", "매매거래정지", "halted"),
    ]:
        x = deepcopy(BASE)
        x["responses"][0]["data"]["quote"][k] = v
        check(source=x, expected="invalid" if exp == "halted" else "review", code=exp)
    x = deepcopy(BASE)
    x["responses"][0]["data"]["quote"].update(
        listing_status_name="배당락", is_intraday_traded="N"
    )
    assert check(source=x)["instrument"]["listing"] == "corporate_action"
    x = deepcopy(BASE)
    x["responses"][1]["data"]["next_cursor"] = "page2"
    check(source=x, expected="review", code="snapshot_missing")
    more = deepcopy(x["responses"][1])
    more["body"]["cursor"] = "page2"
    x["responses"].append(more)
    check(source=x, expected="review", code="halt_incomplete")
    more["data"].update(
        next_cursor="",
        symbols=[
            {
                "symbol": "005930",
                "designation_date": "20261229",
                "designation_release_date": "",
            }
        ],
    )
    check(source=x, expected="invalid", code="halted")
    more["data"]["symbols"][0]["designation_release_date"] = "20261229"
    check(source=x, expected="review", code="status_review")
    more["data"]["symbols"][0].update(
        designation_date="20261201", designation_release_date="20261228"
    )
    check(source=x)
    for idx, (_, reason, label) in enumerate(RULES["designations"], 4):
        x = deepcopy(BASE)
        assert x["responses"][idx]["body"]["reason"] == reason
        entry = {
            "symbol": "005930",
            "designation_date": "20261228",
            "designation_release_date": "00000000",
        }
        x["responses"][idx]["data"]["symbols"] = [entry]
        check(source=x)
        assert check(
            source=x, expected="review", code="market_designation", alerts=True
        )["instrument"]["designations"] == [label]
        entry["designation_release_date"] = "20261228"
        check(source=x, alerts=True)
    x = deepcopy(BASE)
    x["responses"][1]["data"]["symbols"] = [{"symbol": "  "}]
    check(source=x, expected="review", code="halt_incomplete")
    x = deepcopy(BASE)
    page = x["responses"][5]
    for i in range(RULES["max_pages"] - 1):
        page["data"]["next_cursor"] = "p" + str(i)
        page = deepcopy(page)
        page["body"]["cursor"] = "p" + str(i)
        x["responses"].append(page)
    page["data"]["next_cursor"] = ""
    check(source=x, alerts=True)
    page["data"]["next_cursor"] = "p_next"
    check(source=x, alerts=True, expected="review", code="halt_incomplete")
    for field, val, issue in [
        ("quantity", 0, "quantity_exceeded"),
        ("quantity", "", "capacity_unavailable"),
        ("quantity", -1, "capacity_unavailable"),
        ("quantity", True, "capacity_unavailable"),
        ("min_amount", 139999, "settlement_risk"),
        ("min_amount", None, "capacity_unavailable"),
    ]:
        x = deepcopy(BASE)
        x["responses"][2]["data"]["buyable"][field] = val
        check(
            source=x,
            expected="invalid" if issue == "quantity_exceeded" else "review",
            code=issue,
        )
    for code in ("XB2162", "XB2167", "TS0520", "TS1023", "UNKNOWN"):
        x = deepcopy(BASE)
        x["responses"][2]["data"].update(
            code=code, message="dummy-private-input", buyable={"quantity": 0}
        )
        hard = code != "UNKNOWN"
        a = check(
            source=x,
            expected="invalid" if hard else "review",
            code=code if hard else "api_rejected",
            show=True,
        )
        assert "quantity" not in a["capacity"]
    x = deepcopy(BASE)
    x["responses"][3]["data"]["balance"]["orderable_amount"] = 139999
    check(source=x, expected="review", code="account_cash")
    x = deepcopy(BASE)
    x["responses"][2]["body"]["symbol"] = "KR7000660001"
    check(source=x, expected="review", code="snapshot_missing")
    x = deepcopy(BASE)
    x["responses"][2]["body"]["price"] = 69900
    check(source=x, expected="review", code="snapshot_missing")
    x = deepcopy(BASE)
    x["responses"] = (
        x["responses"][:2]
        + [
            record(
                "/v1/domestic/stocks/sellable",
                BASE["responses"][2]["body"],
                sellable={"quantity": 2},
            )
        ]
        + x["responses"][4:]
    )
    check(dict(BODY, side="SELL"), x)
    check(dict(BODY, side="SELL", quantity=3), x, "invalid", "quantity_exceeded")
    x["responses"][2] = record(
        "/v1/domestic/stocks/credit-buyable",
        BASE["responses"][2]["body"],
        credit_buyable={
            "quantity": 3,
            "amount": 139999,
            "min_amount": 140000,
            "min_quantity": 2,
        },
    )
    check(dict(BODY, credit_type="01"), x, "invalid", "amount_exceeded", CREDIT)
    x["responses"][2]["data"]["credit_buyable"]["amount"] = 140000
    check(dict(BODY, credit_type="01"), x, url=CREDIT)
    check(
        dict(BODY, credit_type="11", loan_id=1, side="SELL"),
        x,
        "review",
        "capacity_scope",
        CREDIT,
    )
    market = {k: v for k, v in BODY.items() if k != "price"}
    market["order_type"] = "MARKET"
    x = deepcopy(BASE)
    x["responses"][2]["body"] = {"symbol": BODY["symbol"], "order_type": "MARKET"}
    assert "order_amount" not in check(market, x, show=True)["capacity"]
    check(market, dict(x, as_of_time="160000"), "invalid", "TS2715")
    for t, order, expected in [
        ("080000", "LIMIT", "pass"),
        ("084959", "LIMIT", "pass"),
        ("085000", "LIMIT", "TS1224"),
        ("090029", "LIMIT", "TS1224"),
        ("090030", "LIMIT", "pass"),
        ("152000", "LIMIT", "TS1225"),
        ("153000", "LIMIT", "clock"),
        ("154000", "LIMIT", "pass"),
        ("154000", "MARKET", "TS1222"),
        ("155959", "AFTER_HOURS_CLOSE", "capacity_scope"),
        ("160000", "AFTER_HOURS_CLOSE", "TS1243"),
    ]:
        x = deepcopy(BASE)
        x["as_of_time"] = t
        for r in x["responses"]:
            if "exchange" in r["body"]:
                r["body"]["exchange"] = "NXT"
        x["responses"][0]["data"]["quote"]["time"] = t
        b = dict(BODY if order == "LIMIT" else market, order_type=order, exchange="NXT")
        if order == "MARKET":
            b["time_in_force"] = "IOC"
        check(
            b,
            x,
            "pass"
            if expected == "pass"
            else "review"
            if expected == "capacity_scope"
            else "invalid",
            None if expected == "pass" else expected,
        )
    overseas(check)
    derivatives(check)
    malformed(s, snap)
    stock_ticks(s, snap)
    buying_power(s, snap)
    live_helper(s)
    local_cache(s, snap, ctx)
    return s.calls - initial


def overseas(check):
    b = {
        "symbol": "AAPL",
        "market": "US",
        "price": 0.29,
        "side": "BUY",
        "order_type": "LIMIT",
        "quantity": 3,
    }
    os_root = "/v1/overseas/stocks/"
    x = dict(
        BASE,
        as_of_time="233000",
        responses=[
            record(
                os_root + "quotes",
                {"symbol": "AAPL", "market_code": "NS"},
                quote={"currency": "USD", "trading_unit": "1", "session": "0"},
            ),
            record(
                os_root + "buyable",
                {"symbol": "AAPL", "market": "US", "price": 0.29},
                buyable={"amount": "0.87", "quantity": 3},
            ),
        ],
    )
    c = {"market_code": "NS"}
    r = check(b, x, "review", "quote_scope", US, c, True)
    assert (
        r["capacity"]["order_amount"] == "0.87" and r["market"]["quote_session"] == "0"
    )
    assert r["market"]["sessions"] == ["정규장"]
    assert check(
        b,
        dict(x, as_of_date="20260715", as_of_time="223000"),
        "review",
        "quote_scope",
        US,
        c,
    )["market"]["sessions"] == ["정규장"]
    assert check(
        b,
        dict(x, as_of_date="20261226", as_of_time="035000"),
        "review",
        "quote_scope",
        US,
        c,
    )["market"]["sessions"] == ["정규장"]
    check(
        b,
        dict(x, as_of_date="20261228", as_of_time="035000"),
        "invalid",
        "session_closed",
        US,
        c,
    )
    check(b, x, "invalid", "preflight_context", US, {"market_code": "DN"})
    check(b, x, "invalid", "preflight_context", US, {"market_code": "HS"})
    check(dict(b, symbol="A\u001b[2J"), x, "invalid", "string", US, c)
    check(dict(b, symbol="A???"), x, "invalid", "preflight_context", US, c)
    x["responses"][1]["data"]["buyable"]["amount"] = "0.869999999999999999"
    check(b, x, "invalid", "amount_exceeded", US, c)
    x["responses"][1] = record(
        os_root + "sellable",
        {"symbol": "AAPL", "market": "US"},
        sellable={"quantity": 3},
    )
    b["side"] = "SELL"
    check(b, x, "review", "quote_scope", US, c)
    q = x["responses"][0]["data"]["quote"]
    q["session"] = "4"
    check(b, x, "invalid", "session_closed", US, c)
    q.update(session="1", trading_unit="2")
    check(b, x, "invalid", "lot_size", US, c)


def derivatives(check):
    b = {
        "symbol": "KR4A01730006",
        "order_type": "LIMIT",
        "side": "BUY",
        "quantity": 2,
        "price": 350.05,
    }
    c = {"instrument": "KOSPI200_FUTURE", "position_effect": "OPEN"}
    kd = "/v1/domestic/derivatives/"
    q = {
        "upper_limit_price": "400",
        "lower_limit_price": "300",
        "dynamic_upper_limit_price": "355.05",
        "dynamic_lower_limit_price": "349",
        "last_trading_date": "20270311",
    }
    x = dict(
        BASE,
        symbols=[
            {
                "asset": "kr-future",
                "order_symbol": "KR4A01730006",
                "quote_symbol": "A0173000",
                "venues": ["KRX"],
            }
        ],
        responses=[
            record(
                kd + "quotes/full",
                {"symbol": "A0173000", "exchange": "KOSPI200_FUTURES"},
                quote=q,
            ),
            record(
                kd + "buyable-with-fee",
                {k: b[k] for k in ("symbol", "price", "order_type")},
                buyable={"open_quantity": 2, "close_quantity": 1},
            ),
            record(kd + "balance", {}, balance={"orderable_total_amount": 1234500}),
        ],
    )
    assert check(b, x, url=FUTURE, meta=c, show=True)["capacity"]["basis"] == "OPEN"
    check(
        b, x, "invalid", "quantity_exceeded", FUTURE, dict(c, position_effect="CLOSE")
    )
    check(b, x, "review", "position_effect", FUTURE, {"instrument": c["instrument"]})
    check(
        b,
        x,
        "invalid",
        "preflight_context",
        FUTURE,
        dict(c, quote_exchange="STOCK_FUTURES"),
    )
    q["dynamic_lower_limit_price"] = "350.10"
    check(b, x, "invalid", "outside_dynamic_limits", FUTURE, c)
    q.update(dynamic_lower_limit_price="350.05", last_trading_date="20261228")
    check(b, x, "invalid", "last_trade", FUTURE, c)
    q["last_trading_date"] = "20261229"
    check(b, dict(x, as_of_time="152000"), "invalid", "session_closed", FUTURE, c)
    assert check(b, dict(x, as_of_time="151959"), url=FUTURE, meta=c)["market"][
        "intervals"
    ] == [["151000", "152000"]]
    check(
        dict(b, time_in_force="IOC"),
        dict(x, as_of_time="151000"),
        "invalid",
        "session_condition",
        FUTURE,
        c,
    )
    q["last_trading_date"] = "20270311"
    check(b, dict(x, as_of_time="154500"), "invalid", "session_closed", FUTURE, c)
    x["responses"][0]["body"]["exchange"] = "NIGHT_KOSPI200_FUTURES"
    check(b, dict(x, as_of_time="175000"), "review", "capacity_scope", NIGHT, c)
    q["last_trading_date"] = "20261229"
    check(b, dict(x, as_of_time="175000"), "invalid", "last_trade", NIGHT, c)
    check(b, dict(x, as_of_time="055959"), "review", "capacity_scope", NIGHT, c)
    q["last_trading_date"] = "20270311"
    check(b, dict(x, as_of_time="060000"), "invalid", "night_hours", NIGHT, c)
    check(
        b,
        dict(x, as_of_date="20261226", as_of_time="055959"),
        "review",
        "capacity_scope",
        NIGHT,
        c,
    )
    check(
        b,
        dict(x, as_of_date="20261228", as_of_time="055959"),
        "invalid",
        "session_closed",
        NIGHT,
        c,
    )
    od = "/v1/overseas/derivatives/"
    b = dict(b, symbol="MESH27", price=5000.25)
    c = {"quote_symbol": "MESH7", "session_group": "CME", "tick_size": 0.25}
    x = dict(
        BASE,
        symbols=[
            {
                "asset": "global-future",
                "order_symbol": "MESH27",
                "quote_symbol": "MESH7",
                "venues": ["CME"],
            }
        ],
        responses=[
            record(
                od + "quotes",
                {"symbol": "MESH7", "exchange": "FUTURES"},
                quote={"current_price": "5000.00"},
            ),
            record(
                od + "buyable",
                {"symbol": "MESH27", "price": 5000.25},
                buyable={"quantity": 2},
            ),
        ],
    )
    check(b, x, "review", "quote_scope", GLOBAL, c)
    check(b, x, "invalid", "preflight_context", GLOBAL, dict(c, quote_symbol="ESH7"))
    assert (
        check(
            b,
            x,
            "review",
            "quote_scope",
            GLOBAL,
            {"session_group": "CME", "tick_size": 0.25},
        )["instrument"]["quote_symbol"]
        == "MESH7"
    )
    check(b, dict(x, as_of_time="070000"), "invalid", "session_closed", GLOBAL, c)
    check(b, dict(x, as_of_date="20260715"), "review", "session_review", GLOBAL, c)
    check(dict(b, quantity=3), x, "invalid", "quantity_exceeded", GLOBAL, c)


def malformed(s, snap):
    args = ["check", "--url", CASH, "--body", str(ROOT / "example.json"), "--json"]
    for extra in (
        ["--snapshot", "-", "--live"],
        ["--profile", "main"],
        ["--show-limits"],
        ["--market-alerts"],
        ["--live", "--profile", "../main"],
        ["--live", "--live"],
        ["--live", "--profile", "a b"],
    ):
        assert s.run(args + extra, rc=2)["error"] == "usage"
    for value in (
        {},
        dict(BASE, symbols=None),
        dict(BASE, symbols=BASE["symbols"] * 2),
        dict(BASE, symbols=[{}]),
        dict(BASE, as_of_date="20260230"),
        dict(BASE, as_of_time="246000"),
        dict(BASE, responses=None),
        dict(BASE, responses=BASE["responses"] * 2),
        dict(BASE, responses=[{"url": CASH, "body": BODY, "data": {}}]),
    ):
        assert (
            s.run(args + ["--snapshot", "-"], payload(value), rc=2)["error"]
            == "snapshot_invalid"
        )
    snap.write_bytes(payload(BASE))
    one = {"url": CASH, "body": BODY}
    both = s.run(
        ["check", "--batch", "-", "--json", "--snapshot", str(snap)],
        payload([one, one]),
        rc=0,
    )
    assert all(
        row["preflight"]["capacity"]["batch"] == {"status": "reserved"}
        for row in both["results"]
    )
    assert "unsupported_order" in codes(
        s.run(
            ["check", "--batch", "-", "--json", "--snapshot", str(snap)],
            payload(
                [{"url": "/v1/domestic/stocks/balance", "body": {"exchange": "KRX"}}]
            ),
            rc=1,
        )["results"][0]
    )


def local_cache(s, snap, ctx):
    # @rule 홈 디렉터리를 격리한 뒤 실제 v1 색인 구조에서 표준코드만 대조한다.
    folder = s.folder / ".hana-symbol"
    folder.mkdir(exist_ok=True)
    path = folder / "v1.sqlite3"
    assert not path.exists()
    code = BODY["symbol"]
    now = int(time.time())
    single = ["check", "--url", CASH, "--body", "-", "--json"]
    body = payload(dict(BODY, price=70005))
    common = payload(dict(BODY, price=70000))

    def fallback():
        # A missing or expired cache is an ordinary offline check.
        plain = s.run(single, common, rc=0)["results"][0]
        assert plain["status"] == "pass" and not codes(plain)
        uncertain = s.run(single, body, rc=0)["results"][0]
        assert uncertain["status"] == "review" and codes(uncertain) == {"tick_context"}

    def run(*extra):
        before = path.read_bytes()
        result = s.run(single + list(extra), body)["results"][0]
        assert before == path.read_bytes()
        return result

    fallback()
    assert not path.exists()
    db = sqlite3.connect(path)
    try:
        db.executescript("""
            CREATE TABLE stamp (id INTEGER PRIMARY KEY, checked INTEGER);
            CREATE TABLE instrument (id INTEGER PRIMARY KEY, asset TEXT, payload TEXT);
            CREATE TABLE terms (term TEXT, id INTEGER, PRIMARY KEY(term,id)) WITHOUT ROWID;
        """)
        db.execute("INSERT INTO stamp VALUES(1,?)", (now,))
        db.execute(
            "INSERT INTO instrument VALUES(1,'kr-stock',?)",
            (json.dumps(BASE["symbols"][0]),),
        )
        db.execute("INSERT INTO terms VALUES(?,1)", (code,))
        db.commit()
        valid = path.read_bytes()
        row = run()
        assert row["pricing"] == {
            "basis": "master",
            "instrument": "STOCK",
            "tick_size": "100",
        }
        assert codes(row) == {"tick"}
        for meta, issue in (
            ({"instrument": "ETF"}, "instrument_conflict"),
            ({"tick_size": 5}, "tick_conflict"),
        ):
            ctx.write_bytes(payload(meta))
            row = run("--context", str(ctx))
            assert {"tick", issue} == codes(row) and row["pricing"][
                "tick_size"
            ] == "100"
        snap.write_bytes(payload(dict(BASE, symbols=[])))
        row = run("--snapshot", str(snap))
        assert "pricing" not in row and "tick_context" in codes(row)
        for stamp in (now - 86400, now + 3600):
            db.execute("UPDATE stamp SET checked=?", (stamp,))
            db.commit()
            fallback()
            assert "pricing" not in run()
        db.execute("UPDATE stamp SET checked=?", (now,))
        db.execute(
            "INSERT INTO instrument SELECT 2, asset, payload FROM instrument WHERE id=1"
        )
        db.execute("INSERT INTO terms VALUES(?,2)", (code,))
        db.commit()
        assert "pricing" not in run()
        db.execute("DELETE FROM terms WHERE id=2")
        for obj in (
            "{",
            json.dumps(dict(BASE["symbols"][0], order_symbol="KR7005931001")),
            json.dumps(dict(BASE["symbols"][0], asset="kr-etf")),
        ):
            db.execute("UPDATE instrument SET payload=? WHERE id=1", (obj,))
            db.commit()
            assert "pricing" not in run()
        db.execute("DROP TABLE stamp")
        db.commit()
        assert codes(run()) == {"cache_unavailable", "tick_context"}
    finally:
        db.close()
    try:
        for broken in (b"", valid[: len(valid) // 2]):
            path.write_bytes(broken)
            for data, extra in ((common, set()), (body, {"tick_context"})):
                for flags, rc in (([], 0), (["--strict"], 1)):
                    result = s.run(single + flags, data, rc=rc)
                    row = result["results"][0]
                    assert row["status"] == "review" and "pricing" not in row
                    assert codes(row) == {"cache_unavailable"} | extra
                    assert result["sent"] is False and path.read_bytes() == broken
        path.write_bytes(valid)
        assert codes(run()) == {"tick"}
        assert s.run(single, common, rc=0)["results"][0]["status"] == "pass"
    finally:
        path.unlink()


def stock_ticks(s, snap):
    # @rule 경계 가격은 주문 단가로 판정한다. 시세 응답의 범위와 호가 단위 오류를 구분한다.
    def run(source, bodies):
        snap.write_bytes(payload(source))
        args = ["check", "--batch", "-", "--snapshot", str(snap), "--json"]
        return s.run(args, payload([{"url": CASH, "body": b} for b in bodies]))[
            "results"
        ]

    points = [
        (1999, 1),
        (2000, 5),
        (2001, 5),
        (4995, 5),
        (5000, 10),
        (5005, 10),
        (19990, 10),
        (20000, 50),
        (20010, 50),
        (49950, 50),
        (50000, 100),
        (50050, 100),
        (180600, 100),
        (180650, 100),
        (199900, 100),
        (200000, 500),
        (200100, 500),
        (200500, 500),
        (499500, 500),
        (500000, 1000),
        (500500, 1000),
    ]
    rows = run(BASE, [dict(BODY, price=p) for p, _ in points])
    for (price, unit), row in zip(points, rows, strict=True):
        assert row["pricing"] == {
            "instrument": "STOCK",
            "basis": "master",
            "tick_size": str(unit),
        }
        assert ("tick" in codes(row)) == bool(price % unit)
        if price % unit:
            assert row["preflight"]["capacity"] == {}

    for code, asset, kind, price, unit in [
        ("KR70000D0009", "kr-etf", "ETF", 70005, 5),
        ("KR70000D0009", "kr-etf", "ETF", 1999, 1),
        ("KRG502400291", "kr-stock", "ETN", 70005, 5),
        ("KRG502400291", "kr-stock", "ETN", 1999, 1),
        ("KRA733209290", "kr-stock", "ELW", 1999, 5),
        ("KR8000000000", "kr-stock", "STOCK", 70005, 100),
    ]:
        x = deepcopy(BASE)
        x["symbols"][0].update(asset=asset, order_symbol=code)
        row = run(x, [dict(BODY, price=price, symbol=code)])[0]
        assert row["pricing"] == {
            "instrument": kind,
            "basis": "master",
            "tick_size": str(unit),
        }
        assert ("tick" in codes(row)) == bool(price % unit)
        assert ("elw_lot" in codes(row)) == (kind == "ELW")
    x = deepcopy(BASE)
    x["symbols"][0]["order_symbol"] = "KYG123456789"
    row = run(x, [dict(BODY, price=70005, symbol="KYG123456789")])[0]
    assert "pricing" not in row and "tick_context" in codes(row)
    row = run(dict(BASE, symbols=[]), [dict(BODY, price=70005)])[0]
    assert "pricing" not in row and {"tick_context", "symbol_mapping"} <= codes(row)


def buying_power(s, snap):
    def buy(q=2, **opts):
        return {"url": CASH, "body": dict(BODY, quantity=q, **opts)}

    def run(jobs, source=BASE, show=True, raw=False):
        snap.write_bytes(payload(source))
        opts = ["check", "--batch", "-", "--snapshot", str(snap)]
        if show:
            opts.append("--show-limits")
        if not raw:
            opts.append("--json")
        result = s.run(opts, payload(jobs), raw=raw)
        if raw:
            return result
        assert result["lookup_count"] == 0
        return result["results"]

    def detail(row):
        return row["preflight"]["capacity"].get("batch", {})

    # @edge 2주 통과, 4주 부족, 3주로 잔액 소진. 거절 건은 금액과 수량을 차감하지 않는다.
    jobs = json.loads((ROOT / "cash-batch.example.json").read_bytes())
    rows = run(jobs)
    assert [r["status"] for r in rows] == ["pass", "invalid", "pass"]
    assert [detail(r) for r in rows] == [
        {
            "status": "reserved",
            "before": "350000",
            "reserved": "140000",
            "after": "210000",
        },
        {
            "status": "insufficient",
            "before": "210000",
            "reserved": "0",
            "after": "210000",
            "shortfall": "70000",
        },
        {"status": "reserved", "before": "210000", "reserved": "210000", "after": "0"},
    ]
    assert codes(rows[1]) == {"batch_cash_exceeded"}
    assert all(r["preflight"]["capacity"]["orderable_amount"] == "350000" for r in rows)
    hidden = run(jobs, show=False)
    for a, b in zip(rows, hidden, strict=True):
        assert a["status"] == b["status"] and codes(a) == codes(b)
        assert detail(b) == {"status": detail(a)["status"]}
    assert "350000" not in str(hidden) and "210000" not in str(hidden)
    assert "부족액 70,000" in run(jobs, raw=True)
    assert "210,000" not in run(jobs, show=False, raw=True)

    # @edge 입력 순서대로 반영한다. 조회 순서와 잘못된 주문은 잔액에 영향을 주지 않는다.
    first, second, third = run([buy(4), buy(2), buy(1)])
    assert detail(first)["after"] == "70000" and "batch_cash_exceeded" in codes(second)
    assert detail(third)["after"] == "0"
    for bad, code in (
        (buy(11), "quantity_exceeded"),
        (buy(1, price=70005), "tick"),
        (buy(6), "settlement_risk"),
        (buy(1, price=70100), "snapshot_missing"),
    ):
        first, second = run([bad, buy(5)])
        assert code in codes(first) and detail(first).get("status") != "reserved"
        assert detail(second)["after"] == "0"
    assert all(
        "session_closed" in codes(row) and not detail(row)
        for row in run([buy(), buy()], dict(BASE, as_of_date="20270102"))
    )
    rows = run([buy(2), buy(2)], dict(BASE, responses=BASE["responses"][:3]))
    assert all(
        "snapshot_missing" in codes(r) and detail(r) == {"status": "skipped"}
        for r in rows
    )

    # @rule 현금 한도와 동일 조건의 잔여 매수가능수량을 각각 검증한다.
    x = deepcopy(BASE)
    cap = x["responses"][2]["data"]["buyable"]
    cap["quantity"] = 3
    a, b, c = run([buy(), buy(), buy(1)], x)
    assert codes(b) == {"batch_quantity_exceeded"} and detail(c)["after"] == "140000"
    cap.update(quantity=10, min_quantity=3)
    a, b, c = run([buy(), buy(), buy(1)], x)
    assert codes(b) == {"settlement_risk"} and detail(c)["after"] == "140000"
    cap.update(min_quantity=5, min_amount=210000)
    assert "settlement_risk" in codes(run([buy(), buy()], x)[1])

    # @edge 매도 체결을 가정하지 않는다. 미확정 시장가가 먼저 오면 뒤 주문도 확인이 필요하다.
    x = deepcopy(BASE)
    x["responses"].append(
        record(
            "/v1/domestic/stocks/sellable",
            BASE["responses"][2]["body"],
            sellable={"quantity": 10},
        )
    )
    rows = run([buy(3), buy(2, side="SELL"), buy(3)], x)
    assert [r["status"] for r in rows] == ["pass", "pass", "invalid"] and detail(
        rows[2]
    )["shortfall"] == "70000"
    x = deepcopy(BASE)
    market = buy(order_type="MARKET")
    del market["body"]["price"]
    req = deepcopy(x["responses"][2])
    req["body"] = {"symbol": BODY["symbol"], "order_type": "MARKET"}
    x["responses"].append(req)
    rows = run([market, buy()], x)
    assert all(
        "batch_review" in codes(r) and detail(r) == {"status": "unavailable"}
        for r in rows
    )
    assert detail(run([buy(), market], x)[0])["after"] == "210000"

    multi_market(run, buy, detail)
    maximum_batch(run, buy, detail)


def maximum_batch(run, buy, detail):
    # @edge 최대 입력 500건. 금액이 부족하거나 호가 단위가 어긋난 행은 뒤 주문에서 사용하지 않는다.
    x = deepcopy(BASE)
    budget = 35_000_000
    x["responses"][3]["data"]["balance"]["orderable_amount"] = budget
    prices = [70000 + i * 100 for i in range(7)]
    x["responses"].pop(2)
    for price in prices:
        r = deepcopy(BASE["responses"][2])
        r["data"]["buyable"].update(
            quantity=1000, min_quantity=1000, min_amount=price * 1000
        )
        r["body"]["price"] = price
        x["responses"].append(r)
    jobs = [
        buy(1 + i % 3, price=prices[i % 7] + (50 if i % 17 == 0 else 0))
        for i in range(500)
    ]
    rows = run(jobs, x)
    for i, (job, row) in enumerate(zip(jobs, rows, strict=True)):
        assert row["index"] == i
        b = job["body"]
        if i % 17 == 0:
            assert codes(row) == {"tick"} and not detail(row)
            continue
        cost = b["quantity"] * b["price"]
        state = detail(row)
        assert int(state["before"]) == budget
        if cost > budget:
            assert codes(row) == {"batch_cash_exceeded"}
            assert int(state["shortfall"]) == cost - budget
            assert state["reserved"] == "0"
        else:
            assert row["status"] == "pass" and int(state["reserved"]) == cost
            budget -= cost
        assert int(state["after"]) == budget
    assert budget < min(prices)


def multi_market(run, buy, detail):
    # @rule 종목, 거래소, 가격이 달라도 같은 계좌의 원화 현금을 공유한다.
    x = deepcopy(BASE)
    x["symbols"].append(
        dict(x["symbols"][0], order_symbol="KR7000660001", quote_symbol="000660")
    )
    quote = deepcopy(x["responses"][0])
    quote["body"]["symbol"] = quote["data"]["quote"]["symbol"] = "000660"
    limit = deepcopy(x["responses"][2])
    limit["body"]["symbol"] = "KR7000660001"
    x["responses"].extend([quote, limit])
    another = buy(3, symbol="KR7000660001")
    assert detail(run([buy(3), another], x)[1])["shortfall"] == "70000"
    for venue in ("NXT", "SOR"):
        for i in (0, 1, 3):
            r = deepcopy(BASE["responses"][i])
            r["body"]["exchange"] = venue
            if i == 3:
                r["data"]["balance"]["orderable_amount"] = 450000
            x["responses"].append(r)
    first, second, last = run(
        [buy(3), buy(3, exchange="NXT"), buy(2, exchange="SOR")], x
    )
    assert detail(first)["after"] == "140000" and detail(second)["shortfall"] == "70000"
    assert detail(last)["after"] == "0"

    x = deepcopy(BASE)
    x["responses"][3]["data"]["balance"]["orderable_amount"] = 250000
    x["responses"][0]["data"]["quote"].update(
        lower_limit_price="125100", upper_limit_price="232000"
    )
    for price in (180600, 193400):
        r = deepcopy(BASE["responses"][2])
        r["body"]["price"] = price
        r["data"]["buyable"].update(quantity=1, min_quantity=1, min_amount=price)
        x["responses"].append(r)
    for price, left in ((180600, "69400"), (193400, "56600")):
        a, b = run([buy(1, price=price), buy(1, price=374000 - price)], x)
        assert detail(a)["after"] == left and detail(b) == {
            "before": left,
            "reserved": "0",
            "after": left,
            "shortfall": "124000",
            "status": "insufficient",
        }

    # @edge 신용 한도로 현금 한도를 늘리지 않는다.
    x = deepcopy(BASE)
    x["responses"].append(
        record(
            "/v1/domestic/stocks/credit-buyable",
            BASE["responses"][2]["body"],
            credit_buyable={
                "quantity": 6,
                "amount": 210000,
                "min_quantity": 6,
                "min_amount": 420000,
            },
        )
    )
    credit = {"url": CREDIT, "body": dict(BODY, credit_type="01")}
    a, b = run([credit, credit], x)
    assert detail(a)["after"] == "70000" and detail(b)["shortfall"] == "70000"
    a, b, c = run([buy(3), credit, buy(2)], x)
    assert codes(b) == {"batch_review"} and detail(c)["after"] == "0"


def live_helper(s):
    # No credentials. Restrict PATH to a temporary directory and verify every outgoing read.
    original = os.environ.get("PATH")
    pinned = os.environ.get("TRADING_OPENAPI_HELPER_DIR")
    folder = s.folder / "helper"
    folder.mkdir()
    opts = [
        "check",
        "--url",
        CASH,
        "--body",
        "-",
        "--live",
        "--profile",
        "preflight_case",
        "--json",
    ]
    try:
        os.environ["PATH"] = str(folder)
        os.environ["TRADING_OPENAPI_HELPER_DIR"] = str(folder)
        r = s.run(opts, payload(BODY), rc=1)
        assert "secure_missing" in codes(r["results"][0])
        assert r["lookup_count"] == 0
        if os.name == "nt":
            return
        # 이전 명령으로 종목 검색이나 계좌 조회를 넘기지 않는다.
        for name in ("hana-symbol", "hana-secure"):
            legacy = folder / name
            legacy.write_text(
                "#!" + sys.executable + "\nfrom pathlib import Path\n"
                "Path(__file__).with_name('legacy-called').touch()\n",
                encoding="utf8",
            )
            legacy.chmod(0o700)
        r = s.run(opts, payload(BODY), rc=1)
        assert "secure_missing" in codes(r["results"][0]) and not r["lookup_count"]
        assert not (folder / "legacy-called").exists()
        master = folder / "trading-openapi-symbol"
        master.write_text("#!" + sys.executable + "\n" + SYMBOL, encoding="utf8")
        master.chmod(0o700)
        program = folder / "trading-openapi-secure"
        fixture = folder / "sample.json"
        fixture.write_bytes(payload(BASE["responses"]))
        program.write_text("#!" + sys.executable + "\n" + FAKE, encoding="utf8")
        program.chmod(0o700)

        def mode(value):
            (folder / "mode").write_text(value, encoding="utf8")

        mode("normal")
        # A corrupt database cannot be repaired by querying account data.
        cache = s.folder / ".hana-symbol" / "v1.sqlite3"
        cache.parent.mkdir(exist_ok=True)
        assert not cache.exists()
        cache.touch()
        try:
            r = s.run(opts, payload(dict(BODY, price=70000)), rc=1)
            assert "cache_unavailable" in codes(r["results"][0])
            assert not r["lookup_count"] and not (folder / "called").exists()
            ctx = folder / "clock.json"
            ctx.write_bytes(payload({"as_of_time": "120000"}))
            r = s.run(opts + ["--context", str(ctx)], payload(BODY), rc=1)
            assert {"cache_unavailable", "clock_mismatch"} <= codes(r["results"][0])
            assert not r["lookup_count"] and not (folder / "called").exists()
        finally:
            cache.unlink()
        # @rule 기본 검사와 실시간 사전 검사는 같은 로컬 마스터를 쓴다.
        offline = ["check", "--url", CASH, "--body", "-", "--json"]
        for args in (offline, opts):
            r = s.run(args, payload(dict(BODY, price=70005)), rc=1)
            assert r.get("lookup_count", 0) == 0 and "tick" in codes(r["results"][0])
            assert r["results"][0]["pricing"] == {
                "basis": "master",
                "instrument": "STOCK",
                "tick_size": "100",
            }
        assert not (folder / "called").exists()
        r = s.run(opts, payload(BODY))
        assert (
            r["lookup_count"] == 4
            and r["results"][0]["preflight"]["instrument"]["listing"] == "normal"
        )
        assert "350000" not in str(r)
        mode("alerts")
        assert s.run(opts + ["--market-alerts"], payload(BODY))["lookup_count"] == 9
        before = (folder / "called").read_text()
        r = s.run(opts, payload(dict(BODY, quantity=0)), rc=1)
        assert not r["lookup_count"] and (folder / "called").read_text() == before
        for failure in ("stale", "near", "ambiguous"):
            mode(failure)
            row = s.run(offline, payload(dict(BODY, price=70005)))["results"][0]
            assert "pricing" not in row and "tick_context" in codes(row)
            r = s.run(opts, payload(BODY), rc=1)
            assert "symbol_mapping" in codes(r["results"][0]) and r["lookup_count"] == 2
        mode("missing")
        r = s.run(opts, payload(BODY), rc=1)
        assert "profile_missing" in codes(r["results"][0]) and r["lookup_count"] == 0
        mode("mismatch")
        assert "secure_failed" in codes(s.run(opts, payload(BODY), rc=1)["results"][0])
        mode("bad_code")
        assert "XB2162" in codes(s.run(opts, payload(BODY), rc=1)["results"][0])
        mode("malformed")
        assert "secure_failed" in codes(s.run(opts, payload(BODY), rc=1)["results"][0])
        assert not (folder / "legacy-called").exists()
    finally:
        if pinned is None:
            os.environ.pop("TRADING_OPENAPI_HELPER_DIR", None)
        else:
            os.environ["TRADING_OPENAPI_HELPER_DIR"] = pinned
        if original is None:
            os.environ.pop("PATH", None)
        else:
            os.environ["PATH"] = original


SYMBOL = r"""
from pathlib import Path
import json,sys
assert sys.argv[1:]==["--no-config","preview","--offline","--json"]
assert sys.stdin.read()=="KR7005930003\n"
mode=Path("mode").read_text()
row=dict(asset="kr-stock",order_symbol="KR7005930003",quote_symbol="005930",venues=["KRX","NXT"])
near=dict(row,order_symbol="KR7005931001",quote_symbol="005935")
rows=[near] if mode=="near" else [row,row] if mode=="ambiguous" else [near,row]
print(json.dumps(dict(ok=True,cache=dict(stale=mode=="stale"),query="KR7005930003",results=rows)))
"""

FAKE = r"""
from pathlib import Path
from datetime import datetime,timezone,timedelta
import json,sys
assert sys.argv[1:]==["--no-config","--profile","preflight_case","request","--batch","-","--format","json","--mode","async","--jobs","4","--sign","all"]
root=Path(__file__).resolve().parent
with (root/"called").open("a")as file:file.write("1")
mode=(root/"mode").read_text()
if mode=="malformed":print("dummy-private-input");sys.exit(1)
jobs=json.load(sys.stdin)
items=json.loads((root/"sample.json").read_bytes())
if mode in ("stale","near","ambiguous"):items=items[2:4]
elif mode!="alerts":items=items[:4]
assert len(jobs)==len(items)
if "quote" in items[0]["data"]:items[0]["data"]["quote"].update(date=datetime.now(timezone(timedelta(hours=9))).strftime("%Y%m%d"),time="000000")
out=[]
for i,(job,r) in enumerate(zip(jobs,items)):
    assert job=={"id":"r"+str(i),"url":r["url"],"body":r["body"]}
    assert "orders/" not in job["url"]
    data=r["data"]
    data["message"]="dummy-private-input"
    if mode=="bad_code" and "buyable" in data:data["code"]="XB2162"
    out.append(dict(id=job["id"],index=i,attempts=0 if mode=="missing" else 1,ok=mode!="missing",http_status=200,product="210" if mode=="mismatch" else "010",data=data,code=data["code"],error="product_not_configured" if mode=="missing" else None))
print(json.dumps(out))
sys.exit(int(mode=="missing"))
"""


def verify_contracts(document, docs=None):
    spec = document["paths"]
    assert len(RULES["orders"]) == 6 and len(RULES["reads"]) == 18
    secure = ROOT.parent / "secure-request" / "routes.json"
    routes = json.loads(secure.read_bytes()) if secure.exists() else None
    for url, item in RULES["reads"].items():
        assert url in spec and "orders/" not in url and url not in RULES["orders"]
        action = spec[url]["post"]
        if docs is not None:
            page = docs / (
                item["source"].removeprefix("https://developers.hanaw.com/") + ".md"
            )
            assert url in page.read_text(encoding="utf8")
        query = action["requestBody"]["content"]["application/json"]["schema"]
        if url == "/v1/domestic/stocks/quotes/full":
            exchange = query["properties"]["exchange"]
            text = " ".join(exchange.get("description", "").split())
            if "KRX" not in exchange["enum"] or "ETF는 `KRX`로 지정해야 합니다" not in text:
                raise ValueError(f"Review the ETF quote exchange for {url}")
        if routes is not None:
            assert routes[url]["product"] == item["product"]
            assert set(routes[url]["required"]) == set(query.get("required", []))
            assert set(routes[url]["types"]) == set(query.get("properties", {}))
        result = action["responses"]["200"]["content"]["application/json"]
        assert result["example"]["code"] == item["code"]
        fields = {
            k: v
            for block in result["schema"]["allOf"]
            for k, v in block.get("properties", {}).items()
        }
        if url.endswith("market-designations"):
            assert (
                "next_cursor" in fields
                and {"symbol", "designation_date", "designation_release_date"}
                <= fields["symbols"]["items"]["properties"].keys()
            )
            reason = query["properties"]["reason"]["description"]
            for code in ["28", *(entry[1] for entry in RULES["designations"])]:
                assert "`" + code + "`" in reason
        elif "quote" in fields:
            needed = {
                "/v1/domestic/stocks/quotes/full": {
                    "symbol",
                    "date",
                    "time",
                    "listing_status_name",
                    "upper_limit_price",
                    "lower_limit_price",
                },
                "/v1/domestic/derivatives/quotes/full": {
                    "last_trading_date",
                    "upper_limit_price",
                    "lower_limit_price",
                    "dynamic_upper_limit_price",
                    "dynamic_lower_limit_price",
                },
                "/v1/overseas/stocks/quotes": {"currency", "session", "trading_unit"},
                "/v1/overseas/derivatives/quotes": {"current_price"},
            }
            assert needed[url] <= fields["quote"]["properties"].keys()
        elif url.endswith("/balance"):
            amount = (
                "orderable_amount" if "/stocks/" in url else "orderable_total_amount"
            )
            assert amount in fields["balance"]["properties"]
        else:
            name = url.rsplit("/", 1)[-1].removesuffix("-with-fee").replace("-", "_")
            required = {"quantity"}
            if "/domestic/derivatives/" in url:
                required = {"open_quantity", "close_quantity"}
            if name in ("buyable", "credit_buyable") and "/domestic/stocks/" in url:
                required.update(("min_amount", "min_quantity"))
            if name == "credit_buyable" or (
                name == "buyable" and "/overseas/stocks/" in url
            ):
                required.add("amount")
            assert required <= fields[name]["properties"].keys(), url
    print("official read schemas", len(RULES["reads"]))
