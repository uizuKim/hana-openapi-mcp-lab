def workload(sample):
    def stamp(i):
        h, tail = divmod(i // 5, 3600)
        minute, sec = divmod(tail, 60)
        return f"{h + 9:02}{minute:02}{sec:02}"

    rows = [
        {
            "time": stamp(i),
            "trade_exchange": "KRX",
            "volume": "2",
            "accumulated_volume": str(2 * (i + 1)),
        }
        for i in range(100000)
    ]

    def event(i):
        return {
            "trade_date": sample["date"],
            "trade_time": stamp(i),
            "volume": "2",
            "accumulated_volume": rows[i]["accumulated_volume"],
        }

    gaps = [
        {
            "before": event(i),
            "after": event(i + 21),
            "disconnected_at": stamp(i + 1),
            "resubscribed_at": stamp(i + 15),
            "received_at": stamp(i + 22),
        }
        for i in range(0, 100000, 1000)
    ]
    return {"data": {**sample, "trades": rows[::-1], "gaps": gaps}}
