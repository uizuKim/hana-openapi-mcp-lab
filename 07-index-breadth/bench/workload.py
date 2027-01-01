def workload(sample):
    seed = next(iter(sample.values()))
    rows = [
        dict(seed[i % len(seed)], time=f"{9 + i // 60:02}{i % 60:02}00")
        for i in range(390)
    ]
    return {"data": {str(100000 + i): rows for i in range(30)}}
