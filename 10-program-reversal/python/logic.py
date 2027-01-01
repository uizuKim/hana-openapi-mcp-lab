"""프로그램매매 전환

@source https://developers.hanaw.com/apis/domestic-stock/quotes/get-program-trade-intraday  getDomesticStockProgramTradeIntraday  (2026-12-28)
@field program_trades[].time (string)
@official 시각(`HHMMSS`).
@field program_trades[].total_net_buy_amount (string)
@official 순매수 거래대금 합계(원).
@rule 종목별 누적 프로그램 순매수 대금이 양수에서 음수로 바뀐 시점과 전후 금액을 찾습니다.
@edge 0은 건너뛰고 누적 대금을 다시 더하지 않습니다. 같은 초에 여러 건이 있으면 순서를 추정하지 않습니다.
"""

from itertools import groupby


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
        opts["symbol"]: api.rows(
            "program",
            {"symbol": opts["symbol"], "exchange": opts["exchange"]},
            "program_trades",
            opts["row_limit"],
        )
    }


def analyze(opts, data):
    rows = []
    for code, records in sorted(data.items()):
        if not isinstance(records, list):
            raise ValueError("invalid_data")
        events = []
        previous = None
        count = ambiguous = usable = skipped = 0
        ordered = sorted(records, key=lambda row: seconds(row.get("time")))
        for _, group in groupby(ordered, key=lambda row: row["time"]):
            batch = list(group)
            # @edge 같은 초 안에서 순서를 정할 수 없으므로 그 앞뒤를 하나의 전환으로 세지 않는다.
            if len(batch) > 1:
                if opts["same_second"] == "reject":
                    raise ValueError("invalid_time")
                ambiguous += 1
                skipped += len(batch)
                previous = None
                continue
            r = batch[0]
            usable += 1
            value = integer(r.get("total_net_buy_amount"))
            if not value:
                continue
            if previous and previous[1] > 0 and value < 0:
                count += 1
                if len(events) < opts["limit"]:
                    events.append(
                        {
                            "previous_time": previous[0],
                            "before_krw": previous[1],
                            "time": r["time"],
                            "after_krw": value,
                        }
                    )
            previous = r["time"], value
        rows.append(
            {
                "symbol": code,
                "count": count,
                "events": events,
                "usable_seconds": usable,
                "ambiguous_seconds": ambiguous,
                "skipped_rows": skipped,
            }
        )
    return {"rows": rows}
