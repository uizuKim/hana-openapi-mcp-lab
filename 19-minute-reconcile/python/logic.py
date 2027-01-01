"""체결로 만든 1분봉 검증

@source https://developers.hanaw.com/apis/domestic-stock/websocket/trades/krx  domestic.stocks.trades.krx  (2026-12-28)
@field data.trade_time (string)
@official 체결 시각(`HHMMSS`, KST).
@field data.current_price (string)
@official 현재가(원).
@field data.volume (string)
@official 체결 수량(주).
@source https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-minute  getDomesticStockCandleMinute  (2026-12-28)
@field candles[].time (string)
@official 시각(`HHMMSS`).
@field candles[].volume (string)
@official 거래량(주).
@source https://developers.hanaw.com/apis/websocket-guide    (2026-12-28)
@rule KRX 체결로 1분봉을 만들고 원주가 분봉의 시가·고가·저가·종가·거래량과 비교해 차이가 난 항목만 표시합니다.
@edge 온전히 수집한 분만 비교하고 같은 초의 체결 순서를 유지합니다. 분봉 시각이 시작인지 종료인지 구별하기 어려우면 판정을 보류합니다.
"""

import json
import time
from datetime import date

HOST = "ws-openapi.hanaw.com"
MAX_FRAMES = 200000


def check_symbol(symbol):
    if (
        not isinstance(symbol, str)
        or len(symbol) != 6
        or not symbol.isascii()
        or not symbol.isdigit()
    ):
        raise ValueError("invalid_symbol")


def capture(token, symbol, channels, duration):
    """@rule 정해진 시세 채널만 구독하고 오류 원문은 보관하지 않는다."""
    try:
        from websockets.exceptions import WebSocketException
        from websockets.sync.client import connect
    except ImportError:
        raise ValueError("unavailable_client") from None
    check_symbol(symbol)
    frames = []
    try:
        with connect(
            f"wss://{HOST}:19443",
            open_timeout=5,
            close_timeout=1,
            proxy=None,
            ping_interval=None,
            max_size=262144,
        ) as sock:
            # @rule 공식 시세 호스트와 경로를 확인한 뒤 구독한다.
            if (
                sock.protocol.uri.host != HOST
                or sock.protocol.uri.port != 19443
                or not sock.protocol.uri.secure
                or sock.protocol.uri.resource_name != "/"
                or getattr(sock.socket, "server_hostname", None) != HOST
            ):
                raise ValueError("transport_error")
            for index, channel in enumerate(channels):
                sub = {"channel": channel, "symbols": [symbol]}
                sock.send(
                    json.dumps(
                        {
                            "header": {"authorization": "Bearer " + token},
                            "body": {"subscribe": sub},
                        }
                    )
                )
                # @edge 다음 요청까지의 대기 중에도 첫 구독의 오류를 확인한다.
                until = time.monotonic() + (
                    duration if index == len(channels) - 1 else 0.55
                )
                while (remaining := until - time.monotonic()) > 0:
                    try:
                        frame = json.loads(sock.recv(timeout=remaining))
                    except TimeoutError:
                        break
                    if not isinstance(frame, dict):
                        raise ValueError("invalid_response")
                    if frame.get("type") == "error":
                        raise ValueError("subscription_error")
                    if (
                        frame.get("type") != "message"
                        or frame.get("channel") not in channels
                    ):
                        continue
                    if frame.get("symbol") != symbol:
                        raise ValueError("inconsistent_symbol")
                    if not isinstance(frame.get("data"), dict):
                        raise ValueError("invalid_response")
                    frames.append(frame)
                    if len(frames) >= MAX_FRAMES:
                        raise ValueError("capture_limit")
    except (WebSocketException, OSError):
        raise ValueError("transport_error") from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError("invalid_response") from None
    if not frames:
        raise ValueError("no_frames")
    return frames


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


FIELDS = ("open_price", "high_price", "low_price", "close_price", "volume")


def minute_window(start, end, partial, shift):
    # @rule 00초의 귀속과 REST 봉의 시각 표기는 서로 독립적이다. 체결과 관측 경계에 같은 기준을 적용한다.
    first, remainder = divmod(start - shift, 60)
    left = first + int(bool(remainder) or partial)
    right = (end - shift) // 60
    if left >= right:
        raise ValueError("incomplete_session")
    return left, right


def minute_rows(body, day, first, last, post):
    """@rule 비교에 필요한 당일 분봉을 모으면 연속 조회를 끝낸다."""
    rows, minutes, cursors = [], set(), set()
    for _ in range(65):
        page = post(body)
        candles = page.get("candles")
        if not isinstance(candles, list):
            raise ValueError("missing_rows")
        past = False
        for row in candles:
            if not isinstance(row, dict):
                raise ValueError("invalid_data")
            date_value = date_key(row.get("date"))
            # @edge TODAY 응답에도 직전 거래일이 섞일 수 있다. 같은 페이지의 당일 행은 끝까지 확인한다.
            if date_value < day:
                past = True
                continue
            if date_value > day:
                raise ValueError("invalid_date")
            sec = seconds(row.get("time"))
            if sec % 60:
                raise ValueError("invalid_time")
            minute = sec // 60
            if first <= minute <= last:
                if minute in minutes:
                    raise ValueError("duplicate_date")
                minutes.add(minute)
                rows.append(row)
        cursor = page.get("next_cursor")
        if len(minutes) == last - first + 1 or past or cursor in (None, ""):
            return rows
        if not isinstance(cursor, str) or cursor in cursors:
            raise ValueError("cursor_cycle")
        cursors.add(cursor)
        body = {**body, "cursor": cursor}
    raise ValueError("page_limit")


def collect(opts, api, now):
    frames = capture(
        api.token,
        opts["symbol"],
        ["domestic.stocks.trades.krx"],
        opts["capture_seconds"],
    )
    trades = [f["data"] for f in frames]
    day = date_key(trades[0]["trade_date"])
    if day != now.strftime("%Y%m%d") or any(t["trade_date"] != day for t in trades):
        raise ValueError("invalid_date")
    start, end = trades[0]["trade_time"], trades[-1]["trade_time"]
    # @edge 첫 체결과 마지막 체결이 포함된 분은 수집이 온전한지 알 수 없다.
    left, right = minute_window(
        seconds(start), seconds(end), True, int(opts["zero_second"] == "PREVIOUS")
    )
    body = {
        "symbol": opts["symbol"],
        "exchange": "KRX",
        "price_adjustment_type": "ORIGINAL",
        "interval": "MINUTE_1",
        "base_date": day,
        "date_range": "TODAY",
    }
    # @rule AUTO는 시작·종료 시각을 모두 대조하므로 양쪽 경계의 분봉이 필요하다.
    bars = minute_rows(
        body,
        day,
        left + int(opts["time_label"] == "END"),
        right - int(opts["time_label"] == "START"),
        lambda request: api.post("minutes", request),
    )
    return {
        "symbol": opts["symbol"],
        "date": day,
        "exchange": "KRX",
        "price_adjustment_type": "ORIGINAL",
        "start": start,
        "end": end,
        "partial_first": True,
        "trades": trades,
        "candles": bars,
    }


def hhmm(minute):
    return f"{minute // 60:02}{minute % 60:02}00"


def analyze(opts, data):
    check_symbol(opts["symbol"])
    if data["symbol"] != opts["symbol"]:
        raise ValueError("inconsistent_symbol")
    if data["exchange"] != "KRX" or data["price_adjustment_type"] != "ORIGINAL":
        raise ValueError("invalid_data")
    day = date_key(data.get("date"))
    start, end = seconds(data["start"]), seconds(data["end"])
    partial = data.get("partial_first", False)
    if type(partial) is not bool:
        raise ValueError("invalid_data")
    shift = int(opts["zero_second"] == "PREVIOUS")
    left, right = minute_window(start, end, partial, shift)
    if not isinstance(data["trades"], list) or not isinstance(data["candles"], list):
        raise ValueError("invalid_data")
    ticks = {}
    prev = -1
    included = 0
    for trade in data["trades"]:
        if trade.get("trade_date", day) != day:
            raise ValueError("invalid_date")
        sec = seconds(trade["trade_time"])
        if sec < prev:
            raise ValueError("invalid_time")
        prev = sec
        key = (sec - shift) // 60
        if not left <= key < right:
            continue
        price, volume = integer(trade["current_price"]), integer(trade["volume"])
        if price <= 0 or volume <= 0:
            raise ValueError("invalid_number")
        included += 1
        # @rule 동초 체결의 원래 순서가 시가와 종가를 결정한다.
        if key not in ticks:
            ticks[key] = [price, price, price, price, volume]
        else:
            x = ticks[key]
            x[1] = max(x[1], price)
            x[2] = min(x[2], price)
            x[3] = price
            x[4] += volume
            if x[4] > 9223372036854775807:
                raise ValueError("invalid_number")
    bars = {}
    for row in data["candles"]:
        if row["date"] != day:
            raise ValueError("invalid_date")
        sec = seconds(row["time"])
        if sec % 60:
            raise ValueError("invalid_time")
        key = sec // 60
        if key in bars:
            raise ValueError("duplicate_date")
        bars[key] = [integer(row[field]) for field in FIELDS]
    # @rule AUTO는 OHLCV가 모두 같은 분의 수를 비교한다. 동점이면 추정하지 않는다.
    scores = {
        label: sum(bar == bars.get(k + offset) for k, bar in ticks.items())
        for label, offset in (("START", 0), ("END", 1))
    }
    label = opts["time_label"]
    if label == "AUTO":
        label = (
            "UNRESOLVED"
            if scores["START"] == scores["END"]
            else max(scores, key=scores.get)
        )
    out = {
        "symbol": opts["symbol"],
        "date": day,
        "time_label": label,
        "exact_matches": scores,
        "included_trades": included,
        "ignored_trades": len(data["trades"]) - included,
        "complete_minutes": right - left,
        "compared": 0,
        "empty_minutes": 0,
        "differences": [],
    }
    if shift:
        out["zero_second"] = "PREVIOUS"
    if label == "UNRESOLVED":
        return out
    for key in range(left, right):
        a = ticks.get(key)
        b = bars.get(key + int(label == "END"))
        if a is None and b is None:
            out["empty_minutes"] += 1
            continue
        if a is None or b is None:
            out["differences"].append(
                {
                    "minute": hhmm(key),
                    "reason": "missing_trades" if a is None else "missing_candle",
                }
            )
            continue
        out["compared"] += 1
        if a != b:
            diffs = {
                f: {"ticks": x, "candle": y} for f, x, y in zip(FIELDS, a, b) if x != y
            }
            out["differences"].append({"minute": hhmm(key), "fields": diffs})
    return out
