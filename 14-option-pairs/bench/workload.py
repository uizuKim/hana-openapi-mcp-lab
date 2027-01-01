def workload(sample):
    return {
        "data": {
            side: [
                dict(
                    symbol=f"{side}{i}",
                    strike_price=f"{i + 1}.00",
                    atm_code="ATM" if i == 2400 else "OTM",
                    implied_volatility="10.2",
                    open_interest_quantity="35",
                )
                for i in range(5000)
            ]
            for side in ("CALL", "PUT")
        }
    }
