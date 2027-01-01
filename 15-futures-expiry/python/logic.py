"""해외선물 만기 조회

@source https://developers.hanaw.com/apis/overseas-derivatives/products/get-symbol-by-exchange  getOverseasDerivativeSymbolByExchange  (2026-12-28)
@field symbols[].standard_symbol (string)
@official 표준종목코드(시세용 코드, 만기 연도 한 자리).
@source https://developers.hanaw.com/apis/overseas-derivatives/products/get-contract  getOverseasDerivativeContract  (2026-12-28)
@field contract.last_trading_date (string)
@official 최종거래일(`YYYYMMDD`).
@field contract.tick_value (string)
@official 틱 가치(`currency` 기준).
@field contract.start_time_2 (string)
@official 거래 시작 시각(`HHMMSS`, KST).
@rule CME 선물 목록의 시세용 표준종목코드로 거래조건을 찾아 최종거래일과 한국 거래시간, 틱 가치를 표시합니다.
@edge 주문용 코드에서 시세용 코드를 추정하지 않습니다. 목록 앞에서부터 정해진 수만큼 뽑은 후보만 만기순으로 정렬합니다.
"""

from datetime import date


def date_key(value):
    if (
        not isinstance(value, str)
        or len(value) != 8
        or not value.isascii()
        or not value.isdigit()
    ):
        raise ValueError("invalid_date")
    try:
        date.fromisoformat(value[:4] + "-" + value[4:6] + "-" + value[6:])
    except ValueError:
        raise ValueError("invalid_date") from None
    return value


def seconds(s):
    if not isinstance(s, str) or not s.isascii() or len(s) != 6 or not s.isdigit():
        raise ValueError("invalid_time")
    h, m, z = int(s[:2]), int(s[2:4]), int(s[4:])
    if h > 23 or m > 59 or z > 59:
        raise ValueError("invalid_time")
    return h * 3600 + m * 60 + z


def integer(x):
    if not isinstance(x, str):
        raise ValueError("invalid_number")
    digits = x[1:] if x[:1] in ("+", "-") else x
    if not digits.isascii() or not digits.isdigit() or len(digits) > 15:
        raise ValueError("invalid_number")
    return int(x)


def candidates(opts, rows):
    if not isinstance(rows, list):
        raise ValueError("invalid_data")
    prefix = opts["prefix"].upper()
    return list(
        dict.fromkeys(
            r["standard_symbol"]
            for r in rows
            if r.get("standard_symbol")
            and (prefix == "*" or r["standard_symbol"].startswith(prefix))
        )
    )


def collect(opts, api, now):
    symbols = api.rows(
        "symbols", {"exchange": "FUTURES", "product_group": "CME"}, "symbols"
    )
    contracts = {}
    for code in candidates(opts, symbols)[: opts["limit"]]:
        try:
            contracts[code] = api.post(
                "contract", {"exchange": "FUTURES", "symbol": code}
            )["contract"]
        except (KeyError, ValueError):
            continue
    return {"symbols": symbols, "contracts": contracts}


def analyze(opts, data):
    if not isinstance(data["contracts"], dict):
        raise ValueError("invalid_data")
    names = candidates(opts, data["symbols"])
    records = []
    missing = []
    for code in names[: opts["limit"]]:
        c = data["contracts"].get(code)
        if not isinstance(c, dict) or not c:
            missing.append(code)
            continue
        if any(
            not isinstance(c.get(f), str) or not c[f]
            for f in ("currency", "tick_value")
        ):
            raise ValueError("invalid_data")
        start, end = c.get("start_time_2"), c.get("end_time_2")
        records.append(
            {
                "standard_symbol": code,
                "last_trading_date": date_key(c.get("last_trading_date")),
                "start_kst": start,
                "end_kst": end,
                "overnight": seconds(end) < seconds(start),
                "tick_value": c["tick_value"],
                "currency": c["currency"],
                "days_left": integer(c.get("remaining_days")),
            }
        )
    records.sort(key=lambda c: (c["last_trading_date"], c["standard_symbol"]))
    return {
        "contracts": records,
        "missing": missing,
        "omitted": max(0, len(names) - opts["limit"]),
    }
