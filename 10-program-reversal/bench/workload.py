def workload(sample):
    rows = [
        {
            "time": f"{9 + i // 3600:02}{i // 60 % 60:02}{i % 60:02}",
            "total_net_buy_amount": str((1 if i % 100 < 50 else -1) * i),
        }
        for i in range(1000)
    ]
    return {"data": {str(100000 + i): rows for i in range(100)}}
