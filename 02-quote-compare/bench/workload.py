def workload(sample):
    symbols = [str(100000 + i) for i in range(100)]
    return {
        "symbols": symbols,
        "data": {
            s: (
                {"error": "unavailable"}
                if i >= 95
                else {
                    "quote": {
                        **sample["005930"]["quote"],
                        "symbol": s,
                        "time": f"14{i % 60:02}00",
                    }
                }
            )
            for i, s in enumerate(symbols)
        },
    }
