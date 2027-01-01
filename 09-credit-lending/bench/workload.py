from datetime import date, timedelta


def workload(sample):
    dates = [
        (date(2026, 12, 24) - timedelta(days=i)).strftime("%Y%m%d") for i in range(60)
    ]
    credit = [
        dict(settlement_date=d, margin_loan_balance_quantity=str(3000 - i))
        for i, d in enumerate(dates)
    ]
    lending = [dict(date=d, balance_quantity=str(500 + i)) for i, d in enumerate(dates)]
    data = {str(100000 + i): dict(credit=credit, lending=lending) for i in range(100)}
    return {"symbols": list(data), "observations": 60, "data": data}
