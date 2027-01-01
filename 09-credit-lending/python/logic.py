"""신용·대차 잔고 비교

@source https://developers.hanaw.com/apis/domestic-stock/credit/get-credit-balance-daily  getDomesticStockCreditBalanceDaily  (2026-12-28)
@field credit_balances[].settlement_date (string)
@official 결제일자(`YYYYMMDD`).
@field credit_balances[].margin_loan_balance_quantity (string)
@official 신용융자 잔고 수량(주).
@source https://developers.hanaw.com/apis/domestic-stock/credit/get-securities-lending-daily  getDomesticStockSecuritiesLendingDaily  (2026-12-28)
@field securities_lending[].date (string)
@official 일자(`YYYYMMDD`).
@field securities_lending[].balance_quantity (string)
@official 대차 잔고 수량(주).
@rule 최근 N개 관측값으로 신용융자 잔고와 대차 잔고의 변화량을 각각 계산하고, 두 잔고가 서로 반대로 움직였는지 확인합니다.
@edge 신용은 결제일, 대차는 집계일을 표시합니다. 대차 잔고를 공매도 수량으로 간주하지 않습니다.
"""

from datetime import date, timedelta


def date_key(value):
    if (
        not isinstance(value, str)
        or len(value) != 8
        or not value.isascii()
        or not value.isdigit()
    ):
        raise ValueError("invalid_date")
    try:
        date.fromisoformat(value[:4] + "-" + value[4:6] + "-" + value[6:])
    except ValueError:
        raise ValueError("invalid_date") from None
    return value


def integer(x):
    if not isinstance(x, str):
        raise ValueError("invalid_number")
    digits = x[1:] if x[:1] in ("+", "-") else x
    if not digits.isascii() or not digits.isdigit() or len(digits) > 15:
        raise ValueError("invalid_number")
    return int(x)


def collect(opts, api, now):
    n = opts["observations"]
    end = now.strftime("%Y%m%d")
    common = opts["date_mode"] == "common"
    limit = 200 if common else n
    start = (now - timedelta(days=365 if common else n * 2 + 10)).strftime("%Y%m%d")
    out = {}
    for sym in dict.fromkeys(opts["symbols"]):
        try:
            if len(sym) != 6 or not sym.isalnum():
                raise ValueError("invalid_symbol")
            credit = api.rows("credit", {"symbol": sym}, "credit_balances", limit)
            lending = api.rows(
                "lending",
                {"symbol": sym, "start_date": start, "end_date": end},
                "securities_lending",
                limit,
            )
            out[sym] = {"credit": credit, "lending": lending}
        except ValueError as e:
            out[sym] = {"error": str(e)}
    return out


def index(rows, day, field):
    if not isinstance(rows, list):
        raise ValueError("invalid_data")
    m = {}
    for r in rows:
        key = date_key(r.get(day))
        if key in m:
            raise ValueError("duplicate_date")
        m[key] = integer(r.get(field))
        if m[key] < 0:
            raise ValueError("invalid_number")
    return m


def change(m, n):
    if len(m) < n:
        raise ValueError("short_history")
    keys = sorted(m)[-n:]
    return {"start": keys[0], "end": keys[-1], "delta_shares": m[keys[-1]] - m[keys[0]]}


def one(opts, item):
    n = opts["observations"]
    credit = index(item["credit"], "settlement_date", "margin_loan_balance_quantity")
    lending = index(item["lending"], "date", "balance_quantity")
    # @rule 공통 날짜를 고르면 두 계열이 같은 시작일과 종료일을 쓰도록 먼저 날짜를 맞춘다.
    if opts["date_mode"] == "common":
        common = credit.keys() & lending.keys()
        credit = {d: credit[d] for d in common}
        lending = {d: lending[d] for d in common}
    a = change(credit, n)
    b = change(lending, n)
    return {
        "date_mode": opts["date_mode"],
        "credit": a,
        "lending": b,
        "opposite": a["delta_shares"] * b["delta_shares"] < 0,
    }


def analyze(opts, data):
    rows = []
    excluded = []
    for sym in dict.fromkeys(opts["symbols"]):
        try:
            item = data.get(sym)
            if not isinstance(item, dict):
                raise ValueError("unavailable")
            if "error" in item:
                # @edge 지정한 오류 식별자만 내보내고 원문은 반환하지 않는다.
                reason = item["error"]
                if reason not in [
                    "invalid_symbol",
                    "http_400",
                    "http_401",
                    "http_403",
                    "http_404",
                    "http_429",
                    "transport_error",
                    "invalid_response",
                    "cursor_cycle",
                    "missing_rows",
                    "page_limit",
                ]:
                    reason = "unavailable"
                excluded.append({"symbol": sym, "reason": reason})
                continue
            result = one(opts, item)
            rows.append({"symbol": sym, **result})
        except (KeyError, ValueError, TypeError, AttributeError, IndexError) as exc:
            reason = str(exc) if isinstance(exc, ValueError) else "invalid_data"
            excluded.append(
                {
                    "symbol": sym,
                    "reason": reason
                    if reason
                    in {
                        "unavailable",
                        "invalid_number",
                        "invalid_date",
                        "invalid_time",
                        "duplicate_date",
                        "missing_interval",
                        "short_history",
                        "zero_baseline",
                        "invalid_data",
                        "no_trades",
                        "inconsistent_symbol",
                        "incomplete_session",
                    }
                    else "invalid_data",
                }
            )

    return {"rows": rows, "excluded": excluded}
