"""선물 주야간 비교

@source https://developers.hanaw.com/apis/domestic-derivatives/quotes/get-candle-minute  getDomesticDerivativeCandleMinute  (2026-12-28)
@field candles[].volume (string)
@official 거래량(계약).
@field candles[].open_interest_quantity (string)
@official 미결제약정 수량(계약).
@source https://developers.hanaw.com/guides/order-policy    (2026-12-28)
@rule 코스피200 선물의 주간과 야간 분봉을 나눠 거래량을 합산하고, 마지막 미결제약정에서 첫 미결제약정을 뺍니다.
@edge 기본 설정에서는 API 날짜별로 자정 전후를 나눕니다. 관측값이 하나뿐이면 미결제약정 변화량을 구하지 않습니다.
"""

from datetime import date, timedelta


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
    out = {}
    for k, ex in (("day", "KOSPI200_FUTURES"), ("night", "NIGHT_KOSPI200_FUTURES")):
        out[k] = api.rows(
            "minutes",
            {
                "symbol": opts["symbol"],
                "exchange": ex,
                "base_date": day,
                "interval": "MINUTE_1",
            },
            "candles",
            opts["bars"],
        )
    return out


def summarize(rows, night, mode):
    groups = {}
    seen = set()
    if not isinstance(rows, list):
        raise ValueError("invalid_data")
    for r in sorted(rows, key=lambda x: (x.get("date") or "", x.get("time") or "")):
        day = date_key(r.get("date"))
        sec = seconds(r.get("time"))
        early = night and sec <= 21600
        stamp = day + r["time"]
        if stamp in seen:
            raise ValueError("invalid_time")
        seen.add(stamp)
        key = day
        if night and mode == "separate":
            key += "-am" if early else "-pm"
        elif early:
            key = (
                date(int(day[:4]), int(day[4:6]), int(day[6:])) - timedelta(days=1)
            ).strftime("%Y%m%d")
        volume = integer(r.get("volume"))
        oi = integer(r.get("open_interest_quantity"))
        if min(volume, oi) < 0:
            raise ValueError("invalid_number")
        s = groups.setdefault(
            key, {"session_key": key, "first": stamp, "volume": 0, "opening_oi": oi}
        )
        s["volume"] += volume
        if s["volume"] > 9223372036854775807:
            raise ValueError("invalid_number")
        s["last"] = stamp
        s["oi_delta"] = oi - s["opening_oi"] if s["first"] != stamp else None
    return [groups[key] for key in sorted(groups)]


def analyze(opts, data):
    return {
        "symbol": opts["symbol"],
        "date_mode": opts["date_mode"],
        **{
            k: summarize(data[k], k == "night", opts["date_mode"])
            for k in ("day", "night")
        },
    }
