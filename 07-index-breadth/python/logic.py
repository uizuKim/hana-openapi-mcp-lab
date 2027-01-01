"""지수와 종목 흐름 비교

@source https://developers.hanaw.com/apis/domestic-market/indices/get-index-advance-decline  getDomesticIndexAdvanceDecline  (2026-12-28)
@field advance_declines[].time (string)
@official 시각(`HHMMSS`).
@field advance_declines[].advancing_count (string)
@official 상승 종목 수(정수).
@field advance_declines[].declining_count (string)
@official 하락 종목 수(정수).
@field advance_declines[].upper_limit_count (string)
@official 상한 종목 수(정수).
@field advance_declines[].lower_limit_count (string)
@official 하한 종목 수(정수).
@rule 지수는 올랐지만 하락 종목 수가 상승 종목 수보다 많았던 시간대를 묶고, 두 종목 수의 차이가 가장 컸던 시점을 찾습니다.
@edge 상·하한가 종목 수를 중복 합산하지 않습니다. 관측 간격이 허용값을 넘으면 구간을 나눕니다.
"""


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
    return {
        opts["industry_code"]: api.rows(
            "breadth",
            {"time_type": "REGULAR", "industry_code": opts["industry_code"]},
            "advance_declines",
            opts["row_limit"],
        )
    }


def qualify(row, opts):
    if row.get("change_direction") not in (
        "RISE",
        "FALL",
        "UPPER_LIMIT",
        "LOWER_LIMIT",
        "UNCHANGED",
    ):
        raise ValueError("invalid_data")
    up = integer(row.get("advancing_count"))
    down = integer(row.get("declining_count"))
    if min(up, down) < 0:
        raise ValueError("invalid_number")
    if row["change_direction"] in ("RISE", "UPPER_LIMIT") and down > up:
        return down - up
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
            if segment["observations"] == 1 or evidence > segment["peak"]:
                segment.update(peak=evidence, peak_time=row["time"])
                for key in (
                    "advancing_count",
                    "declining_count",
                    "upper_limit_count",
                    "lower_limit_count",
                ):
                    count = integer(row.get(key)) if key in row else None
                    if count is not None and count < 0:
                        raise ValueError("invalid_number")
                    segment[key] = count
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
