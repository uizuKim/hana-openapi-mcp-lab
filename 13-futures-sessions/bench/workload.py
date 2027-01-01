from datetime import date, timedelta


def workload(sample):
    def bars(h):
        return [
            dict(
                date=(date(2025, 1, 1) + timedelta(days=i // 300)).strftime("%Y%m%d"),
                time=f"{h + i % 300 // 60:02}{i % 60:02}00",
                volume="34",
                open_interest_quantity=str(1000 + i % 90),
            )
            for i in range(50000)
        ]

    return {"data": {"day": bars(9), "night": bars(18)}}
