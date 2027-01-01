from datetime import date, timedelta


def workload(sample):
    return {
        "data": {
            "pages": [
                dict(
                    cursor=str(i) if i else "",
                    next_cursor=str(i + 1) if i < 999 else "",
                    candles=[
                        dict(
                            date=(
                                date(2026, 12, 24) - timedelta(days=100 * i + j)
                            ).strftime("%Y%m%d"),
                            close_price="10000",
                        )
                        for j in range(100)
                    ],
                )
                for i in range(1000)
            ]
        }
    }
