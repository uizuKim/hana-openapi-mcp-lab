"""재접속 후 수신 공백 진단

@source https://developers.hanaw.com/apis/websocket-guide    (2026-12-28)
@source https://developers.hanaw.com/apis/domestic-stock/websocket/trades/krx  domestic.stocks.trades.krx  (2026-12-28)
@field data.trade_date (string)
@official 체결 일자(`YYYYMMDD`, KST).
@field data.accumulated_volume (string)
@official 당일 누적 거래량(주).
@field data.volume (string)
@official 체결 수량(주).
@source https://developers.hanaw.com/apis/domestic-stock/quotes/get-trade  getDomesticStockTrade  (2026-12-29)
@field time_type (string)
@official 시간 구분. 체결 내역을 어느 장 운영 구간까지 포함해 조회할지 지정하는 값입니다.
@field trades[].time (string)
@official 시각(`HHMMSS`).
@field trades[].accumulated_volume (string)
@official 누적거래량(주).
@source https://developers.hanaw.com/guides/order-policy    (2026-12-29)
@rule 연결이 끊긴 뒤 재구독까지 걸린 시간과 첫 체결을 받기까지 걸린 시간을 나눠 봅니다. KRX 당일 체결의 누적 거래량으로 두 기록 사이를 대조합니다.
@edge 재접속 뒤 처음 받은 체결은 중간 거래량에서 뺍니다. 날짜가 다르거나 앞뒤 체결 또는 중간 이력이 부족하면 미확인으로 둡니다.
"""

from bisect import bisect_right
from datetime import date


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


def symbol_key(symbol):
    if (
        not isinstance(symbol, str)
        or len(symbol) != 6
        or not symbol.isascii()
        or not symbol.isdigit()
    ):
        raise ValueError("invalid_symbol")
    return symbol


def history_time_type(now, day, gaps):
    """@rule 단절 기록이 있으면 양쪽 체결 시각을, 없으면 조회 시작 시각(KST)을 쓴다."""
    if now.weekday() >= 5:
        return "ALL_EXCEPT_EXPECTED"

    def regular(sec):
        # @edge 15시 30분 정각에 체결된 종가도 정규장에 포함한다.
        return 9 * 3600 <= sec <= 15 * 3600 + 30 * 60

    if not gaps:
        clock = now.hour * 3600 + now.minute * 60 + now.second
        return "REGULAR" if regular(clock) else "ALL_EXCEPT_EXPECTED"

    # @edge 한 번의 연속 조회에 같은 조건을 쓴다. 경계가 불분명하면 조회 범위를 좁히지 않는다.
    for gap in gaps:
        if not isinstance(gap, dict):
            raise ValueError("invalid_data")
        for side in ("before", "after"):
            point = gap.get(side)
            if (
                not isinstance(point, dict)
                or point.get("trade_date") != day
                or "trade_time" not in point
            ):
                return "ALL_EXCEPT_EXPECTED"
            if not regular(seconds(point["trade_time"])):
                return "ALL_EXCEPT_EXPECTED"
    return "REGULAR"


def collect(opts, api, now):
    symbol = symbol_key(opts["symbol"])
    day = now.strftime("%Y%m%d")
    observation = opts["observation"]
    if observation:
        if observation["date"] != day:
            raise ValueError("invalid_date")
        if observation["symbol"] != symbol:
            raise ValueError("inconsistent_symbol")
        if observation["exchange"] != "KRX" or not isinstance(
            observation["gaps"], list
        ):
            raise ValueError("invalid_data")
    gaps = observation.get("gaps", [])
    body = {
        "exchange": "KRX",
        "symbol": symbol,
        "time_type": history_time_type(now, day, gaps),
    }
    rows = api.rows("trades", body, "trades", opts["row_limit"])
    return {
        "date": day,
        "symbol": symbol,
        "exchange": "KRX",
        "trades": rows,
        "gaps": gaps,
    }


def diagnose(gap, day, index, ordered):
    off = seconds(gap["disconnected_at"])
    sub = seconds(gap["resubscribed_at"])
    if off > sub:
        raise ValueError("invalid_time")
    out = {
        "resubscribe_delay_seconds": sub - off,
        "first_frame_delay_seconds": None,
        "status": "unverified",
    }
    if (
        gap.get("after") is None
        or gap.get("after") == {}
        or gap.get("received_at") is None
    ):
        return {**out, "reason": "awaiting_frame"}
    recv = seconds(gap["received_at"])
    if recv < sub:
        raise ValueError("invalid_time")
    out["first_frame_delay_seconds"] = recv - sub
    before, after = gap["before"], gap["after"]
    if any(point["trade_date"] != day for point in (before, after)):
        return {**out, "reason": "date_mismatch"}
    t0, t1 = seconds(before["trade_time"]), seconds(after["trade_time"])
    if not t0 <= t1 <= recv or t0 > off:
        return {**out, "reason": "clock_mismatch"}
    a, b = integer(before["accumulated_volume"]), integer(after["accumulated_volume"])
    size = integer(after["volume"])
    if min(a, b, size) <= 0:
        raise ValueError("invalid_number")
    # @rule 재접속 직후 실제로 받은 첫 체결은 확인 대상에서 뺀다.
    expected = b - size - a
    if expected < 0:
        return {**out, "reason": "counter_reset_or_duplicate"}
    out["candidate_volume"] = expected
    first = index.get(a)
    if first is None or first[0] != t0 or index.get(b) != (t1, size):
        return {**out, "reason": "missing_or_conflicting_boundary"}
    lo, hi = bisect_right(ordered, a), bisect_right(ordered, b - size)
    previous = a
    prev_time = t0
    for key in ordered[lo:hi]:
        row = index[key]
        if row is None or key - previous != row[1] or not prev_time <= row[0] <= t1:
            return {**out, "reason": "inconsistent_history"}
        previous, prev_time = key, row[0]
    if previous != b - size or bisect_right(ordered, b) != hi + 1:
        return {**out, "reason": "incomplete_history"}
    return {
        **out,
        "status": "volume_reconciled" if expected else "no_intervening_volume",
        "matched_trades": hi - lo,
    }


def analyze(opts, data):
    if data["symbol"] != symbol_key(opts["symbol"]):
        raise ValueError("inconsistent_symbol")
    if data["exchange"] != "KRX":
        raise ValueError("invalid_data")
    day = date_key(data.get("date"))
    if (
        not isinstance(data["trades"], list)
        or not isinstance(data["gaps"], list)
        or len(data["gaps"]) > 1000
    ):
        raise ValueError("invalid_data")
    index = {}
    duplicate = conflicts = 0
    for row in data["trades"]:
        if row["trade_exchange"] != "KRX":
            raise ValueError("invalid_data")
        key = integer(row["accumulated_volume"])
        size = integer(row["volume"])
        if not 0 < size <= key:
            raise ValueError("invalid_number")
        value = (seconds(row["time"]), size)
        if key in index:
            if value == index[key]:
                duplicate += 1
            else:
                conflicts += 1
                index[key] = None
        else:
            index[key] = value
    ordered = sorted(index)
    reports = [diagnose(g, day, index, ordered) for g in data["gaps"]]
    return {
        "date": day,
        "symbol": data["symbol"],
        "history_rows": len(index),
        "duplicates": duplicate,
        "conflicts": conflicts,
        "needs_gap_log": not bool(reports),
        "unverified": sum(r["status"] == "unverified" for r in reports),
        "reports": reports,
    }
