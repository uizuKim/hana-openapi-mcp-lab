"""미국 주식 거래일별 집계

@source https://developers.hanaw.com/apis/overseas-stock/quotes/get-candle-minute  getOverseasStockCandleMinute  (2026-12-28)
@field candles[].local_trade_date (string)
@official 현지 영업일(`YYYYMMDD`, 현지 시각).
@field candles[].kst_time (string)
@official 시각(`HHMMSS`, KST).
@field candles[].volume (string)
@official 거래량(주).
@rule 미국 주식 분봉의 거래량을 현지 영업일별로 합산하고 첫 봉과 마지막 봉의 한국 시각을 표시합니다.
@edge 한국에서 자정이 지나도 현지 영업일이 같으면 함께 묶습니다. 받은 봉만 집계하며 같은 한국 시각을 중복 합산하지 않습니다.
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


def collect(opts, api, now):
    day = (
        now.strftime("%Y%m%d")
        if opts["base_date"] == "AUTO"
        else date_key(opts.get("base_date"))
    )
    return {
        "bars": api.rows(
            "bars",
            {
                "market_code": opts["market_code"],
                "symbol": opts["symbol"],
                "base_date": day,
                "interval": "MINUTE_1",
            },
            "candles",
            opts["bars"],
        )
    }


def analyze(opts, data):
    seen = set()
    groups = {}
    if not isinstance(data["bars"], list):
        raise ValueError("invalid_data")
    for row in data["bars"]:
        local = date_key(row.get("local_trade_date"))
        seconds(row.get("kst_time"))
        stamp = date_key(row.get("kst_date")) + row["kst_time"]
        if stamp in seen:
            raise ValueError("invalid_time")
        seen.add(stamp)
        vol = integer(row.get("volume"))
        if vol < 0:
            raise ValueError("invalid_number")
        entry = groups.setdefault(
            local,
            {
                "local_trade_date": local,
                "bars": 0,
                "volume": 0,
                "kst_first": stamp,
                "kst_last": stamp,
            },
        )
        entry["bars"] += 1
        entry["volume"] += vol
        if entry["volume"] > 9223372036854775807:
            raise ValueError("invalid_number")
        entry["kst_first"] = min(stamp, entry["kst_first"])
        entry["kst_last"] = max(stamp, entry["kst_last"])
    return {
        "symbol": opts["symbol"],
        "market_code": opts["market_code"],
        "days": [groups[k] for k in sorted(groups)],
    }
