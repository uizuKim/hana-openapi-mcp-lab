def workload(sample):
    symbols = [f"{10 * (i + 1):06}" for i in range(61)]

    def plan(i):
        n = [29, 30, 31, 59, 60, 61][i % 6]
        return {
            "symbols": symbols[:n] + symbols[: i % 3],
            "channels": ["domestic.stocks.trades.krx"] * (1 + i % 2),
        }

    return {"data": {"plans": [plan(i) for i in range(1000)]}}
