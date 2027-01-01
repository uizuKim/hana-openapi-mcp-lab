def workload(sample):
    bars = [
        dict(
            date="20261224", time=f"{9 + i // 60:02}{i % 60:02}00", volume=str(100 + i)
        )
        for i in range(390)
    ]
    data = {str(100000 + i): {"bars": bars} for i in range(100)}
    return {"symbols": list(data), "data": data}
