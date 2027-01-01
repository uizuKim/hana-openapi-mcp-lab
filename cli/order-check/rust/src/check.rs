use crate::input::*;
use crate::read_only::{stock_master, stock_type, Master};
use serde_json::{json, Value};
use std::collections::BTreeSet;

fn contains(v: &Value, s: &str) -> bool {
    v.as_array().is_some_and(|a| a.iter().any(|k| k == s))
}
fn known(v: &Value) -> bool {
    v.is_object() && v.as_object().is_some_and(|o| o.len() <= 64)
}
fn has(v: &Value, n: &str) -> bool {
    v.get(n).is_some()
}
fn symbol_year(v: &str) -> usize {
    for digits in [1, 2] {
        if v.len() < digits + 2 || !v.is_ascii() {
            continue;
        }
        let idx = v.len() - digits - 1;
        if v[..idx].bytes().all(|c| c.is_ascii_alphanumeric())
            && b"FGHJKMNQUVXZ".contains(&v.as_bytes()[idx])
            && v[idx + 1..].bytes().all(|c| c.is_ascii_digit())
        {
            return digits;
        }
    }
    0
}
fn tick(kind: &str, v: i128) -> Option<&'static str> {
    let steps = POLICY["ticks"][kind].as_array()?;
    steps
        .iter()
        .rev()
        .find(|r| v.abs() >= i128::from(r[0].as_i64().unwrap()) * UNIT)?
        .get(1)?
        .as_str()
}
struct Issues {
    source: &'static str,
    errors: Vec<Value>,
    warnings: Vec<Value>,
}
impl Issues {
    fn add(&mut self, field: &str, code: &str, extra: &[&str], warn: bool) {
        let source = match code {
            "instrument_conflict" | "cache_unavailable" => {
                string(&crate::market_session::RULE["sources"]["master"])
            }
            "tick" | "tick_conflict" | "tick_context" | "tick_missing" | "us_precision"
            | "us_tick" | "night" | "limit_only" | "clock" | "elw_lot" | "elw_type"
            | "hours_review" | "night_hours" => string(&POLICY["policy"]),
            key if key.starts_with("TS") => string(&POLICY["policy"]),
            "origin_missing" | "origin_mismatch" | "filled" | "full_remaining" | "fas_only" => {
                string(&POLICY["guide"])
            }
            _ => self.source,
        };
        let mut row = json!({"field":field,"code":code,"message":MESSAGES[code],"source":source});
        if !extra.is_empty() {
            row["expected"] = json!(extra)
        }
        if warn {
            self.warnings.push(row)
        } else {
            self.errors.push(row)
        }
    }
    fn issue(&mut self, field: &str, code: &str) {
        self.add(field, code, &[], false)
    }
    fn err(&mut self, k: &str, code: &str) {
        self.issue(&format!("body.{k}"), code)
    }
    fn warn(&mut self, k: &str, code: &str) {
        self.add(&format!("body.{k}"), code, &[], true)
    }
    fn expected(&mut self, k: &str, code: &str, choices: &[&str]) {
        self.add(&format!("body.{k}"), code, choices, false)
    }
    fn finish(mut self, mut row: Value) -> Value {
        for list in [&mut self.errors, &mut self.warnings] {
            list.sort_by(|a, b| {
                (string(&a["field"]), string(&a["code"]))
                    .cmp(&(string(&b["field"]), string(&b["code"])))
            });
        }
        row["status"] = json!(if !self.errors.is_empty() {
            "invalid"
        } else if !self.warnings.is_empty() {
            "review"
        } else {
            "pass"
        });
        row["ok"] = json!(self.errors.is_empty());
        row["warnings"] = Value::Array(self.warnings);
        row["errors"] = Value::Array(self.errors);
        row
    }
}

struct Check<'a> {
    path: &'static str,
    ident: Option<&'a str>,
    api: &'static Value,
    asset: &'static str,
    action: &'static str,
    raw: &'a Value,
    body: Value,
    ctx: Value,
    original: Value,
}
impl Check<'_> {
    fn extra(&mut self, c: &Value, issues: &mut Issues) {
        if !known(c) {
            issues.issue("context", if c.is_object() { "unknown" } else { "object" });
            return;
        }
        for (k, v) in c.as_object().unwrap() {
            let field = format!("context.{}", safe_key(k));
            let mut problem = None;
            match k.as_str() {
                "original" => {
                    self.origin_input(v, issues);
                    continue;
                }
                "wrap" => {
                    if !v.is_boolean() {
                        problem = Some("boolean")
                    }
                }
                "tick_size" => match number(v) {
                    Err(reason) => problem = Some(reason),
                    Ok(n) if n <= 0 => problem = Some("positive"),
                    _ => {}
                },
                "as_of_date" | "next_business_date" => {
                    if day(string(v)).is_none() {
                        problem = Some("date")
                    }
                }
                "as_of_time" => {
                    if !valid_time(string(v)) {
                        problem = Some("time")
                    }
                }
                "account_role" | "instrument" => {
                    let options: Vec<&str> = if k == "account_role" {
                        vec!["SELF", "AGENT"]
                    } else {
                        POLICY["instrument"][self.asset]
                            .as_array()
                            .into_iter()
                            .flatten()
                            .map(string)
                            .collect()
                    };
                    if options.is_empty() {
                        problem = Some("irrelevant")
                    } else if !options.contains(&string(v)) {
                        issues.add(&field, "choice", &options, false);
                        continue;
                    }
                }
                _ => problem = Some("unknown"),
            }
            if let Some(code) = problem {
                issues.issue(&field, code)
            } else {
                self.ctx[k] = v.clone()
            }
        }
    }
    fn origin_input(&mut self, v: &Value, issues: &mut Issues) {
        if !known(v) {
            issues.issue(
                "context.original",
                if v.is_object() { "unknown" } else { "object" },
            );
            return;
        }
        for (n, val) in v.as_object().unwrap() {
            let f = format!("context.original.{}", safe_key(n));
            if !matches!(
                n.as_str(),
                "order_id"
                    | "symbol"
                    | "order_date"
                    | "order_type"
                    | "time_in_force"
                    | "exchange"
                    | "remaining_quantity"
                    | "filled_quantity"
            ) {
                issues.issue(&f, "unknown");
            } else if matches!(n.as_str(), "remaining_quantity" | "filled_quantity")
                || n == "order_id" && val.is_number()
            {
                match number(val) {
                    Err(reason) => issues.issue(&f, reason),
                    Ok(x) if x < 0 || x % UNIT != 0 => issues.issue(&f, "whole"),
                    Ok(x) if n == "order_id" => {
                        self.original[n] = Value::String((x / UNIT).to_string())
                    }
                    _ => self.original[n] = val.clone(),
                }
            } else if !text_ok(val) {
                issues.issue(&f, "string")
            } else if n == "order_date" && day(string(val)).is_none() {
                issues.issue(&f, "date")
            } else {
                self.original[n] = val.clone()
            }
        }
    }
    fn fields(&mut self, issues: &mut Issues) {
        let specs = &self.api["fields"];
        for k in self.raw.as_object().unwrap().keys() {
            if !has(specs, k) {
                issues.err(safe_key(k), "unknown")
            }
        }
        for (key, spec) in specs.as_object().unwrap() {
            let k = key.as_str();
            let Some(val) = self.raw.get(k) else {
                if spec["required"] == true {
                    issues.err(k, "required")
                }
                continue;
            };
            let s = string(val);
            if spec["type"] == "number" {
                let v = match number(val) {
                    Ok(n) => n,
                    Err(code) => {
                        issues.err(k, code);
                        continue;
                    }
                };
                if matches!(
                    k,
                    "quantity" | "start_order_id" | "wrap_plan_number" | "loan_id"
                ) {
                    if v <= 0 && k != "start_order_id" {
                        issues.err(k, "positive")
                    }
                    if v < 0 && k == "start_order_id" {
                        issues.err(k, "whole")
                    }
                    if v % UNIT != 0 {
                        if k == "quantity"
                            && self.asset == "global-stock"
                            && self.path.ends_with("/stocks/orders/create")
                        {
                            issues.warn(k, "fraction_review")
                        } else {
                            issues.err(k, "whole")
                        }
                    }
                }
                if matches!(k, "price" | "min_price" | "max_price")
                    && matches!(self.asset, "kr-stock" | "global-stock")
                    && v <= 0
                {
                    issues.err(k, "positive")
                }
                if matches!(k, "min_price" | "max_price") && v % UNIT != 0 {
                    issues.err(k, "whole")
                }
            } else if !text_ok(val) {
                issues.err(k, "string");
                continue;
            } else if let Some(choices) = spec["choices"].as_array() {
                if !contains(&spec["choices"], s) {
                    issues.expected(k, "choice", &choices.iter().map(string).collect::<Vec<_>>());
                    continue;
                }
            } else if (k == "date" || k.ends_with("_date")) && day(s).is_none() {
                issues.err(k, "date");
                continue;
            } else if k == "price_offset" {
                let digits = s.strip_prefix(['-', '+']).unwrap_or(s);
                if digits.is_empty() || !digits.bytes().all(|c| c.is_ascii_digit()) {
                    issues.err(k, "price_offset")
                }
            } else if k == "currency"
                && !(s.len() == 3 && s.bytes().all(|c| c.is_ascii_uppercase()))
            {
                issues.err(k, "currency")
            } else if k == "symbol" {
                // @source https://developers.hanaw.com/apis/domestic-stock/orders/create-order
                // @field symbol (string)
                // @official 종목코드(표준종목코드, 12자리).
                match self.asset {
                    "kr-stock" | "kr-derivative" | "account" => {
                        if s.len() != 12
                            || !s
                                .bytes()
                                .all(|c| c.is_ascii_digit() || c.is_ascii_uppercase())
                        {
                            issues.err(k, "symbol12")
                        }
                    }
                    "global-stock" => {
                        if self.path.ends_with("/stocks/orders/create") && s.chars().count() > 12 {
                            issues.err(k, "local_length")
                        }
                        if !s.is_ascii() || s.chars().any(char::is_whitespace) {
                            issues.err(k, "local_symbol")
                        }
                    }
                    _ => match symbol_year(s) {
                        1 => issues.err(k, "contract_year"),
                        2 => {}
                        _ => issues.warn(k, "contract_review"),
                    },
                }
            }
            self.body[k] = val.clone()
        }
    }
    fn accounts(&self, issues: &mut Issues) {
        let agent = self.ctx["account_role"] == "AGENT";
        for k in self.api["fields"]
            .as_object()
            .unwrap()
            .keys()
            .filter(|k| k.starts_with("account_"))
        {
            if agent && !has(self.raw, k) {
                issues.err(k, "agent_required")
            }
            if !agent && has(self.raw, k) {
                issues.err(k, "delegate")
            }
        }
        if agent {
            issues.add("context.account_role", "encrypted", &[], true)
        }
        for k in ["wrap_plan_number", "wrap_order_type"] {
            if has(self.raw, k) && self.ctx["wrap"] != true {
                if has(&self.ctx, "wrap") {
                    issues.err(k, "wrap")
                } else {
                    issues.warn(k, "wrap_review")
                }
            }
        }
    }
    fn require_only(&self, issues: &mut Issues, k: &str, required: bool, yes: &str, no: &str) {
        if required != has(self.raw, k) {
            issues.err(k, if required { yes } else { no })
        }
    }

    fn prices(&self, issues: &mut Issues) {
        // @source https://developers.hanaw.com/apis/overseas-derivatives/orders/create-order
        // @field stop_price (number)
        // @official 스톱 발동 가격(거래 통화, 소수 8자리).
        let b = &self.body;
        let typ = string(&b["order_type"]);
        if !typ.is_empty() && self.api["fields"]["price"]["conditional"] == true {
            if self.asset == "global-stock" {
                let priced = contains(&POLICY["os_price"], typ);
                if priced || contains(&POLICY["os_no_price"], typ) {
                    self.require_only(issues, "price", priced, "price_required", "price_forbidden");
                } else {
                    issues.warn("price", "price_review")
                }
            } else if self.action == "read"
                && typ != "LIMIT"
                && (self.asset == "kr-derivative" || self.path.ends_with("/credit-buyable"))
            {
                if has(self.raw, "price") {
                    issues.warn("price", "price_review")
                }
            } else {
                self.require_only(
                    issues,
                    "price",
                    matches!(typ, "LIMIT" | "CONDITIONAL_LIMIT"),
                    "price_required",
                    "price_forbidden",
                );
            }
        }
        if !typ.is_empty() && has(&self.api["fields"], "stop_price") {
            self.require_only(
                issues,
                "stop_price",
                typ == "STOP",
                "stop_required",
                "stop_forbidden",
            )
        }
        if self.asset == "global-derivative" && self.action == "create" {
            let gtd = b["time_in_force"] == "GTD";
            if gtd && typ == "MARKET" {
                issues.err("time_in_force", "gtd_market")
            }
            if has(b, "time_in_force") || !has(self.raw, "time_in_force") {
                self.require_only(issues, "expiry_date", gtd, "gtd_date", "fas_date")
            }
            if has(b, "close_method") || !has(self.raw, "close_method") {
                self.require_only(
                    issues,
                    "position_id",
                    b["close_method"] == "DESIGNATED",
                    "position",
                    "no_position",
                )
            }
        }
        if self.action == "read" {
            return;
        }
        let kind = string(&self.ctx["instrument"]);
        if self.asset == "kr-derivative" && self.action == "create" {
            if !kind.is_empty()
                && self.path.contains("/night-orders/")
                && !contains(&POLICY["night"], kind)
            {
                issues.err("symbol", "night")
            }
            let time = string(&self.ctx["as_of_time"]);
            if self.path.contains("/night-orders/") && ("060000".."175000").contains(&time) {
                issues.issue("context.as_of_time", "night_hours");
            }
            if typ == "MARKET" && contains(&POLICY["limit_only"], kind) {
                issues.err("order_type", "limit_only")
            }
        }
        for k in ["price", "stop_price"] {
            if let Ok(v) = number(&b[k]) {
                if self.asset == "global-derivative" && v % (UNIT / 100_000_000) != 0 {
                    issues.err(k, "precision")
                }
                self.check_tick(issues, k, v, kind)
            }
        }
    }
    fn stock_pricing(&mut self, master: Option<&Master>, issues: &mut Issues, row: &mut Value) {
        let symbol = string(&self.body["symbol"]);
        if master.is_none() && !symbol.is_empty() {
            issues.warn("symbol", "cache_unavailable");
        }
        let detected = master.and_then(|m| stock_type(m, symbol));
        if let Some(kind) = detected {
            if has(&self.ctx, "instrument") && self.ctx["instrument"] != kind {
                issues.add("context.instrument", "instrument_conflict", &[kind], false);
            }
            self.ctx["instrument"] = json!(kind);
        }
        // @source https://developers.hanaw.com/guides/order-policy
        // @rule 주문 단가가 속한 구간에서 호가 단위를 읽는다.
        let kind = string(&self.ctx["instrument"]);
        if let Some(step) = number(&self.body["price"])
            .ok()
            .and_then(|price| tick(kind, price))
        {
            row["pricing"] = json!({
                "instrument":kind,
                "basis":if detected.is_some() {"master"} else {"context"},
                "tick_size":step
            });
        }
    }

    fn check_tick(&self, issues: &mut Issues, k: &str, v: i128, kind: &str) {
        // @source https://developers.hanaw.com/guides/order-policy
        // @rule 호가 단위가 종목별로 다르면 입력한 보조 정보와 대조한다.
        let explicit = number(&self.ctx["tick_size"]).ok();
        let us = self.asset == "global-stock" && self.body["market"] == "US";
        if us {
            if v % (if v >= UNIT { UNIT / 100 } else { UNIT / 10_000 }) != 0 {
                issues.err(k, "us_precision")
            } else if v < UNIT && v % (UNIT / 1000) != 0 && explicit.is_none() {
                issues.warn(k, "us_tick")
            }
        }
        if let Some(step) = tick(kind, v) {
            if explicit.is_some_and(|n| n != scaled(step).unwrap()) {
                issues.add("context.tick_size", "tick_conflict", &[step], false)
            }
            if v % scaled(step).unwrap() != 0 {
                issues.expected(k, "tick", &[step])
            }
            return;
        }
        if self.asset == "kr-stock" {
            let steps = POLICY["instrument"]["kr-stock"]
                .as_array()
                .unwrap()
                .iter()
                .map(|name| scaled(tick(string(name), v).unwrap()).unwrap())
                .collect::<Vec<_>>();
            if steps.iter().all(|s| v % s != 0) {
                issues.err(k, "tick");
                return;
            }
            if explicit.is_none() && steps.iter().any(|s| v % s != 0) {
                issues.warn(k, "tick_context")
            }
        } else if explicit.is_none() && !us {
            issues.warn(k, "tick_missing")
        }
        if explicit.is_some_and(|step| v % step != 0) {
            issues.err(k, "tick")
        }
    }
    fn domestic(&self, issues: &mut Issues) {
        if self.asset != "kr-stock" {
            return;
        }
        let b = &self.body;
        let typ = string(&b["order_type"]);
        let venue = string(&b["exchange"]);
        let tif = string(&b["time_in_force"]);
        if !typ.is_empty() && !venue.is_empty() && matches!(self.action, "create" | "replace") {
            let scheduled = self.path.contains("scheduled-orders/");
            let valid = &POLICY[if scheduled {
                "scheduled_tif"
            } else {
                "stock_tif"
            }][venue];
            // @source https://developers.hanaw.com/apis/domestic-stock/orders/create-credit-order
            // @edge 신용 주문의 시간외 유형은 KRX에서만 지원한다.
            let valid = if venue == "NXT" && self.path.contains("/credit-orders/") {
                &POLICY["credit_nxt_tif"]
            } else {
                valid
            };
            if !has(valid, typ) {
                let types: Vec<_> = valid
                    .as_object()
                    .into_iter()
                    .flat_map(|m| m.keys().map(String::as_str))
                    .collect();
                issues.expected("order_type", "exchange_type", &types);
            } else if !contains(&valid[typ], tif)
                && (has(b, "time_in_force") || !has(self.raw, "time_in_force"))
            {
                let options = valid[typ]
                    .as_array()
                    .unwrap()
                    .iter()
                    .map(|v| if v == "" { "생략" } else { string(v) })
                    .collect::<Vec<_>>();
                issues.expected("time_in_force", "tif", &options);
            }
            if !scheduled && self.action == "create" {
                self.clock(issues, venue, typ, tif)
            }
        }
        if self.ctx["instrument"] == "ELW" && self.action != "read" {
            if !typ.is_empty() && typ != "LIMIT" {
                issues.expected("order_type", "elw_type", &["LIMIT"])
            }
            if number(&b["quantity"]).is_ok_and(|q| q % (10 * UNIT) != 0) {
                issues.err("quantity", "elw_lot")
            }
        }
        let credit = string(&b["credit_type"]);
        if !credit.is_empty() {
            let side = string(&POLICY["credit_side"][credit]);
            if has(b, "side") && b["side"] != side {
                issues.expected("side", "credit_side", &[side])
            }
            if credit == "05" && venue == "SOR" {
                issues.err("exchange", "credit_sor")
            }
            if matches!(credit, "01" | "03" | "05") {
                for k in ["loan_date", "loan_id"] {
                    if has(self.raw, k) {
                        issues.err(k, "loan_new")
                    }
                }
            } else if !has(self.raw, "loan_id") && !has(self.raw, "loan_date") {
                issues.err("loan_id", "loan_repay")
            }
        }
        if has(b, "price_offset") && (!has(b, "price_basis") || b["price_basis"] == "NONE") {
            issues.warn("price_offset", "offset_basis")
        }
        if has(self.raw, "min_price") != has(self.raw, "max_price") {
            issues.err(
                if has(self.raw, "min_price") {
                    "max_price"
                } else {
                    "min_price"
                },
                "price_pair",
            )
        }
        if let (Ok(lo), Ok(hi)) = (number(&b["min_price"]), number(&b["max_price"])) {
            if lo > hi {
                issues.err("max_price", "price_range")
            }
        }
        for (k, expected) in [
            ("day_schedule_status", "DAY"),
            ("period_schedule_status", "PERIOD"),
        ] {
            if has(b, k) && b[k] != "ALL" && b["scheduled_order_type"] != expected {
                issues.warn(k, "status_filter")
            }
        }
    }
    fn clock(&self, issues: &mut Issues, venue: &str, typ: &str, tif: &str) {
        let t = string(&self.ctx["as_of_time"]);
        if t.is_empty() {
            return;
        }
        let between = |start: &str, end: &str| t >= start && t < end;
        // @source https://developers.hanaw.com/guides/order-policy
        // @rule 문서에 오류 코드가 명시된 조건에만 TS 코드를 표시한다.
        if venue == "NXT" {
            if between("085000", "090030") {
                issues.err("exchange", "TS1224")
            }
            if between("152000", "153000") {
                issues.err("exchange", "TS1225")
            }
            if typ == "MARKET" && (between("080000", "085000") || between("154000", "200000")) {
                issues.err("order_type", "TS1222")
            }
            if typ == "AFTER_HOURS_CLOSE" && !between("153000", "160000") {
                issues.err("order_type", "TS1243")
            }
            if tif == "GTP" && !between("080000", "085000") {
                issues.err("time_in_force", "TS2709")
            }
            if typ != "AFTER_HOURS_CLOSE" && between("153000", "154000") {
                issues.err("order_type", "clock")
            }
        }
        if venue == "KRX" {
            if typ == "PRE_MARKET" && !between("083000", "084000") {
                issues.err("order_type", "clock")
            } else if typ == "AFTER_HOURS_CLOSE" && !between("154000", "160000") {
                issues.err("order_type", "TS1244")
            } else if typ != "LIMIT" && between("160000", "200000") {
                issues.err("order_type", "TS2715")
            }
        }
        if !between("080000", "200000")
            || (venue == "KRX"
                && (t < "083000" || between("153000", "160000") && typ != "AFTER_HOURS_CLOSE"))
        {
            issues.add("context.as_of_time", "hours_review", &[], true)
        }
    }

    fn dates(&self, issues: &mut Issues) {
        let b = &self.body;
        let as_of = day(string(&self.ctx["as_of_date"]));
        let start = day(string(&b["start_date"]));
        let end = day(string(&b["end_date"]));
        if let (Some(s), Some(e)) = (start, end) {
            if e < s {
                issues.err("end_date", "date_range")
            } else if (e - s).whole_days() + 1 > 30 {
                // 양 끝 날짜를 포함한다. 기존 호출자가 쓰는 오류 코드는 유지한다.
                issues.err("end_date", "month")
            }
        }
        if let Some(e) = end.filter(|_| self.path.ends_with("/trade-summary")) {
            match as_of {
                None => issues.warn("end_date", "date_context"),
                Some(today) if e > today => issues.err("end_date", "future_date"),
                _ => {}
            }
        }
        if let Some(expires) = day(string(&b["expiry_date"])) {
            match as_of {
                None => issues.warn("expiry_date", "date_context"),
                Some(today) if expires < today => issues.err("expiry_date", "expiry"),
                _ => {}
            }
        }
        if let Some(s) = day(string(&b["schedule_start_date"])) {
            let end = day(string(&b["schedule_end_date"]));
            if end.is_some_and(|e| e < s) {
                issues.err("schedule_end_date", "date_range")
            }
            if self.asset == "kr-stock" {
                if end.is_some_and(|e| (e - s).whole_days() + 1 > 30) {
                    issues.err("schedule_end_date", "schedule_days")
                }
                let upcoming = day(string(&self.ctx["next_business_date"]));
                if upcoming
                    .zip(as_of)
                    .is_some_and(|(next, today)| next <= today)
                {
                    issues.issue("context.next_business_date", "next_business")
                }
                if upcoming.is_some_and(|next| s < next) || as_of.is_some_and(|today| s <= today) {
                    issues.err("schedule_start_date", "next_business")
                } else if upcoming.is_none() {
                    issues.warn("schedule_start_date", "calendar")
                }
            }
        }
    }
    fn prior(&self, issues: &mut Issues) {
        // @source https://developers.hanaw.com/apis/order-api-guide
        // @rule 원주문 비교에 필요한 항목이 없으면 확인 대상으로 남긴다.
        if !matches!(self.action, "replace" | "cancel") {
            return;
        }
        let prev = &self.original;
        let mut missing = Vec::new();
        for n in ["order_id", "symbol", "order_date", "order_type", "exchange"] {
            let v = if n == "order_id" {
                self.ident
            } else {
                self.body[n].as_str()
            };
            let Some(value) = v else { continue };
            if !has(prev, n) {
                missing.push(n)
            } else if prev[n] != value {
                if n == "order_id" {
                    issues.issue("url.order_id", "origin_mismatch")
                } else {
                    issues.err(n, "origin_mismatch")
                }
            }
        }
        if self.action == "replace" {
            match number(&prev["filled_quantity"]) {
                Err(_) => missing.push("filled_quantity"),
                Ok(n) if n > 0 => issues.issue("context.original.filled_quantity", "filled"),
                _ => {}
            }
            if self.asset == "kr-derivative" {
                if !has(prev, "time_in_force") {
                    missing.push("time_in_force")
                } else if prev["time_in_force"] != "FAS" {
                    issues.issue("context.original.time_in_force", "fas_only")
                }
            }
        }
        if !self.path.contains("scheduled-orders/") {
            let q = number(&self.body["quantity"]).ok();
            match number(&prev["remaining_quantity"]) {
                Err(_) => missing.push("remaining_quantity"),
                Ok(remain) if remain <= 0 || q.is_some_and(|n| n > remain) => issues.issue(
                    if q.is_some() {
                        "body.quantity"
                    } else {
                        "context.original.remaining_quantity"
                    },
                    "remaining",
                ),
                Ok(remain)
                    if self.asset == "global-derivative"
                        && self.action == "cancel"
                        && q.is_some_and(|n| n != remain) =>
                {
                    issues.err("quantity", "full_remaining")
                }
                _ => {}
            }
        }
        if !missing.is_empty() {
            issues.add("context.original", "origin_missing", &missing, true)
        }
    }
}

fn run(
    index: usize,
    job: &Value,
    context: &Value,
    product: Option<&str>,
    seen: &mut BTreeSet<String>,
    master: Option<&Master>,
) -> Value {
    let mut row =
        json!({"index":index,"url":null,"api":null,"product":null,"signature_required":null});
    let mut issues = Issues {
        source: string(&POLICY["openapi"]),
        errors: vec![],
        warnings: vec![],
    };
    if !has(job, "url")
        || !has(job, "body")
        || job.as_object().is_none_or(|m| {
            m.keys()
                .any(|k| !matches!(k.as_str(), "url" | "body" | "id" | "product"))
        })
    {
        issues.issue("request", "bad_item");
        return issues.finish(row);
    }
    let key = if has(job, "id") {
        ident(&job["id"])
    } else {
        Some(index.to_string())
    };
    if let Some(key) = key {
        if !seen.insert(key) {
            issues.issue("id", "duplicate_id")
        }
    } else {
        issues.issue("id", "invalid_id")
    }
    let Some((path, id, valid)) = resolve(string(&job["url"]), false) else {
        issues.issue("url", "unknown_route");
        return issues.finish(row);
    };
    let api = &CATALOG[path];
    issues.source = string(&api["source"]);
    let expected = api["product"].as_str().or(product);
    let supplied = if has(job, "product") {
        Some(string(&job["product"]))
    } else {
        product
    };
    let permitted = supplied.filter(|s| PRODUCTS.contains(s));
    if supplied != permitted
        || expected.zip(supplied).is_some_and(|(e, s)| s != e)
        || product.is_some() && product != expected
    {
        if let Some(code) = expected {
            issues.add("product", "product", &[code], false)
        } else {
            issues.add("product", "product", &PRODUCTS, false)
        }
    }
    row["url"] = json!(path);
    row["api"] = api["title"].clone();
    row["product"] = json!(expected.or(permitted));
    row["signature_required"] = json!(api["action"] != "read");
    if !valid {
        issues.issue("url.order_id", "order_id")
    }
    let mut check = Check {
        path,
        ident: id,
        api,
        asset: string(&api["asset"]),
        action: string(&api["action"]),
        raw: &job["body"],
        body: json!({}),
        ctx: json!({}),
        original: json!({}),
    };
    check.extra(context, &mut issues);
    if !known(check.raw) {
        issues.issue(
            "body",
            if check.raw.is_object() {
                "unknown"
            } else {
                "object"
            },
        );
        return issues.finish(row);
    }
    check.fields(&mut issues);
    if check.asset == "kr-stock" {
        check.stock_pricing(master, &mut issues, &mut row);
    }
    check.accounts(&mut issues);
    check.prices(&mut issues);
    check.domestic(&mut issues);
    check.dates(&mut issues);
    for k in ["cancel_type", "replace_type"] {
        if has(&check.body, k) {
            check.require_only(
                &mut issues,
                "quantity",
                check.body[k] == "PARTIAL",
                "partial",
                "all",
            )
        }
    }
    check.prior(&mut issues);
    issues.finish(row)
}

pub fn validate(jobs: &[Value], contexts: &[Value], product: Option<&str>, strict: bool) -> Value {
    validate_with_master(jobs, contexts, product, strict, stock_master(jobs).as_ref())
}
pub fn validate_with_master(
    jobs: &[Value],
    contexts: &[Value],
    product: Option<&str>,
    strict: bool,
    master: Option<&Master>,
) -> Value {
    let mut seen = BTreeSet::new();
    let rows = jobs
        .iter()
        .zip(contexts)
        .enumerate()
        .map(|(i, (j, c))| run(i, j, c, product, &mut seen, master))
        .collect::<Vec<_>>();
    let invalid = rows.iter().filter(|v| v["status"] == "invalid").count();
    let review = rows.iter().filter(|v| v["status"] == "review").count();
    json!({"ok":invalid==0 && (!strict || review==0),"sent":false,"count":rows.len(),"invalid":invalid,"review":review,"results":rows})
}
