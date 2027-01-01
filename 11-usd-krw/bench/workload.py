def workload(sample):
    data = {f"SYM{i}": sample["AAPL"] for i in range(100)}
    return {"symbols": list(data), "data": data}
