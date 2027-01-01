"""장중 거래량 급증

@source https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-minute  getDomesticStockCandleMinute  (2026-12-28)
@field candles[].time (string)
@official 시각(`HHMMSS`).
@field candles[].volume (string)
@official 거래량(주).
@rule 최근 N분의 KRX 거래량을 직전 N분과 비교해 설정한 배율 이상이면 표시합니다.
@edge 중간에 분봉이 빠지거나 직전 거래량이 0이면 계산을 보류합니다. 서버 조회에는 기준 시각에서 1분이 지난 봉만 씁니다.
"""


def seconds(s):
    if not isinstance(s, str) or not s.isascii() or len(s) != 6 or not s.isdigit():
        raise ValueError("invalid_time")
    h, m, z = int(s[:2]), int(s[2:4]), int(s[4:])
    if h > 23 or m > 59 or z > 59:
        raise ValueError("invalid_time")
    return h * 3600 + m * 60 + z


def integer(x):
    if not isinstance(x, str):
        raise ValueError("invalid_number")
    digits = x[1:] if x[:1] in ("+", "-") else x
    if not digits.isascii() or not digits.isdigit() or len(digits) > 15:
        raise ValueError("invalid_number")
    return int(x)


def collect(opts, api, now):
    today = now.strftime("%Y%m%d")
    clock = seconds(now.strftime("%H%M%S"))
    out = {}
    for sym in dict.fromkeys(opts["symbols"]):
        try:
            if len(sym) != 6 or not sym.isalnum():
                raise ValueError("invalid_symbol")
            bars = api.rows(
                "bars",
                {
                    "symbol": sym,
                    "base_date": today,
                    "exchange": "KRX",
                    "interval": "MINUTE_1",
                    "date_range": "TODAY",
                    "price_adjustment_type": "ORIGINAL",
                },
                "candles",
                opts["minutes"] * 2 + 2,
            )
            out[sym] = {
                "bars": [
                    r
                    for r in bars
                    if r["date"] == today and seconds(r["time"]) + 60 <= clock
                ]
            }
        except ValueError as e:
            out[sym] = {"error": str(e)}
    return out


def one(opts, item):
    count = opts["minutes"]
    if not isinstance(item["bars"], list):
        raise ValueError("invalid_data")
    bars = sorted(
        item["bars"], key=lambda r: (r.get("date") or "", r.get("time") or "")
    )[-2 * count :]
    if len(bars) < 2 * count:
        raise ValueError("short_history")
    times = [seconds(r.get("time")) for r in bars]
    if (
        not bars[0].get("date")
        or len({r.get("date") for r in bars}) > 1
        or any(b - a != 60 for a, b in zip(times, times[1:]))
    ):
        raise ValueError("missing_interval")
    values = [integer(r.get("volume")) for r in bars]
    if min(values) < 0:
        raise ValueError("invalid_number")
    a, b = sum(values[:count]), sum(values[count:])
    if not a:
        raise ValueError("zero_baseline")
    return {
        "date": bars[-1]["date"],
        "end": bars[-1]["time"],
        "previous_start": bars[0]["time"],
        "previous_end": bars[count - 1]["time"],
        "recent_start": bars[count]["time"],
        "previous": a,
        "recent": b,
        "ratio": round(b / a, 6),
        "spike": b / a >= opts["multiple"],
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
