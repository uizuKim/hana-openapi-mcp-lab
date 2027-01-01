"""여러 종목의 시세 시각 비교

@source https://developers.hanaw.com/apis/domestic-stock/quotes/get-quote-full  getDomesticStockQuoteFull  (2026-12-28)
@field quote.time (string)
@official 시각(`HHMMSS`).
@field quote.is_intraday_traded (string)
@official 장중 체결 생성 여부.
@field quote.accumulated_trade_amount (string)
@official 누적거래대금(원).
@rule 같은 시장에서 가장 최근 시세를 기준으로, 시각 차이가 허용 범위를 넘는 종목을 표시합니다.
@edge 당일 체결이 없거나 조회에 실패한 종목은 비교에서 뺍니다. 시각 차이만으로 서버가 얼마나 지연됐는지는 알 수 없습니다.
"""

from datetime import datetime


def integer(x):
    if not isinstance(x, str):
        raise ValueError("invalid_number")
    digits = x[1:] if x[:1] in ("+", "-") else x
    if not digits.isascii() or not digits.isdigit() or len(digits) > 15:
        raise ValueError("invalid_number")
    return int(x)


def decimal(x):
    if not isinstance(x, str):
        raise ValueError("invalid_number")
    parts = (x[1:] if x[:1] in ("+", "-") else x).split(".")
    if (
        len(parts) > 2
        or len(x) > 22
        or not all(v.isascii() and v.isdigit() for v in parts)
    ):
        raise ValueError("invalid_number")
    return float(x)


def collect(opts, api, now):
    out = {}
    for sym in dict.fromkeys(opts["symbols"]):
        try:
            if len(sym) != 6 or not sym.isalnum():
                raise ValueError("invalid_symbol")
            out[sym] = api.post("quote", {"symbol": sym, "exchange": opts["exchange"]})
        except ValueError as e:
            out[sym] = {"error": str(e)}
    return out


def one(opts, item):
    q = item["quote"]
    if q["is_intraday_traded"] == "N":
        raise ValueError("no_trades")
    if q["is_intraday_traded"] != "Y":
        raise ValueError("invalid_data")
    if not isinstance(q.get("date"), str) or not isinstance(q.get("time"), str):
        raise ValueError("invalid_time")
    if len(q["date"]) != 8 or len(q["time"]) != 6:
        raise ValueError("invalid_time")
    stamp = q["date"] + q["time"]
    try:
        if not stamp.isascii() or not stamp.isdigit():
            raise ValueError
        parsed = datetime.strptime(stamp, "%Y%m%d%H%M%S")
    except ValueError:
        raise ValueError("invalid_time") from None
    return {
        "as_of_kst": stamp,
        "_time": parsed,
        "price_krw": integer(q.get("current_price")),
        "change_pct": decimal(q.get("change_rate")),
        "turnover_krw": integer(q.get("accumulated_trade_amount")),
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
            if item.get("quote", {}).get("symbol", sym) != sym:
                raise ValueError("inconsistent_symbol")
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

    latest = max((row["_time"] for row in rows), default=None)
    for row in rows:
        lag = int((latest - row.pop("_time")).total_seconds())
        row.update(lag_seconds=lag, stale=lag > opts["tolerance"])
    return {
        "exchange": opts["exchange"],
        "latest_kst": latest.strftime("%Y%m%d%H%M%S") if latest else None,
        "rows": rows,
        "excluded": excluded,
    }
