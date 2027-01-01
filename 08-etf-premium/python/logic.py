"""ETF 괴리 구간

@source https://developers.hanaw.com/apis/domestic-stock/etf-etn-elw/get-etf-nav-intraday  getDomesticStockEtfNavIntraday  (2026-12-28)
@field nav_intraday[].time (string)
@official 시각(`HHMMSS`).
@field nav_intraday[].premium_discount_rate (string)
@official 괴리율(%).
@field nav_intraday[].nav (string)
@official NAV(원).
@rule ETF의 NAV 대비 할증률이 기준 이상인 구간을 찾고 구간별 최대 할증률을 표시합니다.
@edge 음수인 할인율은 할증으로 세지 않습니다. 관측 간격이 허용값을 넘으면 구간을 나눕니다.
"""


def seconds(s):
    if not isinstance(s, str) or not s.isascii() or len(s) != 6 or not s.isdigit():
        raise ValueError("invalid_time")
    h, m, z = int(s[:2]), int(s[2:4]), int(s[4:])
    if h > 23 or m > 59 or z > 59:
        raise ValueError("invalid_time")
    return h * 3600 + m * 60 + z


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
    return {
        opts["symbol"]: api.rows(
            "nav", {"symbol": opts["symbol"]}, "nav_intraday", opts["row_limit"]
        )
    }


def qualify(row, opts):
    value = decimal(row.get("premium_discount_rate"))
    if value >= opts["threshold"]:
        return value
    return None


def intervals(records, opts):
    result = []
    last = None
    segment = None
    for row in sorted(records, key=lambda x: x.get("time") or ""):
        clock = seconds(row.get("time"))
        if clock == last:
            raise ValueError("invalid_time")
        evidence = qualify(row, opts)
        if evidence is None:
            segment = None
        else:
            if segment is None or clock - last > opts["max_gap"]:
                segment = {
                    "start": row["time"],
                    "observations": 0,
                    "peak": evidence,
                    "peak_time": row["time"],
                }
                result.append(segment)
            segment["end"] = row["time"]
            segment["observations"] += 1
            if evidence > segment["peak"]:
                segment.update(peak=evidence, peak_time=row["time"])
        last = clock
    return result


def analyze(opts, data):
    rows = []
    for key, records in sorted(data.items()):
        if not isinstance(records, list):
            raise ValueError("invalid_data")
        # @edge 888888과 999999는 시각 집계에서 제외한다. 그 밖의 잘못된 시각은 오류로 처리한다.
        timed = [row for row in records if row.get("time") not in ("888888", "999999")]
        rows.append(
            {
                "code": key,
                "count": len(timed),
                "ignored_times": len(records) - len(timed),
                "intervals": intervals(timed, opts),
            }
        )
    return {"rows": rows}
