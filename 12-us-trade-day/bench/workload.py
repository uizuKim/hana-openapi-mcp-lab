from datetime import datetime, timedelta


def workload(sample):
    rows = []
    for i in range(100000):
        local = datetime(2026, 1, 1, 9, 30) + timedelta(days=i // 390, minutes=i % 390)
        kst = local + timedelta(hours=14)
        rows.append(
            dict(
                local_trade_date=local.strftime("%Y%m%d"),
                kst_date=kst.strftime("%Y%m%d"),
                kst_time=kst.strftime("%H%M%S"),
                volume=str(i % 100),
            )
        )
    return {"data": {"bars": rows}}
