def workload(sample):
    return {
        "symbols": [str(i + 100000) for i in range(100)],
        "data": {str(i + 100000): sample["005930"] for i in range(100)},
    }
