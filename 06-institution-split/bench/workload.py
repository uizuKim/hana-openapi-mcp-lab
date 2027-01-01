from datetime import date, timedelta


def workload(sample):
    rows = [
        dict(
            sample["005930"]["flows"][i % 5],
            date=(date(2026, 12, 24) - timedelta(days=i)).strftime("%Y%m%d"),
        )
        for i in range(60)
    ]
    data = {str(100000 + i): {"flows": rows} for i in range(100)}
    return {"symbols": list(data), "days": 60, "data": data}
