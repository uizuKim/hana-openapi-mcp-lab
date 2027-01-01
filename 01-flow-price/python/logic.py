"""수급·주가 교차 검색

@source https://developers.hanaw.com/apis/domestic-stock/investor-flows/get-investor-flow  getDomesticStockInvestorFlow  (2026-12-28)
@field investor_flows[].foreign_net_buy_quantity (string)
@official 외국인계 순매수 수량(주).
@field investor_flows[].institution_net_buy_quantity (string)
@official 기관계 순매수 수량(주).
@source https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-daily  getDomesticStockCandleDaily  (2026-12-28)
@field candles[].close_price (string)
@official 종가(원).
@rule 최근 N거래일 동안 외국인계와 기관계가 각각 순매수했는데도 수정 종가가 기간 직전보다 낮아진 종목을 찾습니다.
@edge 외국인계에 기타 외국인을 다시 더하지 않습니다. 날짜가 빠지거나 숫자에 부호가 두 번 붙으면 해당 종목은 판정을 보류합니다.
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
    result = {}
    for sym in dict.fromkeys(opts["symbols"]):
        try:
            if not (len(sym) == 6 and sym.isalnum()):
                raise ValueError("invalid_symbol")
            base = {"symbol": sym, "exchange": opts["exchange"]}
            result[sym] = {
                "daily": api.rows(
                    "daily",
                    {**base, "price_adjustment_type": "ADJUSTED", "base_date": end},
                    "candles",
                    opts["days"] + 1,
                ),
                "flows": api.rows(
                    "flows", {**base, "end_date": end}, "investor_flows", opts["days"]
                ),
            }
        except ValueError as err:
            result[sym] = {"error": str(err)}
    return result


def evaluate(item, days, cutoff):
    prices = by_date(item.get("daily"), cutoff)
    if len(prices) <= days:
        raise ValueError("short_history")
    keys = sorted(prices)[-(days + 1) :]
    flows = by_date(item.get("flows"), cutoff)
    missing = [d for d in keys[1:] if d not in flows]
    if missing:
        return "excluded", {"reason": "missing_flows", "dates": missing}
    before = number(prices[keys[0]].get("close_price"))
    after = number(prices[keys[-1]].get("close_price"))
    if min(before, after) <= 0:
        raise ValueError("invalid_number")
    foreign = sum(number(flows[d].get("foreign_net_buy_quantity")) for d in keys[1:])
    inst = sum(number(flows[d].get("institution_net_buy_quantity")) for d in keys[1:])
    group = "matches" if foreign > 0 and inst > 0 and after < before else "other"
    return group, {
        "start": keys[1],
        "end": keys[-1],
        "baseline": keys[0],
        "foreign_shares": foreign,
        "institution_shares": inst,
        "return_pct": round((after - before) * 100 / before, 6),
    }


def analyze(opts, data):
    if opts["as_of"] != "AUTO":
        date_key(opts.get("as_of"))
    out = {
        "exchange": opts["exchange"],
        "price_basis": "ADJUSTED",
        "days": opts["days"],
        "matches": [],
        "other": [],
        "excluded": [],
    }
    for sym in dict.fromkeys(opts["symbols"]):
        item = data.get(sym, {})
        try:
            if not isinstance(item, dict):
                raise ValueError("invalid_data")
            if "error" in item:
                raise ValueError(item["error"])
            group, result = evaluate(item, opts["days"], opts["as_of"])
        except (KeyError, ValueError, TypeError, AttributeError) as e:
            name = str(e) if isinstance(e, ValueError) else "invalid_data"
            reason = (
                name
                if name
                in {
                    "invalid_number",
                    "short_history",
                    "invalid_date",
                    "duplicate_date",
                    "invalid_symbol",
                    "http_400",
                    "http_401",
                    "http_403",
                    "http_429",
                    "http_404",
                    "invalid_response",
                    "transport_error",
                    "cursor_cycle",
                    "missing_rows",
                    "page_limit",
                }
                else "invalid_data"
            )
            group, result = "excluded", {"reason": reason}
        out[group].append({"symbol": sym, **result})
    return out
