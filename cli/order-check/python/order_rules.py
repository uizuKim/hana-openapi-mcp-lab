"""Order checks use public contracts. No rounding, order submission or remote lookup."""

import re
from decimal import Decimal

from market_session import RULE
from order_input import (
    CATALOG,
    MESSAGES,
    POLICY,
    PRODUCTS,
    day,
    ident_key,
    invalid_number,
    resolve,
    safe_key,
    text_ok,
)

ORIGINAL = {
    "order_id",
    "order_date",
    "symbol",
    "order_type",
    "exchange",
    "time_in_force",
    "remaining_quantity",
    "filled_quantity",
}
EXTRA = {
    "original",
    "account_role",
    "as_of_date",
    "as_of_time",
    "next_business_date",
    "instrument",
    "tick_size",
    "wrap",
}
POLICY_CODES = {
    "tick",
    "tick_conflict",
    "tick_context",
    "tick_missing",
    "us_precision",
    "us_tick",
    "night",
    "limit_only",
    "clock",
    "hours_review",
    "night_hours",
    "elw_lot",
    "elw_type",
}
GUIDE_CODES = {
    "origin_missing",
    "origin_mismatch",
    "filled",
    "full_remaining",
    "fas_only",
}
CODES = {
    "KS": "kr-stock",
    "KD": "kr-derivative",
    "OS": "global-stock",
    "OD": "global-derivative",
}


def number(v):
    return v if isinstance(v, Decimal) else None


def tick(instrument, price):
    return Decimal(
        next(
            step
            for floor, step in reversed(POLICY["ticks"][instrument])
            if abs(price) >= floor
        )
    )


class Check:
    def __init__(self, index):
        self.result = {
            "index": index,
            "url": None,
            "api": None,
            "product": None,
            "signature_required": None,
            "errors": [],
            "warnings": [],
        }
        self.src = POLICY["openapi"]
        self.body = {}
        self.ctx = {}
        self.original = {}
        self.raw = {}
        self.path = ""
        self.ident = None

    def issue(self, field, code, expected=(), warning=False):
        source = (
            RULE["sources"]["master"]
            if code in ("instrument_conflict", "cache_unavailable")
            else POLICY["policy"]
            if code in POLICY_CODES or code.startswith("TS")
            else POLICY["guide"]
            if code in GUIDE_CODES
            else self.src
        )
        item = {
            "field": field,
            "code": code,
            "message": MESSAGES[code],
            "source": source,
        }
        if expected:
            item["expected"] = list(expected)
        self.result["warnings" if warning else "errors"].append(item)

    def err(self, name, code, expected=()):
        self.issue("body." + name, code, expected)

    def warn(self, name, code, expected=()):
        self.issue("body." + name, code, expected, True)

    def finish(self):
        for key in ("errors", "warnings"):
            rows = self.result[key]
            rows.sort(key=lambda r: (r["field"], r["code"]))
        ok = not self.result["errors"]
        self.result.update(
            ok=ok,
            status="invalid"
            if not ok
            else "review"
            if self.result["warnings"]
            else "pass",
        )
        return self.result

    def extra(self, context):
        if not isinstance(context, dict):
            self.issue("context", "object")
            return
        if len(context) > 64:
            self.issue("context", "unknown")
            return
        for k, v in context.items():
            f = "context." + safe_key(k)
            if k not in EXTRA:
                self.issue(f, "unknown")
                continue
            if k == "original":
                if not isinstance(v, dict):
                    self.issue(f, "object")
                    continue
                if len(v) > 64:
                    self.issue(f, "unknown")
                    continue
                for n, value in v.items():
                    name = f + "." + safe_key(n)
                    if n not in ORIGINAL:
                        self.issue(name, "unknown")
                    elif n in ("remaining_quantity", "filled_quantity") or (
                        n == "order_id" and number(value) is not None
                    ):
                        problem = invalid_number(value)
                        if problem:
                            self.issue(name, problem)
                        elif value < 0 or int(value) != value:
                            self.issue(name, "whole")
                        else:
                            self.original[n] = (
                                str(int(value)) if n == "order_id" else value
                            )
                    elif not text_ok(value):
                        self.issue(name, "string")
                    elif n == "order_date" and not day(value):
                        self.issue(name, "date")
                    else:
                        self.original[n] = value
                continue
            if k == "wrap":
                if not isinstance(v, bool):
                    self.issue(f, "boolean")
                else:
                    self.ctx[k] = v
            elif k == "tick_size":
                reason = invalid_number(v)
                if reason:
                    self.issue(f, reason)
                elif v <= 0:
                    self.issue(f, "positive")
                else:
                    self.ctx[k] = v
            elif k in ("as_of_date", "next_business_date"):
                if day(v):
                    self.ctx[k] = v
                else:
                    self.issue(f, "date")
            elif k == "as_of_time":
                if isinstance(v, str) and re.fullmatch(
                    r"(?:[01][0-9]|2[0-3])[0-5][0-9][0-5][0-9]", v
                ):
                    self.ctx[k] = v
                else:
                    self.issue(f, "time")
            else:
                options = (
                    ["SELF", "AGENT"]
                    if k == "account_role"
                    else POLICY["instrument"].get(self.asset, [])
                )
                if not options:
                    self.issue(f, "irrelevant")
                elif v not in options:
                    self.issue(f, "choice", options)
                else:
                    self.ctx[k] = v

    def fields(self, raw):
        # @source https://developers.hanaw.com/openapi.json
        # @rule 필수, 자료형, 열거값을 먼저 검사한다. 실패한 값은 후속 계산에 쓰지 않는다.
        specs = self.api["fields"]
        for n in raw.keys() - specs.keys():
            self.err(safe_key(n), "unknown")
        for n, spec in specs.items():
            if n not in raw:
                if spec.get("required"):
                    self.err(n, "required")
                continue
            v = raw[n]
            if spec["type"] == "number":
                problem = invalid_number(v)
                if problem:
                    self.err(n, problem)
                    continue
                if n in ("quantity", "start_order_id", "wrap_plan_number", "loan_id"):
                    if v <= 0 and n != "start_order_id":
                        self.err(n, "positive")
                    if v < 0 and n == "start_order_id":
                        self.err(n, "whole")
                    if v != int(v):
                        if (
                            n == "quantity"
                            and self.asset == CODES["OS"]
                            and self.path.endswith("/stocks/orders/create")
                        ):
                            self.warn(n, "fraction_review")
                        else:
                            self.err(n, "whole")
                if (
                    n in ("price", "min_price", "max_price")
                    and self.asset in (CODES["KS"], CODES["OS"])
                    and v <= 0
                ):
                    self.err(n, "positive")
                if n in ("min_price", "max_price") and v != int(v):
                    self.err(n, "whole")
            elif not text_ok(v):
                self.err(n, "string")
                continue
            elif spec.get("choices") and v not in spec["choices"]:
                self.err(n, "choice", spec["choices"])
                continue
            elif (n == "date" or n.endswith("_date")) and day(v) is None:
                self.err(n, "date")
                continue
            elif n == "price_offset" and not re.fullmatch("[+-]?[0-9]+", v):
                self.err(n, "price_offset")
            elif n == "currency" and not re.fullmatch("[A-Z]{3}", v):
                self.err(n, "currency")
            elif n == "symbol":
                # @source https://developers.hanaw.com/apis/domestic-stock/orders/create-order
                # @field symbol (string)
                # @official 종목코드(표준종목코드, 12자리).
                if self.asset in (CODES["KS"], CODES["KD"], "account"):
                    if not re.fullmatch("[A-Z0-9]{12}", v):
                        self.err(n, "symbol12")
                elif self.asset == CODES["OS"]:
                    if self.path.endswith("/stocks/orders/create") and len(v) > 12:
                        self.err(n, "local_length")
                    if not v.isascii() or any(x.isspace() for x in v):
                        self.err(n, "local_symbol")
                elif self.asset == CODES["OD"]:
                    if re.fullmatch("[A-Za-z0-9]+[FGHJKMNQUVXZ][0-9]", v):
                        self.err(n, "contract_year")
                    elif not re.fullmatch("[A-Za-z0-9]+[FGHJKMNQUVXZ][0-9]{2}", v):
                        self.warn(n, "contract_review")
            self.body[n] = v

    def accounts(self):
        agent = self.ctx.get("account_role") == "AGENT"
        for n in self.api["fields"]:
            if n.startswith("account_"):
                if agent and n not in self.raw:
                    self.err(n, "agent_required")
                if not agent and n in self.raw:
                    self.err(n, "delegate")
        if agent:
            self.issue("context.account_role", "encrypted", warning=True)
        for n in ("wrap_order_type", "wrap_plan_number"):
            if n in self.raw and self.ctx.get("wrap") is not True:
                if "wrap" in self.ctx:
                    self.err(n, "wrap")
                else:
                    self.warn(n, "wrap_review")

    def require_only(self, n, required, yes, no):
        if required and n not in self.raw:
            self.err(n, yes)
        if not required and n in self.raw:
            self.err(n, no)

    def prices(self):
        # @source https://developers.hanaw.com/apis/overseas-derivatives/orders/create-order
        # @field stop_price (number)
        # @official 스톱 발동 가격(거래 통화, 소수 8자리).
        b = self.body
        typ = b.get("order_type")
        if typ and self.api["fields"].get("price", {}).get("conditional"):
            if self.asset == CODES["OS"]:
                if typ in POLICY["os_price"] + POLICY["os_no_price"]:
                    self.require_only(
                        "price",
                        typ in POLICY["os_price"],
                        "price_required",
                        "price_forbidden",
                    )
                else:
                    self.warn("price", "price_review")
            elif (
                self.action == "read"
                and typ != "LIMIT"
                and (self.asset == CODES["KD"] or self.path.endswith("/credit-buyable"))
            ):
                if "price" in self.raw:
                    self.warn("price", "price_review")
            else:
                self.require_only(
                    "price",
                    typ in ("LIMIT", "CONDITIONAL_LIMIT"),
                    "price_required",
                    "price_forbidden",
                )
        if typ and "stop_price" in self.api["fields"]:
            self.require_only(
                "stop_price", typ == "STOP", "stop_required", "stop_forbidden"
            )
        if self.asset == CODES["OD"] and self.action == "create":
            gtd = b.get("time_in_force") == "GTD"
            if gtd and typ == "MARKET":
                self.err("time_in_force", "gtd_market")
            if "time_in_force" in b or "time_in_force" not in self.raw:
                self.require_only("expiry_date", gtd, "gtd_date", "fas_date")
            if "close_method" in b or "close_method" not in self.raw:
                self.require_only(
                    "position_id",
                    b.get("close_method") == "DESIGNATED",
                    "position",
                    "no_position",
                )
        if self.action == "read":
            return
        instrument = self.ctx.get("instrument")
        if self.asset == CODES["KD"] and self.action == "create":
            if (
                instrument
                and "/night-orders/" in self.path
                and instrument not in POLICY["night"]
            ):
                self.err("symbol", "night")
            time = self.ctx.get("as_of_time")
            if time and "/night-orders/" in self.path and "060000" <= time < "175000":
                self.issue("context.as_of_time", "night_hours")
            if typ == "MARKET" and instrument in POLICY["limit_only"]:
                self.err("order_type", "limit_only")
        for n in ("price", "stop_price"):
            if n not in b:
                continue
            value = b[n]
            if self.asset == CODES["OD"] and value % Decimal("0.00000001"):
                self.err(n, "precision")
            self.check_tick(n, value, instrument)

    def check_tick(self, n, v, instrument):
        # @source https://developers.hanaw.com/guides/order-policy
        # @rule 금액을 이진 부동소수점으로 변환하지 않는다. 호가 단위가 불명확하면 보완을 요청한다.
        explicit = self.ctx.get("tick_size")
        if self.asset == CODES["OS"] and self.body.get("market") == "US":
            if v % (Decimal("0.01") if v >= 1 else Decimal("0.0001")):
                self.err(n, "us_precision")
            elif v < 1 and v % Decimal("0.001") and explicit is None:
                self.warn(n, "us_tick")
        if instrument in POLICY["ticks"]:
            step = tick(instrument, v)
            if explicit is not None and explicit != step:
                self.issue("context.tick_size", "tick_conflict", [format(step, "f")])
            if v % step:
                self.err(n, "tick", [format(step, "f")])
        elif self.asset == CODES["KS"]:
            steps = {tick(t, v) for t in POLICY["instrument"]["kr-stock"]}
            if all(v % s for s in steps):
                self.err(n, "tick")
                return
            elif explicit is None and any(v % s for s in steps):
                self.warn(n, "tick_context")
        elif explicit is None and not (
            self.asset == CODES["OS"] and self.body.get("market") == "US"
        ):
            self.warn(n, "tick_missing")
        if explicit is not None and v % explicit and instrument not in POLICY["ticks"]:
            self.err(n, "tick")

    def domestic(self):
        b = self.body
        if self.asset != CODES["KS"]:
            return
        typ = b.get("order_type")
        venue = b.get("exchange")
        tif = b.get("time_in_force", "")
        if typ and venue and self.action in ("create", "replace"):
            scheduled = "scheduled-orders/" in self.path
            valid = POLICY["scheduled_tif" if scheduled else "stock_tif"][venue]
            # @source https://developers.hanaw.com/apis/domestic-stock/orders/create-credit-order
            # @edge 신용 주문의 시간외 유형은 KRX에서만 지원한다.
            if venue == "NXT" and "/credit-orders/" in self.path:
                valid = POLICY["credit_nxt_tif"]
            if typ not in valid:
                self.err("order_type", "exchange_type", sorted(valid))
            elif tif not in valid[typ] and (
                "time_in_force" in b or "time_in_force" not in self.raw
            ):
                self.err("time_in_force", "tif", [v or "생략" for v in valid[typ]])
            if not scheduled and self.action == "create":
                self.clock(venue, typ, tif)
        if self.ctx.get("instrument") == "ELW" and self.action != "read":
            if typ and typ != "LIMIT":
                self.err("order_type", "elw_type", ["LIMIT"])
            if b.get("quantity", 0) % 10:
                self.err("quantity", "elw_lot")
        credit = b.get("credit_type")
        if credit:
            side = POLICY["credit_side"][credit]
            if "side" in b and b["side"] != side:
                self.err("side", "credit_side", [side])
            if credit == "05" and venue == "SOR":
                self.err("exchange", "credit_sor")
            if credit in ("01", "03", "05"):
                for n in ("loan_date", "loan_id"):
                    if n in self.raw:
                        self.err(n, "loan_new")
            elif not {"loan_id", "loan_date"}.intersection(self.raw):
                self.err("loan_id", "loan_repay")
        if "price_offset" in b and b.get("price_basis", "NONE") == "NONE":
            self.warn("price_offset", "offset_basis")
        if ("min_price" in self.raw) != ("max_price" in self.raw):
            self.err(
                "max_price" if "min_price" in self.raw else "min_price", "price_pair"
            )
        if "min_price" in b and "max_price" in b and b["min_price"] > b["max_price"]:
            self.err("max_price", "price_range")
        for n, t in (
            ("day_schedule_status", "DAY"),
            ("period_schedule_status", "PERIOD"),
        ):
            if b.get(n, "ALL") != "ALL" and b.get("scheduled_order_type") != t:
                self.warn(n, "status_filter")

    def clock(self, venue, typ, tif):
        t = self.ctx.get("as_of_time")
        if not t:
            return
        # @source https://developers.hanaw.com/guides/order-policy
        # @rule 문서에 오류 코드가 명시된 조건에만 TS 코드를 표시한다.
        if venue == "NXT":
            if "085000" <= t < "090030":
                self.err("exchange", "TS1224")
            if "152000" <= t < "153000":
                self.err("exchange", "TS1225")
            if typ == "MARKET" and (
                "080000" <= t < "085000" or "154000" <= t < "200000"
            ):
                self.err("order_type", "TS1222")
            if typ == "AFTER_HOURS_CLOSE" and not "153000" <= t < "160000":
                self.err("order_type", "TS1243")
            if tif == "GTP" and not "080000" <= t < "085000":
                self.err("time_in_force", "TS2709")
            if typ != "AFTER_HOURS_CLOSE" and "153000" <= t < "154000":
                self.err("order_type", "clock")
        if venue == "KRX":
            if typ == "PRE_MARKET" and not "083000" <= t < "084000":
                self.err("order_type", "clock")
            elif typ == "AFTER_HOURS_CLOSE" and not "154000" <= t < "160000":
                self.err("order_type", "TS1244")
            elif typ != "LIMIT" and "160000" <= t < "200000":
                self.err("order_type", "TS2715")
        if not "080000" <= t < "200000" or (
            venue == "KRX"
            and (
                t < "083000" or "153000" <= t < "160000" and typ != "AFTER_HOURS_CLOSE"
            )
        ):
            self.issue("context.as_of_time", "hours_review", warning=True)

    def dates(self):
        b = self.body
        as_of = day(self.ctx.get("as_of_date"))
        start, end = day(b.get("start_date")), day(b.get("end_date"))
        if start and end:
            if end < start:
                self.err("end_date", "date_range")
            elif (end - start).days + 1 > 30:
                # 양 끝 날짜를 포함한다. 기존 호출자가 쓰는 오류 코드는 유지한다.
                self.err("end_date", "month")
        if self.path.endswith("/trade-summary") and end:
            if not as_of:
                self.warn("end_date", "date_context")
            elif end > as_of:
                self.err("end_date", "future_date")
        expiry = day(b.get("expiry_date"))
        if expiry:
            if not as_of:
                self.warn("expiry_date", "date_context")
            elif expiry < as_of:
                self.err("expiry_date", "expiry")
        start, end = day(b.get("schedule_start_date")), day(b.get("schedule_end_date"))
        if start and end and end < start:
            self.err("schedule_end_date", "date_range")
        if start and self.asset == CODES["KS"]:
            if end and (end - start).days + 1 > 30:
                self.err("schedule_end_date", "schedule_days")
            upcoming = day(self.ctx.get("next_business_date"))
            if upcoming and as_of and upcoming <= as_of:
                self.issue("context.next_business_date", "next_business")
            if (upcoming and start < upcoming) or (as_of and start <= as_of):
                self.err("schedule_start_date", "next_business")
            elif not upcoming:
                self.warn("schedule_start_date", "calendar")

    def prior(self):
        # @source https://developers.hanaw.com/apis/order-api-guide
        # @rule 정정은 체결 전 주문만 허용한다. 잔량을 제공하지 않으면 대조를 보류한다.
        if self.action not in ("replace", "cancel"):
            return
        b = self.body
        prev = self.original
        scheduled = "scheduled-orders/" in self.path
        missing = []
        for n in ("order_id", "symbol", "order_date", "order_type", "exchange"):
            value = self.ident if n == "order_id" else b.get(n)
            if value is None:
                continue
            if n not in prev:
                missing.append(n)
            elif value != prev[n]:
                self.issue(
                    "url.order_id" if n == "order_id" else "body." + n,
                    "origin_mismatch",
                )
        if self.action == "replace":
            if "filled_quantity" not in prev:
                missing.append("filled_quantity")
            elif prev["filled_quantity"] > 0:
                self.issue("context.original.filled_quantity", "filled")
            if self.asset == CODES["KD"]:
                if "time_in_force" not in prev:
                    missing.append("time_in_force")
                elif prev["time_in_force"] != "FAS":
                    self.issue("context.original.time_in_force", "fas_only")
        if not scheduled:
            remain = prev.get("remaining_quantity")
            q = b.get("quantity")
            if remain is None:
                missing.append("remaining_quantity")
            elif remain <= 0 or (q is not None and q > remain):
                self.issue(
                    "body.quantity"
                    if q is not None
                    else "context.original.remaining_quantity",
                    "remaining",
                )
            elif (
                self.asset == CODES["OD"]
                and self.action == "cancel"
                and q is not None
                and q != remain
            ):
                self.err("quantity", "full_remaining")
        if missing:
            self.issue("context.original", "origin_missing", missing, True)

    def stock_pricing(self, master):
        from read_only import stock_type

        if master is None and self.body.get("symbol"):
            self.warn("symbol", "cache_unavailable")
        detected = stock_type(master or {}, self.body.get("symbol"))
        supplied = self.ctx.get("instrument")
        if detected and supplied and supplied != detected:
            self.issue("context.instrument", "instrument_conflict", [detected])
        if detected:
            self.ctx["instrument"] = detected
        kind = self.ctx.get("instrument")
        if kind and "price" in self.body:
            # @source https://developers.hanaw.com/guides/order-policy
            # @rule 주문 단가가 속한 구간의 호가 단위를 적용한다.
            self.result["pricing"] = {
                "instrument": kind,
                "basis": "master" if detected == kind else "context",
                "tick_size": format(tick(kind, self.body["price"]), "f"),
            }

    def run(self, job, context, product, seen, master):
        if (
            not isinstance(job, dict)
            or not {"url", "body"} <= job.keys()
            or job.keys() - {"id", "url", "product", "body"}
        ):
            self.issue("request", "bad_item")
            return self.finish()
        key = ident_key(job.get("id", Decimal(self.result["index"])))
        if key is None:
            self.issue("id", "invalid_id")
        elif key in seen:
            self.issue("id", "duplicate_id")
        else:
            seen.add(key)
        self.path, self.ident, valid = resolve(job["url"])
        if not self.path:
            self.issue("url", "unknown_route")
            return self.finish()
        self.api = CATALOG[self.path]
        self.src = self.api["source"]
        self.asset = self.api["asset"]
        self.action = self.api["action"]
        expected = self.api["product"] or product
        supplied = job.get("product", product)
        if (
            ("product" in job and supplied not in PRODUCTS)
            or (expected and supplied and supplied != expected)
            or (product and product != expected)
        ):
            self.issue("product", "product", [expected] if expected else PRODUCTS)
        self.result.update(
            url=self.path,
            api=self.api["title"],
            product=expected or (supplied if supplied in PRODUCTS else None),
            signature_required=self.action != "read",
        )
        if not valid:
            self.issue("url.order_id", "order_id")
            self.ident = None
        self.extra(context)
        if not isinstance(job["body"], dict):
            self.issue("body", "object")
            return self.finish()
        self.raw = job["body"]
        if len(self.raw) > 64:
            self.issue("body", "unknown")
            return self.finish()
        self.fields(self.raw)
        if self.asset == CODES["KS"]:
            self.stock_pricing(master)
        self.accounts()
        self.prices()
        self.domestic()
        self.dates()
        for n in ("cancel_type", "replace_type"):
            if n in self.body:
                self.require_only(
                    "quantity", self.body[n] == "PARTIAL", "partial", "all"
                )
        self.prior()
        return self.finish()


_AUTO_MASTER = object()


def validate(jobs, contexts, product=None, strict=False, *, master=_AUTO_MASTER):
    if master is _AUTO_MASTER:
        from read_only import stock_master

        master = stock_master(jobs)
    seen = set()
    rows = [
        Check(i).run(job, c, product, seen, master)
        for i, (job, c) in enumerate(zip(jobs, contexts, strict=True))
    ]
    invalid = sum(r["status"] == "invalid" for r in rows)
    review = sum(r["status"] == "review" for r in rows)
    return {
        "ok": invalid == 0 and not (strict and review),
        "sent": False,
        "count": len(rows),
        "invalid": invalid,
        "review": review,
        "results": rows,
    }
