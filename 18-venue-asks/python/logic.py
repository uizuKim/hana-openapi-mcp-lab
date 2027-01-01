"""KRX·NXT 호가 비교

@source https://developers.hanaw.com/apis/domestic-stock/websocket/orderbook/krx  domestic.stocks.orderbook.krx  (2026-12-28)
@field data.quote_received_time (string)
@official 호가 접수 시각(`HHMMSS`, KST).
@field data.market_session (string)
@official 장 운영 구간 코드(2자리).
@field data.ask_price_1 (string)
@official 매도호가 1단계(원).
@source https://developers.hanaw.com/apis/domestic-stock/websocket/orderbook/nxt  domestic.stocks.orderbook.nxt  (2026-12-28)
@field data.ask_price_1 (string)
@official 매도호가 1단계(원).
@source https://developers.hanaw.com/apis/websocket-guide    (2026-12-28)
@rule 한 종목의 KRX·NXT 최우선 매도호가를 접수 시각에 맞춰 비교합니다. 장 운영 구간이 같고 시각 차이가 허용 범위 안에 있어야 합니다.
@edge 한쪽 호가가 없을 때, 시각이 거꾸로 갈 때, 허용 시차를 넘을 때를 구분합니다. 가격 차이로 체결 가능 여부나 수익을 판단하지 않습니다.
"""

import json
import time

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


CHANNELS = ("domestic.stocks.orderbook.krx", "domestic.stocks.orderbook.nxt")


def collect(opts, api, now):
    return {
        "frames": capture(api.token, opts["symbol"], CHANNELS, opts["capture_seconds"])
    }


def compare(books, tolerance):
    if 0 not in books:
        return {"status": "missing_krx"}
    if 1 not in books:
        return {"status": "missing_nxt"}
    (kt, kstamp, ks, ka), (nt, nstamp, ns, na) = books[0], books[1]
    skew = abs(kt - nt)
    result = {
        "krx_time": kstamp,
        "nxt_time": nstamp,
        "skew_seconds": skew,
        "krx_ask": ka,
        "nxt_ask": na,
        "krx_session": ks,
        "nxt_session": ns,
    }
    if not ka or not na:
        result["status"] = "no_ask"
    elif not ks or not ns or ks != ns:
        result["status"] = "session_mismatch"
    elif skew > tolerance:
        result["status"] = "stale"
    else:
        result.update(status="comparable", krx_minus_nxt_krw=ka - na)
    return result


def analyze(opts, data):
    check_symbol(opts["symbol"])
    frames = data["frames"]
    if not isinstance(frames, list):
        raise ValueError("invalid_data")
    books = {}
    latest = last = None
    reversals = stale = compared = 0
    for frame in frames:
        if frame.get("type") != "message" or frame.get("channel") not in CHANNELS:
            continue
        if frame.get("symbol") != opts["symbol"]:
            raise ValueError("inconsistent_symbol")
        venue = CHANNELS.index(frame["channel"])
        row = frame["data"]
        sec = seconds(row.get("quote_received_time"))
        # @edge 같은 초의 후속 스냅샷은 유효하다. 이전 초로 돌아갈 때만 제외한다.
        if venue in books and sec < books[venue][0]:
            reversals += 1
            continue
        price = integer(row["ask_price_1"])
        session = row["market_session"]
        if (
            price < 0
            or not isinstance(session, str)
            or (
                session
                and (
                    len(session) != 2 or not session.isascii() or not session.isdigit()
                )
            )
        ):
            raise ValueError("invalid_data")
        books[venue] = (sec, row["quote_received_time"], session, price)
        latest = compare(books, opts["max_skew_seconds"])
        if latest["status"] == "comparable":
            last = latest
            compared += 1
        if latest["status"] == "stale":
            stale += 1
    if latest is None:
        raise ValueError("no_frames")
    return {
        "symbol": opts["symbol"],
        "latest": latest,
        "last_comparable": last,
        "time_reversals": reversals,
        "outside_tolerance": stale,
        "comparable": compared,
    }
