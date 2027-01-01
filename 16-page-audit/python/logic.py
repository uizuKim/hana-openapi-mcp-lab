"""연속조회 검사

@source https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-daily  getDomesticStockCandleDaily  (2026-12-28)
@field next_cursor (string)
@official 다음 페이지 요청 키.
@field candles[].close_price (string)
@official 종가(원).
@source https://developers.hanaw.com/apis/rest-api-guide    (2026-12-28)
@rule 일봉을 여러 페이지로 받을 때 조회 키가 끊기거나 반복되는지 확인합니다. 날짜 순서와 중복, 같은 날짜의 값 차이도 검사합니다.
@edge 응답에 조회 키가 남아 있으면 미완료로 표시합니다. 빈 날짜만으로 거래일 누락을 단정하지 않습니다.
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


def cutoff_date(opts, now):
    latest = (now.date() - timedelta(days=1)).strftime("%Y%m%d")
    return (
        latest if opts["as_of"] == "AUTO" else min(latest, date_key(opts.get("as_of")))
    )


def collect(opts, api, now):
    body = {
        "symbol": opts["symbol"],
        "base_date": cutoff_date(opts, now),
        "exchange": "KRX",
    }
    out = []
    seen = set()
    cursor = ""
    for _ in range(opts["pages"]):
        # @rule 첫 요청은 조회 키를 생략하고 이후에는 직전 응답의 키를 그대로 쓴다.
        page = api.post("daily", {**body, "cursor": cursor} if cursor else body)
        out.append(
            {
                "cursor": cursor,
                "next_cursor": page.get("next_cursor"),
                "candles": page["candles"],
            }
        )
        cursor = page.get("next_cursor")
        if cursor is not None and not isinstance(cursor, str):
            raise ValueError("invalid_response")
        if not cursor or cursor in seen:
            break
        seen.add(cursor)
    return {"pages": out}


FIELDS = [
    "open_price",
    "high_price",
    "low_price",
    "close_price",
    "accumulated_volume",
    "accumulated_trade_amount",
    "change_direction",
    "ex_rights_type",
]


def analyze(opts, data):
    seen = {}
    requested = set()
    out = {
        key: []
        for key in (
            "cycles",
            "broken_links",
            "duplicates",
            "conflicts",
            "out_of_order",
            "changes",
        )
    }
    last = expected = ""
    count = 0
    stop = "empty"
    if not isinstance(data["pages"], list):
        raise ValueError("invalid_data")
    for n, page in enumerate(data["pages"], 1):
        cursor = "" if page.get("cursor") is None else page["cursor"]
        nxt = "" if page.get("next_cursor") is None else page["next_cursor"]
        if not isinstance(cursor, str) or not isinstance(nxt, str):
            raise ValueError("invalid_data")
        if cursor != expected or (n > 1 and not expected):
            out["broken_links"].append(n)
        requested.add(cursor)
        if not isinstance(page["candles"], list):
            raise ValueError("invalid_data")
        for row in page["candles"]:
            day = date_key(row.get("date"))
            count += 1
            if day > last and last:
                out["out_of_order"].append(day)
            if day in seen:
                first, old = seen[day]
                if old == row:
                    out["duplicates"].append(day)
                else:
                    out["conflicts"].append(day)
                    fields = {
                        k: {"first": old.get(k), "later": row.get(k)}
                        for k in FIELDS
                        if old.get(k) != row.get(k)
                    }
                    out["changes"].append(
                        {
                            "date": day,
                            "first_page": first,
                            "later_page": n,
                            "fields": fields,
                        }
                    )
            else:
                seen[day] = (n, row)
            last = day
        expected = nxt
        stop = "more" if nxt else "end"
        if nxt and nxt in requested:
            out["cycles"].append(n)
            stop = "cycle"
            break
    return {**out, "stop": stop, "rows": count, "unique_dates": len(seen)}
