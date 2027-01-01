"""기관별 매매 비교

@source https://developers.hanaw.com/apis/domestic-stock/investor-flows/get-investor-flow  getDomesticStockInvestorFlow  (2026-12-28)
@field investor_flows[].pension_fund_net_buy_quantity (string)
@official 연기금 순매수 수량(주).
@field investor_flows[].financial_investment_net_buy_quantity (string)
@official 금융투자 순매수 수량(주).
@rule 기관계가 순매수한 날에 연기금과 금융투자도 함께 샀는지 확인합니다. 한쪽이라도 순매도한 날짜를 따로 표시합니다.
@edge 기관계 합계에 세부 주체의 매매량을 다시 더하지 않습니다. 0은 매수와 매도 어느 쪽에도 넣지 않습니다.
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


def by_date(rows, cutoff):
    index = {}
    if not isinstance(rows, list):
        raise ValueError("invalid_data")
    for row in rows:
        key = date_key(row.get("date"))
        if cutoff != "AUTO" and key > cutoff:
            continue
        if key in index:
            raise ValueError("duplicate_date")
        index[key] = row
    return index


def number(v):
    if (
        not isinstance(v, str)
        or not v.removeprefix("+").removeprefix("-").isascii()
        or not v.lstrip("+-").isdigit()
        or len(v.lstrip("+-")) > 15
        or len(v) - len(v.lstrip("+-")) > 1
    ):
        raise ValueError("invalid_number")
    return int(v)


def cutoff_date(opts, now):
    latest = (now.date() - timedelta(days=1)).strftime("%Y%m%d")
    return (
        latest if opts["as_of"] == "AUTO" else min(latest, date_key(opts.get("as_of")))
    )


def collect(opts, api, now):
    end = cutoff_date(opts, now)
    out = {}
    for sym in dict.fromkeys(opts["symbols"]):
        try:
            if len(sym) != 6 or not sym.isalnum():
                raise ValueError("invalid_symbol")
            out[sym] = {
                "flows": api.rows(
                    "flows",
                    {"symbol": sym, "exchange": opts["exchange"], "end_date": end},
                    "investor_flows",
                    opts["days"],
                )
            }
        except ValueError as e:
            out[sym] = {"error": str(e)}
    return out


def one(opts, item):
    m = by_date(item["flows"], opts["as_of"])
    if len(m) < opts["days"]:
        raise ValueError("short_history")
    keys = sorted(m)[-opts["days"] :]
    count = both = 0
    diff = []
    for d in keys:
        row = m[d]
        total = number(row.get("institution_net_buy_quantity"))
        pension = number(row.get("pension_fund_net_buy_quantity"))
        inv = number(row.get("financial_investment_net_buy_quantity"))
        if total <= 0:
            continue
        count += 1
        if min(pension, inv) > 0:
            both += 1
        if min(pension, inv) < 0:
            diff.append(
                {"date": d, "total": total, "pension": pension, "financial": inv}
            )
    return {
        "start": keys[0],
        "end": keys[-1],
        "institution_buy_days": count,
        "both_buy_days": both,
        "divergence": diff,
    }


def analyze(opts, data):
    if opts["as_of"] != "AUTO":
        date_key(opts.get("as_of"))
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

    return {"exchange": opts["exchange"], "rows": rows, "excluded": excluded}
