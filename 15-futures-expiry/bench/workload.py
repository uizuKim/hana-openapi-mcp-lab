def workload(sample):
    names = [f"ES{i:04}" for i in range(1000)]
    return {
        "limit": 20,
        "data": {
            "symbols": [{"standard_symbol": s} for s in names],
            "contracts": {s: sample["contracts"]["ESH7"] for s in names},
        },
    }
