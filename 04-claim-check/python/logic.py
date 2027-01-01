"""AI 답변 검산

@source https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-daily  getDomesticStockCandleDaily  (2026-12-28)
@field candles[].date (string)
@official 일자(`YYYYMMDD`).
@field candles[].close_price (string)
@official 종가(원).
@rule 최근 N거래일 연속으로 주가가 올랐다는 주장을 KRX 수정 종가 N+1개로 검산합니다.
@edge 보합과 하락은 반례로 표시합니다. 종가가 부족하면 판정을 보류합니다.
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
    return {
        "daily": api.rows(
            "daily",
            {
                "symbol": opts["symbol"],
                "base_date": cutoff_date(opts, now),
                "exchange": "KRX",
                "price_adjustment_type": "ADJUSTED",
            },
            "candles",
            opts["days"] + 1,
        )
    }


def analyze(opts, data):
    if opts["as_of"] != "AUTO":
        date_key(opts.get("as_of"))
    rows = by_date(data["daily"], opts["as_of"])
    days = opts["days"]
    dates = sorted(rows)[-(days + 1) :]
    out = {
        "symbol": opts["symbol"],
        "days": days,
        "observations": len(dates),
        "verdict": "insufficient",
        "counterexamples": [],
    }
    if len(dates) <= days:
        return out
    for a, b in zip(dates, dates[1:]):
        prev, cur = (
            number(rows[a].get("close_price")),
            number(rows[b].get("close_price")),
        )
        if min(cur, prev) <= 0:
            raise ValueError("invalid_number")
        if cur <= prev:
            out["counterexamples"].append(
                {
                    "date": b,
                    "previous": prev,
                    "close": cur,
                    "kind": "flat" if cur == prev else "down",
                }
            )
    out.update(verdict=not out["counterexamples"], baseline=dates[0], end=dates[-1])
    return out
