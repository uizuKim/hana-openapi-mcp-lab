"""Validate a new order against independent reads. Never place or modify orders."""

import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from time import monotonic

from market_session import RULE, market
from order_input import MESSAGES, POLICY, day
from order_rules import validate
from read_only import (
    Reader,
    decimal_text,
    local_symbols,
    numeric,
    snapshot,
    stock_master,
    stock_type,
)

EXTRA = {
    "trading_day",
    "market_code",
    "quote_exchange",
    "quote_symbol",
    "position_effect",
    "session_group",
}
KST = timezone(timedelta(hours=9))


def now():
    clock = datetime.now(KST)
    return clock.date(), clock.strftime("%H%M%S")


def valid_meta(a, route, b, meta):
    allowed = {"trading_day"}
    if "trading_day" in meta and not isinstance(meta["trading_day"], bool):
        return False
    if a == "OS":
        if not re.fullmatch("[A-Za-z0-9][A-Za-z0-9./_-]{0,11}", b["symbol"]):
            return False
        allowed.add("market_code")
        if (
            "market_code" in meta
            and meta["market_code"] not in RULE["quotes"][b["market"]]
        ):
            return False
    if a == "KD":
        allowed.update(("position_effect", "quote_exchange"))
        if meta.get("position_effect", "OPEN") not in ("OPEN", "CLOSE"):
            return False
        if "quote_exchange" in meta:
            ex = meta["quote_exchange"]
            if (
                not isinstance(ex, str)
                or ex not in RULE["derivative_exchanges"]
                or ex.startswith("NIGHT_") != ("/night-orders/" in route)
            ):
                return False
            mapped = RULE[
                "night_quote" if "/night-orders/" in route else "derivative_quote"
            ].get(meta.get("instrument"))
            if mapped and mapped != ex:
                return False
    if a == "OD":
        allowed.update(("quote_symbol", "session_group"))
        if "quote_symbol" in meta:
            q = meta["quote_symbol"]
            if not isinstance(q, str) or not re.fullmatch("[A-Za-z0-9]{1,20}", q):
                return False
        if "session_group" in meta and (
            not isinstance(meta["session_group"], str)
            or meta["session_group"] not in RULE["foreign_hours"]
        ):
            return False
    return not (EXTRA.intersection(meta) - allowed)


def plans(a, route, b, c, short, alerts):
    # @rule 원주문은 전송하지 않는다. 잔고 조회에는 상품별 최소 입력만 사용한다.
    prefix = "/".join(route.split("/")[:4]) + "/"
    sym = b["symbol"]
    typ = b["order_type"]
    buy = b["side"] == "BUY"
    signed = "buyable" if buy else "sellable"
    reads = {}

    def add(kind, name, **body):
        reads[kind] = (prefix + name, body)

    amount = {"price": b["price"]} if typ == "LIMIT" else {}
    if a == "KS":
        venue = b["exchange"]
        if short:
            # @source https://developers.hanaw.com/apis/domestic-stock/quotes/get-quote-full
            # @rule ETF의 상세 시세만 KRX로 조회하고 주문과 나머지 조회의 거래소는 유지한다.
            quote_venue = "KRX" if c.get("instrument") == "ETF" else venue
            add("quote", "quotes/full", exchange=quote_venue, symbol=short)
            add(
                "halts",
                "symbols/market-designations",
                reason="28",
                exchange=venue,
                market="ALL",
                industry_code="999",
            )
        if "/credit-orders/" in route:
            if b["credit_type"] in ("01", "03") and buy and typ in ("LIMIT", "MARKET"):
                add("capacity", "credit-buyable", symbol=sym, order_type=typ, **amount)
        elif not (typ == "AFTER_HOURS_CLOSE" and venue == "NXT"):
            add("capacity", signed, symbol=sym, order_type=typ, **amount)
            if buy:
                add("cash", "balance", exchange=venue)
        if short and alerts:
            for kind, reason, _ in RULE["designations"]:
                add(
                    kind,
                    "symbols/market-designations",
                    reason=reason,
                    exchange=venue,
                    market="ALL",
                    industry_code="999",
                )
    elif a == "OS":
        venue = b["market"]
        add(
            "quote",
            "quotes",
            symbol=sym,
            market_code=c.get("market_code", RULE["quotes"][venue][0]),
        )
        add("capacity", signed, symbol=sym, market=venue, **(amount if buy else {}))
    elif a == "KD":
        night = "/night-orders/" in route
        ex = c.get("quote_exchange") or RULE[
            "night_quote" if night else "derivative_quote"
        ].get(c.get("instrument"))
        if ex and short:
            add("quote", "quotes/full", exchange=ex, symbol=short)
        # @source https://developers.hanaw.com/apis/domestic-derivatives/accounts/get-buyable-with-fee
        # @edge 수수료포함 API는 LIMIT만 수량을 계산한다. 주간 한도를 야간에 적용하지 않는다.
        if not night:
            add(
                "capacity",
                signed + ("-with-fee" if typ == "LIMIT" else ""),
                symbol=sym,
                order_type=typ,
                **amount,
            )
            add("cash", "balance")
    else:
        if short:
            add("quote", "quotes", symbol=short, exchange="FUTURES")
        if (
            typ == "LIMIT"
            and b.get("close_method") != "DESIGNATED"
            and re.fullmatch("[A-Za-z0-9]+[FGHJKMNQUVXZ][0-9]{2}", sym)
        ):
            add("capacity", signed, symbol=sym, **amount)
    return reads


def add(row, field, code, url=None, hard=False):
    src = RULE["reads"][url]["source"] if url else POLICY["policy"]
    if code in ("symbol_mapping", "venue_mismatch"):
        src = RULE["sources"]["master"]
    if code in ("XB2167", "XB2162", "TS0520", "TS1023"):
        src = "https://developers.hanaw.com/apis/error-handling"
        hard = True
    target = row["errors" if hard else "warnings"]
    item = {"field": field, "code": code, "message": MESSAGES[code], "source": src}
    if item not in target:
        target.append(item)


def session(row, a, b, c, d, t, last=None):
    info, issue = market(a, row["url"], b, c, d, t, last)
    row["preflight"]["market"] = info
    if issue and not any(
        x["code"].startswith("TS") or x["code"] in ("clock", "night_hours")
        for x in row["errors"]
    ):
        field = {
            "session_condition": "body.time_in_force",
            "session_type": "body.order_type",
        }.get(issue, "market.session")
        add(row, field, issue, hard=issue != "session_review")
    if a == "KD" and b["order_type"] == "MARKET":
        add(row, "body.order_type", "unsupported_tick")


def limits(row, b, q, url, dynamic=False):
    prefix = "dynamic_" if dynamic else ""
    lo = numeric(q.get(prefix + "lower_limit_price"))
    hi = numeric(q.get(prefix + "upper_limit_price"))
    if lo is None or hi is None or hi <= lo or lo <= 0:
        add(row, "quote." + prefix + "limits", "limit_unavailable", url)
        return
    row["preflight"]["instrument"][prefix + "limits"] = [
        decimal_text(lo),
        decimal_text(hi),
    ]
    if "price" in b and not lo <= b["price"] <= hi:
        add(
            row,
            "body.price",
            "outside_dynamic_limits" if dynamic else "outside_limits",
            url,
            True,
        )


def check_quote(row, a, b, c, d, t, req, data):
    url, body = req
    q = data.get("quote")
    info = row["preflight"]["instrument"]
    if not isinstance(q, dict) or not q:
        add(row, "quote", "api_rejected", url)
        return
    if a == "KS":
        # @source https://developers.hanaw.com/apis/domestic-stock/quotes/get-quote-full
        # @field quote.listing_status_name (string)
        # @official 종목 상태명. 이 종목의 상장 상태를 나타내는 이름입니다.
        if q.get("symbol") != body["symbol"]:
            add(row, "quote.symbol", "quote_mismatch", url)
            return
        stamp = q.get("time")
        if (
            day(q.get("date")) != d
            or not isinstance(stamp, str)
            or not re.fullmatch(r"(?:[01][0-9]|2[0-3])[0-5][0-9][0-5][0-9]", stamp)
            or stamp > t
        ):
            add(row, "quote.date", "quote_day", url)
            return
        status = q.get("listing_status_name")
        status = status.replace(" ", "") if isinstance(status, str) else ""
        if any(
            status in RULE[k]
            for k in (
                "halt_status",
                "normal_status",
                "corporate_actions",
                "watch_status",
            )
        ):
            info["listing_status_name"] = status
        if status in RULE["halt_status"]:
            info["listing"] = "halted"
            add(row, "quote.listing_status_name", "halted", url, True)
        elif status in RULE["corporate_actions"]:
            info["listing"] = "corporate_action"
        elif status in RULE["normal_status"]:
            info["listing"] = "normal"
        else:
            info["listing"] = "review"
            add(row, "quote.listing_status_name", "status_review", url)
        limits(row, b, q, url)
    elif a == "KD":
        last = day(q.get("last_trading_date"))
        if not last:
            add(row, "quote.last_trading_date", "status_review", url)
        # @rule 최종거래일 저녁에 접수하는 야간 주문은 다음 거래일에 속한다.
        elif d > last or (
            d == last and "/night-orders/" in row["url"] and t >= "175000"
        ):
            add(row, "quote.last_trading_date", "last_trade", url, True)
        else:
            info["last_trading_date"] = q["last_trading_date"]
            session(row, a, b, c, d, t, last)
        limits(row, b, q, url)
        limits(row, b, q, url, True)
    else:
        add(row, "quote", "quote_scope", url)
        if a == "OS":
            if q.get("currency") != RULE["currencies"][b["market"]]:
                add(row, "quote.currency", "quote_mismatch", url)
                return
            code = q.get("session")
            if code == "4":
                add(row, "quote.session", "session_closed", url, True)
            elif code not in ("0", "1", "2", "3") or code != row["preflight"][
                "market"
            ].get("quote_session"):
                add(row, "quote.session", "session_conflict", url)
            step = numeric(q.get("trading_unit"))
            if step is None or step <= 0:
                add(row, "quote.trading_unit", "status_review", url)
            elif b["quantity"] % step:
                add(row, "body.quantity", "lot_size", url, True)
            else:
                info["trading_unit"] = decimal_text(step)


def check_designations(row, kind, req, short, d, reader):
    # @source https://developers.hanaw.com/apis/domestic-stock/screening/get-symbol-market-designations
    # @field reason (string)
    # @official 28: 거래정지, 29: 정리매매
    url, body = req
    halt = kind == "halts"
    info = row["preflight"]["instrument"]
    visited = set()
    for _ in range(RULE["max_pages"]):
        reader.fetch([(url, body)])
        data, problem = reader.get(url, body)
        if problem:
            add(row, kind, problem, url)
            return
        items = data.get("symbols")
        if not isinstance(items, list) or any(
            not isinstance(x, dict)
            or not isinstance(x.get("symbol"), str)
            or not re.fullmatch("[0-9A-Z]{6}", x["symbol"])
            for x in items
        ):
            break
        for x in items:
            if x["symbol"] != short:
                continue
            start = day(x.get("designation_date"))
            end = day(x.get("designation_release_date"))
            if (start and start > d) or (end and end < d):
                continue
            if (
                end == d
                or (
                    x.get("designation_release_date") not in (None, "", "00000000")
                    and not end
                )
                or (
                    x.get("designation_date") not in (None, "", "00000000")
                    and not start
                )
            ):
                if halt:
                    info["trading_halt"] = "review"
                add(row, kind, "status_review", url)
                return
            if not halt:
                label = next(label for k, _, label in RULE["designations"] if k == kind)
                info.setdefault("designations", []).append(label)
                add(row, kind, "market_designation", url)
                return
            info["trading_halt"] = "halted"
            add(row, "halts", "halted", url, True)
            return
        cursor = data.get("next_cursor")
        if cursor in (None, ""):
            if halt:
                info["trading_halt"] = "not_listed"
            return
        if (
            not isinstance(cursor, str)
            or len(cursor) > 512
            or cursor in visited
            or not cursor.isascii()
            or not cursor.isprintable()
        ):
            break
        visited.add(cursor)
        body = {**body, "cursor": cursor}
    add(row, kind, "halt_incomplete", url)


def check_funds(row, a, b, c, kind, url, data, show):
    info = row["preflight"]["capacity"]
    buy = b["side"] == "BUY"
    qty = b["quantity"]
    # @rule 주식만 금액을 계산한다. 시장가를 현재가로 가정하거나 파생상품 승수를 추정하지 않는다.
    cost = qty * b["price"] if buy and a in ("KS", "OS") and "price" in b else None
    key = (
        "balance"
        if kind == "cash"
        else "credit_buyable"
        if url.endswith("credit-buyable")
        else "buyable"
        if buy
        else "sellable"
    )
    response = data.get(key)
    if not isinstance(response, dict):
        add(row, kind, "capacity_unavailable", url)
        return

    def read(field):
        n = numeric(response.get(field))
        if n is None or n < 0 or ("quantity" in field and a != "OS" and n != int(n)):
            add(row, key + "." + field, "capacity_unavailable", url)
            return None
        if show:
            info[field] = decimal_text(n)
        return n

    if kind == "cash":
        n = read("orderable_amount" if a == "KS" else "orderable_total_amount")
        if cost is not None and n is not None and cost > n:
            add(row, "balance.orderable_amount", "account_cash", url)
        return
    info["basis"] = key
    if a == "KD":
        opened = read("open_quantity")
        closed = read("close_quantity")
        effect = c.get("position_effect")
        if not effect:
            add(row, "context.position_effect", "position_effect", url)
            return
        info["basis"] = effect
        maximum = opened if effect == "OPEN" else closed
    else:
        maximum = read("quantity")
    if maximum is not None and qty > maximum:
        add(row, "body.quantity", "quantity_exceeded", url, True)
    if not buy or a not in ("KS", "OS"):
        return
    info["currency"] = "KRW" if a == "KS" else RULE["currencies"][b["market"]]
    if show and cost is not None:
        info["order_amount"] = decimal_text(cost)
    if key == "credit_buyable" or a == "OS":
        amount = read("amount")
        if cost is not None and amount is not None and cost > amount:
            add(row, "body.price", "amount_exceeded", url, True)
    if a == "KS":
        # @source https://developers.hanaw.com/apis/domestic-stock/accounts/get-buyable
        # @field buyable.min_amount (number)
        # @official 최소 주문가능금액(원). 결제일에 미수가 생기지 않는 범위에서 주문할 수 있는 금액입니다.
        minimum = read("min_amount")
        safe_qty = read("min_quantity")
        if (cost is not None and minimum is not None and cost > minimum) or (
            safe_qty is not None and qty > safe_qty
        ):
            add(row, key + ".min_amount", "settlement_risk", url)


class Batch:
    """Apply valid orders in input order. Nothing is reserved at the broker."""

    def __init__(self, show):
        self.show = show
        self.spent = {}
        self.quantities = {}
        self.cash_limit = None
        self.uncertain = False
        self.sells = set()

    def apply(self, row, asset, body, reads, reader):
        if "capacity" not in reads:
            return
        url, _ = req = reads["capacity"]
        if row["errors"]:
            return
        if asset not in ("KS", "OS"):
            # @edge 파생상품은 계약 승수와 증거금을 주식 주문금액으로 환산하지 않는다.
            add(row, "capacity", "batch_review", url)
            return
        if body["side"] != "BUY":
            # @edge 매도대금은 가용 현금에 더하지 않는다. 같은 종목의 중복 매도는 별도 확인한다.
            holding = (asset, body.get("market"), body["symbol"])
            if holding in self.sells:
                add(row, "capacity", "batch_review", url)
            self.sells.add(holding)
            return
        info = row["preflight"]["capacity"]
        result = info["batch"] = {"status": "skipped"}
        if row["warnings"]:
            return
        currency = info["currency"]
        key = info["basis"]
        pool = (currency, key)
        # @edge 시장가의 체결가와 통합증거금의 환산액은 확정할 수 없다.
        if (
            body["order_type"] != "LIMIT"
            or self.uncertain
            or (self.spent and pool not in self.spent)
        ):
            if body["order_type"] != "LIMIT":
                self.uncertain = True
            result["status"] = "unavailable"
            add(row, "capacity", "batch_review", url)
            return
        data, _ = reader.get(*req)
        limit = data[key]
        if "cash" in reads:
            # @source https://developers.hanaw.com/apis/domestic-stock/accounts/get-balance
            # @field balance.orderable_amount (number)
            # @official 주문가능금액(원). 주문에 사용할 수 있는 현금 금액입니다.
            # @rule 동일 계좌의 KRX·NXT·SOR 주문은 현금을 공유한다. 거래소별로 한도를 재설정하지 않는다.
            source, _ = cash = reads["cash"]
            balance, _ = reader.get(*cash)
            amount = numeric(balance["balance"]["orderable_amount"])
            if self.cash_limit is None or amount < self.cash_limit:
                self.cash_limit = amount
            amount = self.cash_limit
        else:
            source = url
            amount = numeric(limit["amount"])
        # @rule 개별 응답으로 검증한 금액만 사용한다. 출력 마스킹과 계산은 독립적이다.
        spent = self.spent.get(pool, Decimal(0))
        before = max(amount - spent, Decimal(0))
        cost = body["price"] * body["quantity"]
        quote = (pool, body.get("market"), body["symbol"], body["price"])
        used = self.quantities.get(quote, Decimal(0)) + body["quantity"]
        reserved = Decimal(0)
        if cost > before:
            result["status"] = "insufficient"
            add(row, "capacity.batch", "batch_cash_exceeded", source, True)
        elif used > numeric(limit["quantity"]):
            result["status"] = "insufficient"
            add(row, "capacity.batch", "batch_quantity_exceeded", url, True)
        elif asset == "KS" and (
            used > numeric(limit["min_quantity"])
            or used * body["price"] > numeric(limit["min_amount"])
        ):
            add(row, key + ".min_amount", "settlement_risk", url)
        else:
            result["status"] = "reserved"
            reserved = cost
            self.spent[pool] = spent + cost
            self.quantities[quote] = used
        if self.show:
            result.update(
                before=decimal_text(before),
                reserved=decimal_text(reserved),
                after=decimal_text(before - reserved),
            )
            if cost > before:
                result["shortfall"] = decimal_text(cost - before)


def run(jobs, contexts, opts):
    live = bool(opts.get("live"))
    started = monotonic()
    d, t, bank, master = (*now(), None, {}) if live else snapshot(opts["snapshot"])
    date_text = d.strftime("%Y%m%d")
    reader = Reader(opts.get("profile", "default"), bank, started)
    base = []
    errors = {}
    for i, c in enumerate(contexts):
        if not isinstance(c, dict):
            base.append(c)
            continue
        public = {k: v for k, v in c.items() if k not in EXTRA}
        if (
            (live and ("as_of_time" in c or "as_of_date" in c))
            or c.get("as_of_date", date_text) != date_text
            or c.get("as_of_time", t) != t
        ):
            errors[i] = "clock_mismatch"
        public.update(as_of_date=date_text, as_of_time=t)
        base.append(public)
    if live:
        master = stock_master(jobs)
    result = validate(jobs, base, opts.get("product"), True, master=master)
    if master is None:
        master = {}
    eligible = []
    for i, row in enumerate(result["results"]):
        row["preflight"] = {"market": {}, "instrument": {}, "capacity": {}}
        if i in errors:
            add(row, "context", errors[i], hard=True)
            continue
        route = row["url"]
        asset = RULE["orders"].get(route)
        if not asset:
            if route:
                add(row, "url", "unsupported_order")
            continue
        if any(
            not (x["code"].startswith("TS") or x["code"] in ("clock", "night_hours"))
            for x in row["errors"]
        ):
            continue
        b = jobs[i]["body"]
        c = contexts[i]
        if asset == "KS" and "instrument" not in c:
            kind = stock_type(master, b["symbol"])
            if kind:
                c = {**c, "instrument": kind}
        if not valid_meta(asset, route, b, c):
            add(row, "context", "preflight_context", hard=True)
            continue
        # Preserve local validation errors, but never look up this order using
        # an unreadable symbol cache.
        if any(item["code"] == "cache_unavailable" for item in row["warnings"]):
            continue
        session(row, asset, b, c, d, t)
        if (
            c.get("account_role") == "AGENT"
            or c.get("wrap")
            or any(n.startswith(("account_", "wrap_")) for n in b)
        ):
            add(row, "context.account_role", "account_scope")
            continue
        eligible.append((row, asset, b, c))
    if live:
        master.update(
            local_symbols(
                {(a, b["symbol"]) for _, a, b, _ in eligible if a not in ("KS", "OS")}
            )
        )
    entries = []
    for row, asset, b, c in eligible:
        route = row["url"]
        ref = master.get((asset, b["symbol"]))
        short = None
        if ref:
            short = ref["quote_symbol"]
            if (
                asset == "KS"
                and b["exchange"] != "SOR"
                and b["exchange"] not in ref["venues"]
            ):
                add(row, "body.exchange", "venue_mismatch", hard=True)
                continue
            if (
                (asset == "OD" and c.get("quote_symbol", short) != short)
                or (
                    asset == "KD"
                    and any(
                        c[k].endswith("_OPTION") != (ref["asset"] == "kr-option")
                        for k in ("instrument", "quote_exchange")
                        if k in c
                    )
                )
                or (
                    asset == "KS"
                    and "instrument" in c
                    and (c["instrument"] == "ETF") != (ref["asset"] == "kr-etf")
                )
            ):
                add(row, "context", "preflight_context", hard=True)
                continue
            if (
                asset == "KS"
                and b["exchange"] == "SOR"
                and any(v not in ref["venues"] for v in ("KRX", "NXT"))
            ):
                add(row, "body.exchange", "venue_mismatch")
        reads = plans(asset, route, b, c, short, opts.get("market-alerts"))
        if "quote" in reads:
            row["preflight"]["instrument"]["quote_symbol"] = reads["quote"][1]["symbol"]
        entries.append((row, asset, b, c, reads))
    reader.fetch(req for *_, reads in entries for req in reads.values())
    for row, a, b, c, reads in entries:
        if "quote" not in reads:
            add(row, "body.symbol", "symbol_mapping")
        if "capacity" not in reads:
            add(row, "capacity", "capacity_scope")
        for kind, (url, body) in reads.items():
            if url.endswith("/symbols/market-designations"):
                check_designations(
                    row, kind, (url, body), reads["quote"][1]["symbol"], d, reader
                )
                continue
            data, problem = reader.get(url, body)
            if problem:
                add(row, kind, problem, url)
            elif kind == "quote":
                check_quote(row, a, b, c, d, now()[1] if live else t, (url, body), data)
            else:
                check_funds(row, a, b, c, kind, url, data, opts.get("show-limits"))
    end_date, end_time = now() if live else (d, t)
    batch = Batch(opts.get("show-limits")) if len(jobs) > 1 else None
    for row, a, b, c, reads in entries:
        last = day(row["preflight"]["instrument"].get("last_trading_date"))
        if live and (
            end_date != d
            or monotonic() - started > 60
            or market(a, row["url"], b, c, d, t, last)
            != market(a, row["url"], b, c, end_date, end_time, last)
        ):
            add(row, "market.session", "observation_expired")
        if batch:
            batch.apply(row, a, b, reads, reader)
    for row in result["results"]:
        for name in ("errors", "warnings"):
            row[name].sort(key=lambda i: (i["field"], i["code"]))
        row["ok"] = not (row["errors"] or row["warnings"])
        row["status"] = (
            "invalid" if row["errors"] else "review" if row["warnings"] else "pass"
        )
    result["invalid"] = sum(r["status"] == "invalid" for r in result["results"])
    result["review"] = sum(r["status"] == "review" for r in result["results"])
    result.update(
        ok=not (result["invalid"] or result["review"]),
        mode="live" if live else "snapshot",
        as_of_date=date_text,
        as_of_time=t,
        timezone="Asia/Seoul",
        lookup_count=reader.count,
        market_alerts=bool(opts.get("market-alerts")),
    )
    return result


def clock(value):
    return value[:2] + ":" + value[2:4] + (":" + value[4:] if value[4:] != "00" else "")


def comma(number):
    units, point, extra = number.partition(".")
    return f"{int(units):,}" + point + extra


def lines(info):
    m = info["market"]
    q = info["instrument"]
    cap = info["capacity"]
    if m:
        segments = [
            name + " " + clock(start) + "~" + clock(end)
            for name, (start, end) in zip(m["sessions"], m["intervals"])
        ]
        yield "장 운영 · " + (" / ".join(segments) or "현재 확인된 거래 구간 없음")
        if m["allowed_order_types"]:
            types = ", ".join(RULE["order_labels"][s] for s in m["allowed_order_types"])
            flags = ", ".join(m["allowed_time_in_force"])
            yield (
                "허용 호가 · "
                + types
                + (" · 선택한 호가의 유효 조건 " + flags if flags else "")
            )
    parts = []
    for k, label in (
        ("quote_symbol", ""),
        ("listing_status_name", ""),
        ("last_trading_date", "최종거래일 "),
        ("trading_unit", "매매 단위 "),
    ):
        if k in q:
            parts.append(label + q[k])
    parts.extend(q.get("designations", []))
    if "trading_halt" in q:
        parts.append(RULE["halt_labels"][q["trading_halt"]])
    for k, label in (
        ("limits", "하한가~상한가"),
        ("dynamic_limits", "동적 가격제한폭"),
    ):
        if k in q:
            parts.append(label + " " + "~".join(map(comma, q[k])))
    if parts:
        yield "종목 · " + " · ".join(parts)
    if cap:
        how = RULE["basis_labels"].get(cap.get("basis"), "")
        unit = cap.get("currency", "")
        parts = [
            label + " " + comma(cap[key])
            for key, label in RULE["capacity_labels"]
            if key in cap
        ]
        title = " · ".join(v for v in ("주문 여력", how, unit) if v)
        yield title + " · " + (" · ".join(parts) or "금액·수량 비공개")
        if batch := cap.get("batch"):
            fields = [
                label + " " + comma(batch[k])
                for k, label in RULE["batch_labels"]
                if k in batch
            ]
            yield " · ".join(
                ["일괄 매수", RULE["batch_status"][batch["status"]], *fields]
            )
