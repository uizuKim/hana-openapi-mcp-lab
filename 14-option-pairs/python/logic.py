"""옵션 콜·풋 비교

@source https://developers.hanaw.com/apis/domestic-derivatives/quotes/get-option-chain  getDomesticDerivativeOptionChain  (2026-12-28)
@field options[].strike_price (string)
@official 행사가(포인트 또는 원).
@field options[].atm_code (string)
@official ATM 구분 코드.
@field options[].implied_volatility (string)
@official 내재변동성.
@rule 같은 상품·월물의 콜과 풋을 행사가로 짝지어 등가격 주변의 내재변동성과 미결제약정을 비교합니다.
@edge 한쪽만 있는 행사가도 남깁니다. 등가격이 불명확하거나 행사가가 중복되면 계산을 중단합니다.
"""


def integer(x):
    if not isinstance(x, str):
        raise ValueError("invalid_number")
    digits = x[1:] if x[:1] in ("+", "-") else x
    if not digits.isascii() or not digits.isdigit() or len(digits) > 15:
        raise ValueError("invalid_number")
    return int(x)


def decimal(x):
    if not isinstance(x, str):
        raise ValueError("invalid_number")
    parts = (x[1:] if x[:1] in ("+", "-") else x).split(".")
    if (
        len(parts) > 2
        or len(x) > 22
        or not all(v.isascii() and v.isdigit() for v in parts)
    ):
        raise ValueError("invalid_number")
    return float(x)


def collect(opts, api, now):
    base = {
        "exchange": opts["exchange"],
        "contract_month_index": str(opts["month"]),
        "sort_by": "STRIKE_PRICE_ASC",
    }
    return {
        side: api.rows("chain", {**base, "option_right": side}, "options")
        for side in ("CALL", "PUT")
    }


def analyze(opts, data):
    strikes = {}
    atm = set()
    for side in ("CALL", "PUT"):
        if not isinstance(data[side], list):
            raise ValueError("invalid_data")
        for r in data[side]:
            if r.get("atm_code") == "FUTURES":
                continue
            if (
                r.get("atm_code") not in ("ATM", "ITM", "OTM")
                or not isinstance(r.get("symbol"), str)
                or not r["symbol"]
            ):
                raise ValueError("invalid_data")
            value = decimal(r.get("strike_price"))
            price = round(value * 100)
            if price <= 0 or abs(value * 100 - price) > 1e-6:
                raise ValueError("invalid_number")
            if r["atm_code"] == "ATM":
                atm.add(price)
            pair = strikes.setdefault(
                price, {"strike": price / 100, "call": None, "put": None}
            )
            if pair[side.lower()] is not None:
                raise ValueError("invalid_data")
            pair[side.lower()] = {
                "symbol": r["symbol"],
                "iv": decimal(r.get("implied_volatility")),
                "oi": integer(r.get("open_interest_quantity")),
            }
    if len(atm) != 1:
        raise ValueError("incomplete_session")
    mid = atm.pop()
    keys = sorted(strikes)
    pivot = keys.index(mid)
    radius = opts["radius"]
    return {
        "exchange": opts["exchange"],
        "month": opts["month"],
        "atm": mid / 100,
        "pairs": [
            strikes[x] for x in keys[max(0, pivot - radius) : pivot + radius + 1]
        ],
    }
