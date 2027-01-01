"""KST session windows from the Hana Securities order policy."""

import json
from datetime import date, timedelta

from order_input import POLICY, ROOT

RULE = json.loads((ROOT / "preflight.json").read_text("utf8"))


def seasonal(d, europe=False):
    def sunday(m, n):
        start = date(d.year, m, n)
        return start + timedelta(days=(6 - start.weekday()) % 7)

    return (
        (sunday(3, 25) <= d < sunday(10, 25))
        if europe
        else (sunday(3, 8) <= d < sunday(11, 1))
    )


def market(asset, route, body, meta, day, time, last=None):
    # @source https://developers.hanaw.com/guides/order-policy
    # @rule 평상시 장 구간은 시작 포함, 종료 제외. 전일에 시작한 장은 전일의 휴장 여부를 적용한다.
    windows = RULE["stock_windows"]
    typ = body.get("order_type")
    venue = body.get("exchange") or body.get("market")
    inst = meta.get("instrument")
    labels, types, tif = [], set(), set()
    intervals = []
    session_code = None
    known = True
    previous = False
    condition = body.get("time_in_force", "" if asset == "KS" else "FAS")
    if asset == "KS":
        for v in ["KRX", "NXT"] if venue == "SOR" else [venue]:
            table = (
                POLICY["credit_nxt_tif"]
                if v == "NXT" and "/credit-orders/" in route
                else POLICY["stock_tif"][v]
            )
            for start, end, label, orders in windows[v]:
                if not start <= time < end:
                    continue
                # @edge KRX 종가매매와 NXT 애프터마켓은 일부 시간이 겹친다.
                if v == "KRX" and start == "160000" and day < date(2026, 9, 14):
                    continue
                available = set(orders).intersection(table)
                if venue == "SOR":
                    available.intersection_update(POLICY["stock_tif"]["SOR"])
                if inst == "ELW":
                    available.intersection_update(["LIMIT"])
                if not available:
                    continue
                labels.append(v + " " + label)
                intervals.append([start, end])
                types.update(available)
                if typ in available:
                    flags = set(table[typ])
                    if venue == "SOR":
                        flags = set(POLICY["stock_tif"]["SOR"][typ])
                    if v == "KRX" and (time < "090000" or "152000" <= time < "153000"):
                        flags -= {"IOC", "FOK"}
                    if not (v == "NXT" and time < "085000"):
                        flags.discard("GTP")
                    tif.update(flags)
    elif asset == "OS":
        group = "US_DST" if venue == "US" and seasonal(day) else venue
        previous = venue == "US" and time < "083000"
        for start, end, label, orders, *codes in windows[group]:
            if start <= time < end if start < end else time >= start or time < end:
                labels.append(label)
                intervals.append([start, end])
                types.update(orders)
                tif.add("FAS")
                session_code = codes[0] if codes else "0"
    elif asset == "KD":
        night = "/night-orders/" in route
        if night:
            previous = time < "060000"
            if time >= "175000" or previous:
                if "175000" <= time < "180000":
                    labels.append("야간 시가 단일가")
                    intervals.append(["175000", "180000"])
                elif "055000" <= time < "060000":
                    labels.append("야간 종가 단일가")
                    intervals.append(["055000", "060000"])
                else:
                    labels.append("야간 접속매매")
                    intervals.append(["180000", "055000"])
        else:
            pork = inst == "PORK_FUTURE"
            start, opening = ("094500", "101500") if pork else ("083000", "084500")
            close = "154500"
            if last == day:
                end = next(
                    (k for k, group in RULE["final_close"].items() if inst in group),
                    None,
                )
                known = end is not None
                close = end or close
            if start <= time < close:
                # @official 주간 종가 단일가는 종목의 주간 거래 종료 전 10분 동안입니다.
                auction = RULE["closing_auction"][close]
                if time < opening:
                    labels.append("주간 시가 단일가")
                    intervals.append([start, opening])
                elif time >= auction:
                    labels.append("주간 종가 단일가")
                    intervals.append([auction, close])
                else:
                    labels.append("주간 접속매매")
                    intervals.append([opening, auction])
        if labels:
            types.add("LIMIT")
            if inst not in POLICY["limit_only"]:
                types.add("MARKET")
            tif.add("FAS")
            if "접속" in labels[0]:
                tif.update(("IOC", "FOK"))
    elif asset == "OD":
        group = meta.get("session_group")
        # @edge 해외파생 표는 서머타임 미적용 기준이다. 미확인 시간을 추산하지 않는다.
        known = bool(group and (group == "HKEX" or not seasonal(day, group == "EUREX")))
        if known:
            for start, end in RULE["foreign_hours"][group]:
                if start <= time < end if start < end else time >= start or time < end:
                    labels.append(group + " 거래")
                    intervals.append([start, end])
                    previous = start > end and time < end
                    types.update(("LIMIT", "MARKET", "STOP"))
                    tif.add("FAS")
                    if typ != "MARKET":
                        tif.add("GTD")
    weekday = (day.weekday() - int(previous)) % 7
    if weekday >= 5 or meta.get("trading_day") is False:
        labels, types, tif, intervals = [], set(), set(), []
        known = True
    issue = None
    if not known:
        issue = "session_review"
    elif not labels:
        issue = "session_closed"
    elif typ not in types:
        issue = "session_type"
    elif condition not in tif:
        issue = "session_condition"
    value = {
        "basis": "normal_schedule",
        "sessions": labels,
        "intervals": intervals,
        "allowed_order_types": sorted(types),
        "allowed_time_in_force": sorted(v or "생략" for v in tif),
    }
    if session_code is not None and labels:
        value["quote_session"] = session_code
    return value, issue
