def workload(sample):
    def stamp(m):
        return f"{9 + m // 60:02}{m % 60:02}00"

    trades = []
    candles = []
    for m in range(100):
        p = 70000 + m * 100
        times = [stamp(m)[:4] + f"{s:02}" for s in range(60)]
        prices = [str(p + i * 100) for i in range(5)]
        trades.extend(
            {
                "trade_time": times[i * 60 // 10000],
                "current_price": prices[i % 5],
                "volume": "1",
            }
            for i in range(10000)
        )
        candles.append(
            {
                "date": sample["date"],
                "time": stamp(m + 1),
                "open_price": str(p),
                "high_price": str(p + 400),
                "low_price": str(p),
                "close_price": str(p + 400),
                "volume": "10000",
            }
        )
    return {
        "data": {
            **sample,
            "start": stamp(0),
            "end": stamp(100),
            "trades": trades,
            "candles": candles,
        }
    }
