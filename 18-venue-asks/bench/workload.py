def workload(sample):
    frames = []
    for i in range(100000):
        hour, part = divmod(i // 10, 3600)
        mm, ss = divmod(part, 60)
        frames.append(
            {
                "type": "message",
                "symbol": "005930",
                "channel": "domestic.stocks.orderbook."
                + ("krx" if i % 2 == 0 else "nxt"),
                "data": {
                    "quote_received_time": f"{9 + hour:02}{mm:02}{ss:02}",
                    "market_session": "20",
                    "ask_price_1": str(70500 + (i % 7) * 100),
                },
            }
        )
    return {"data": {"frames": frames}}
