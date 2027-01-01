from datetime import date, timedelta


def workload(sample):
    rows = [
        dict(
            date=(date(2026, 12, 24) - timedelta(days=i)).strftime("%Y%m%d"),
            high_price=str(2000 + i),
            low_price=str(1500 + i),
            accumulated_volume=str(10000 + i),
        )
        for i in range(250)
    ]
    data = {str(100000 + i): {"daily": rows} for i in range(100)}
    return {"symbols": list(data), "days": 250, "data": data}
