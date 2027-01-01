"""구독 한도 계산

@source https://developers.hanaw.com/apis/rate-limit    (2026-12-28)
@source https://developers.hanaw.com/apis/websocket-guide    (2026-12-28)
@source https://developers.hanaw.com/apis/domestic-stock/websocket/trades/krx  domestic.stocks.trades.krx  (2026-12-28)
@field body.subscribe.symbols (array[string])
@official 종목코드 목록(단축코드, 6자리).
@source https://developers.hanaw.com/apis/domestic-stock/websocket/orderbook/krx  domestic.stocks.orderbook.krx  (2026-12-28)
@field body.subscribe.channel (string)
@official 채널 식별자(고정값).
@source https://developers.hanaw.com/apis/domestic-stock/websocket/orderbook/nxt  domestic.stocks.orderbook.nxt  (2026-12-28)
@rule 종목과 채널의 중복을 제거한 뒤 연결당 30건씩 배치합니다. 같은 연결에서는 구독 요청 사이에 550ms를 두도록 제안합니다.
@edge 이미 쓰는 연결 수를 반영하고 남은 용량을 넘는 조합은 미배정으로 집계합니다. 네트워크 연결은 열지 않습니다.
"""

CHANNELS = [
    "domestic.stocks.trades.krx",
    "domestic.stocks.orderbook.krx",
    "domestic.stocks.orderbook.nxt",
]
CAPACITY = 30
INTERVAL_MS = 550


def plan(request, available):
    symbols = request["symbols"]
    channels = request["channels"]
    if (
        not isinstance(symbols, list)
        or not isinstance(channels, list)
        or not 1 <= len(symbols) <= 120
        or not 1 <= len(channels) <= 12
    ):
        raise ValueError("invalid_data")
    if any(
        not isinstance(s, str) or not s.isascii() or not s.isdigit() or len(s) != 6
        for s in symbols
    ):
        raise ValueError("invalid_symbol")
    if any(c not in CHANNELS for c in channels):
        raise ValueError("invalid_argument")
    raw = len(symbols) * len(channels)
    symbols = list(dict.fromkeys(symbols))
    channels = list(dict.fromkeys(channels))
    count = len(symbols) * len(channels)
    slots = available * CAPACITY
    assigned = 0
    connections = []
    # @rule 한 연결에서 같은 채널을 구독하는 종목은 메시지 하나로 묶는다.
    for channel in channels:
        at = 0
        while at < len(symbols) and assigned < slots:
            if assigned % CAPACITY == 0:
                connections.append(
                    {"connection": len(connections) + 1, "used": 0, "messages": []}
                )
            current = connections[-1]
            take = min(CAPACITY - current["used"], len(symbols) - at)
            current["messages"].append(
                {
                    "send_after_ms": INTERVAL_MS * len(current["messages"]),
                    "channel": channel,
                    "symbols": symbols[at : at + take],
                }
            )
            current["used"] += take
            at += take
            assigned += take
    return {
        "subscriptions": count,
        "deduplicated": raw - count,
        "required_connections": (count + CAPACITY - 1) // CAPACITY,
        "fits": assigned == count,
        "unassigned": count - assigned,
        "connections": connections,
    }


def analyze(opts, data):
    requests = data.get("plans", [opts])
    if not isinstance(requests, list) or not 1 <= len(requests) <= 10000:
        raise ValueError("invalid_data")
    overflow = 0
    plans = []
    for item in requests:
        result = plan(item, opts["available_connections"])
        overflow += int(not result["fits"])
        if len(plans) < opts["show"]:
            plans.append(result)
    return {"checked": len(requests), "overflow": overflow, "plans": plans}
