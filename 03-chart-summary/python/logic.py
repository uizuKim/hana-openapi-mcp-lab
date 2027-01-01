"""차트 요약

@source https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-daily  getDomesticStockCandleDaily  (2026-12-28)
@field candles[].high_price (string)
@official 고가(원).
@field candles[].low_price (string)
@official 저가(원).
@field candles[].accumulated_volume (string)
@official 누적거래량(주).
@rule KRX 수정주가 일봉에서 최고가·최저가와 최대 거래량을 기록한 날짜를 모두 찾습니다.
@edge 동률이면 날짜순으로 보여 줍니다. 서버에서 조회할 때는 당일 일봉을 제외합니다.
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
                "daily": api.rows(
                    "daily",
                    {
                        "symbol": sym,
                        "exchange": "KRX",
                        "base_date": end,
                        "price_adjustment_type": "ADJUSTED",
                    },
                    "candles",
                    opts["days"],
                )
            }
        except ValueError as e:
            out[sym] = {"error": str(e)}
    return out


def one(opts, item):
    m = by_date(item["daily"], opts["as_of"])
    days = opts["days"]
    if len(m) < days:
        raise ValueError("short_history")
    dates = sorted(m)[-days:]
    row = {"start": dates[0], "end": dates[-1]}
    for label, key, func in [
        ("high", "high_price", max),
        ("low", "low_price", min),
        ("volume", "accumulated_volume", max),
    ]:
        values = [number(m[d].get(key)) for d in dates]
        if min(values) < 0:
            raise ValueError("invalid_number")
        extreme = func(values)
        row[label] = {
            "value": extreme,
            "dates": [d for d, v in zip(dates, values) if v == extreme],
        }
    return row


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
    return {"rows": rows, "excluded": excluded, "price_basis": "ADJUSTED"}
