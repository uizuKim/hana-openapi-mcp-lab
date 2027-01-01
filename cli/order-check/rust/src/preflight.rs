//! Match the order to the session, quote, and available buying or selling capacity.
use crate::input::{day, number, string, valid_time, Options, Result, MESSAGES, POLICY, UNIT};
use crate::market_session::{market, strings, RULE};
use crate::read_only::{
    local_symbols, numeric, snapshot, stock_master, stock_type, text, Master, Query, Reader,
};
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::time::Instant;
use time::{
    macros::{format_description, offset},
    Date, OffsetDateTime,
};

const EXTRA: [&str; 6] = [
    "trading_day",
    "market_code",
    "quote_exchange",
    "quote_symbol",
    "position_effect",
    "session_group",
];
fn now() -> Result<(Date, String)> {
    let local = OffsetDateTime::now_utc().to_offset(offset!(+9));
    let clock = local
        .format(format_description!("[hour][minute][second]"))
        .map_err(|_| "clock_mismatch")?;
    Ok((local.date(), clock))
}
fn has(o: &Value, k: &str) -> bool {
    o.get(k).is_some()
}
fn includes(list: &Value, s: &str) -> bool {
    strings(list).any(|x| x == s)
}
fn valid_meta(a: &str, route: &str, b: &Value, c: &Value) -> bool {
    if a == "OS" {
        let sym = string(&b["symbol"]).as_bytes();
        if sym.len() > 12
            || !sym.first().is_some_and(u8::is_ascii_alphanumeric)
            || !sym
                .iter()
                .all(|v| v.is_ascii_alphanumeric() || b"./_-".contains(v))
        {
            return false;
        }
    }
    for key in EXTRA {
        if !has(c, key) {
            continue;
        }
        let v = string(&c[key]);
        let valid = match (a, key) {
            (_, "trading_day") => c[key].is_boolean(),
            ("OS", "market_code") => includes(&RULE["quotes"][string(&b["market"])], v),
            ("KD", "position_effect") => matches!(v, "OPEN" | "CLOSE"),
            ("KD", "quote_exchange") => {
                let night = route.contains("/night-orders/");
                let mapped = string(
                    &RULE[if night {
                        "night_quote"
                    } else {
                        "derivative_quote"
                    }][string(&c["instrument"])],
                );
                includes(&RULE["derivative_exchanges"], v)
                    && v.starts_with("NIGHT_") == night
                    && (mapped.is_empty() || mapped == v)
            }
            ("OD", "session_group") => RULE["foreign_hours"][v].is_array(),
            ("OD", "quote_symbol") => {
                !v.is_empty() && v.len() <= 20 && v.bytes().all(|x| x.is_ascii_alphanumeric())
            }
            _ => false,
        };
        if !valid {
            return false;
        }
    }
    true
}
fn future(sym: &str) -> bool {
    let s = sym.as_bytes();
    let n = s.len();
    n >= 4
        && s[..n - 3].iter().all(u8::is_ascii_alphanumeric)
        && b"FGHJKMNQUVXZ".contains(&s[n - 3])
        && s[n - 2..].iter().all(u8::is_ascii_digit)
}

type Reads = Vec<(&'static str, Query)>;
fn plans(a: &str, route: &str, b: &Value, c: &Value, short: &str, alerts: bool) -> Reads {
    // @rule 신규 주문의 필드를 조회 요청으로 통째로 넘기지 않는다.
    let base = route.split('/').take(4).collect::<Vec<_>>().join("/");
    let sym = string(&b["symbol"]);
    let typ = string(&b["order_type"]);
    let buy = b["side"] == "BUY";
    let side = if buy { "buyable" } else { "sellable" };
    let mut reads = vec![];
    let mut add =
        |kind, name: &str, body: Value| reads.push((kind, (format!("{base}/{name}"), body)));
    let mut cp = json!({"symbol":sym,"order_type":typ});
    if typ == "LIMIT" {
        cp["price"] = b["price"].clone();
    }
    match a {
        "KS" => {
            let venue = &b["exchange"];
            if !short.is_empty() {
                // @source https://developers.hanaw.com/apis/domestic-stock/quotes/get-quote-full
                // @rule ETF의 상세 시세만 KRX로 조회하고 주문과 나머지 조회의 거래소는 유지한다.
                let quote_venue = if c["instrument"] == "ETF" {
                    "KRX"
                } else {
                    string(venue)
                };
                add(
                    "quote",
                    "quotes/full",
                    json!({"symbol":short,"exchange":quote_venue}),
                );
                add(
                    "halts",
                    "symbols/market-designations",
                    json!({"exchange":venue,"reason":"28","market":"ALL","industry_code":"999"}),
                );
            }
            if route.contains("/credit-orders/") {
                if matches!(string(&b["credit_type"]), "01" | "03")
                    && buy
                    && matches!(typ, "LIMIT" | "MARKET")
                {
                    add("capacity", "credit-buyable", cp);
                }
            } else if typ != "AFTER_HOURS_CLOSE" || venue != "NXT" {
                add("capacity", side, cp);
                if buy {
                    add("cash", "balance", json!({"exchange":venue}));
                }
            }
            if !short.is_empty() && alerts {
                for entry in RULE["designations"].as_array().unwrap() {
                    add(
                        string(&entry[0]),
                        "symbols/market-designations",
                        json!({"exchange":venue,"reason":entry[1],"market":"ALL","industry_code":"999"}),
                    );
                }
            }
        }
        "OS" => {
            let venue = string(&b["market"]);
            let code = c.get("market_code").unwrap_or(&RULE["quotes"][venue][0]);
            add("quote", "quotes", json!({"symbol":sym,"market_code":code}));
            let mut p = json!({"symbol":sym,"market":venue});
            if buy {
                p["price"] = b["price"].clone();
            }
            add("capacity", side, p);
        }
        "KD" => {
            let night = route.contains("/night-orders/");
            let fallback = &RULE[if night {
                "night_quote"
            } else {
                "derivative_quote"
            }][string(&c["instrument"])];
            let exchange = c.get("quote_exchange").unwrap_or(fallback);
            if exchange.is_string() && !short.is_empty() {
                add(
                    "quote",
                    "quotes/full",
                    json!({"symbol":short,"exchange":exchange}),
                );
            }
            // @source https://developers.hanaw.com/apis/domestic-derivatives/accounts/get-buyable-with-fee
            // @edge 수수료포함 조회는 지정가만 계산한다. 주간 한도를 야간에 적용하지 않는다.
            if !night {
                add(
                    "capacity",
                    &format!("{side}{}", if typ == "LIMIT" { "-with-fee" } else { "" }),
                    cp,
                );
                add("cash", "balance", json!({}));
            }
        }
        _ => {
            if !short.is_empty() {
                add(
                    "quote",
                    "quotes",
                    json!({"symbol":short,"exchange":"FUTURES"}),
                );
            }
            if typ == "LIMIT" && b["close_method"] != "DESIGNATED" && future(sym) {
                add("capacity", side, json!({"symbol":sym,"price":b["price"]}));
            }
        }
    }
    reads
}

fn add(row: &mut Value, field: &str, code: &str, url: &str, hard: bool) {
    let business = matches!(code, "XB2167" | "XB2162" | "TS0520" | "TS1023");
    let src = if matches!(code, "symbol_mapping" | "venue_mismatch") {
        string(&RULE["sources"]["master"])
    } else if business {
        "https://developers.hanaw.com/apis/error-handling"
    } else if url.is_empty() {
        string(&POLICY["policy"])
    } else {
        string(&RULE["reads"][url]["source"])
    };
    let entry = json!({"field":field,"code":code,"message":MESSAGES[code],"source":src});
    let list = row[if hard || business {
        "errors"
    } else {
        "warnings"
    }]
    .as_array_mut()
    .unwrap();
    if !list.contains(&entry) {
        list.push(entry)
    }
}
fn session_error(x: &Value) -> bool {
    let code = string(&x["code"]);
    code.starts_with("TS") || matches!(code, "clock" | "night_hours")
}
struct Order<'a> {
    a: &'a str,
    b: &'a Value,
    c: &'a Value,
    route: String,
    d: Date,
    t: &'a str,
}
impl Order<'_> {
    fn session(&self, row: &mut Value, last: Option<Date>) {
        let (m, issue) = market(self.a, &self.route, self.b, self.c, self.d, self.t, last);
        row["preflight"]["market"] = m;
        if let Some(code) = issue {
            if !row["errors"].as_array().unwrap().iter().any(session_error) {
                let field = match code {
                    "session_condition" => "body.time_in_force",
                    "session_type" => "body.order_type",
                    _ => "market.session",
                };
                add(row, field, code, "", code != "session_review");
            }
        }
        if self.a == "KD" && self.b["order_type"] == "MARKET" {
            add(row, "body.order_type", "unsupported_tick", "", false)
        }
    }
    fn limits(&self, row: &mut Value, q: &Value, url: &str, dynamic: bool) {
        let p = if dynamic { "dynamic_" } else { "" };
        let lo = numeric(&q[format!("{p}lower_limit_price")]);
        let hi = numeric(&q[format!("{p}upper_limit_price")]);
        match (lo, hi) {
            (Some(l), Some(h)) if l > 0 && h > l => {
                row["preflight"]["instrument"][format!("{p}limits")] = json!([text(l), text(h)]);
                if number(&self.b["price"]).is_ok_and(|v| v < l || v > h) {
                    add(
                        row,
                        "body.price",
                        if dynamic {
                            "outside_dynamic_limits"
                        } else {
                            "outside_limits"
                        },
                        url,
                        true,
                    )
                }
            }
            _ => add(
                row,
                &format!("quote.{p}limits"),
                "limit_unavailable",
                url,
                false,
            ),
        }
    }
    fn quote(&self, row: &mut Value, req: &Query, data: &Value, t: &str) {
        let (url, body) = req;
        let q = &data["quote"];
        if q.as_object().is_none_or(|x| x.is_empty()) {
            add(row, "quote", "api_rejected", url, false);
            return;
        }
        match self.a {
            "KS" => {
                // @source https://developers.hanaw.com/apis/domestic-stock/quotes/get-quote-full
                // @field quote.listing_status_name (string)
                // @official 종목 상태명. 이 종목의 상장 상태를 나타내는 이름입니다.
                if q["symbol"] != body["symbol"] {
                    add(row, "quote.symbol", "quote_mismatch", url, false);
                    return;
                }
                let stamp = string(&q["time"]);
                if day(string(&q["date"])) != Some(self.d) || !valid_time(stamp) || stamp > t {
                    add(row, "quote.date", "quote_day", url, false);
                    return;
                }
                let status = string(&q["listing_status_name"]).replace(' ', "");
                let group = |name: &str| includes(&RULE[name], &status);
                if [
                    "halt_status",
                    "normal_status",
                    "corporate_actions",
                    "watch_status",
                ]
                .into_iter()
                .any(group)
                {
                    row["preflight"]["instrument"]["listing_status_name"] = json!(status);
                }
                let listing = if group("halt_status") {
                    add(row, "quote.listing_status_name", "halted", url, true);
                    "halted"
                } else if group("corporate_actions") {
                    "corporate_action"
                } else if group("normal_status") {
                    "normal"
                } else {
                    add(
                        row,
                        "quote.listing_status_name",
                        "status_review",
                        url,
                        false,
                    );
                    "review"
                };
                row["preflight"]["instrument"]["listing"] = json!(listing);
                self.limits(row, q, url, false);
            }
            "KD" => {
                match day(string(&q["last_trading_date"])) {
                    None => add(row, "quote.last_trading_date", "status_review", url, false),
                    // @rule 최종거래일 저녁에 접수하는 야간 주문은 다음 거래일에 속한다.
                    Some(last)
                        if self.d > last
                            || (self.d == last
                                && self.route.contains("/night-orders/")
                                && t >= "175000") =>
                    {
                        add(row, "quote.last_trading_date", "last_trade", url, true)
                    }
                    Some(last) => {
                        row["preflight"]["instrument"]["last_trading_date"] =
                            q["last_trading_date"].clone();
                        self.session(row, Some(last));
                    }
                }
                self.limits(row, q, url, false);
                self.limits(row, q, url, true);
            }
            _ => {
                add(row, "quote", "quote_scope", url, false);
                if self.a == "OS" {
                    if q["currency"] != RULE["currencies"][string(&self.b["market"])] {
                        add(row, "quote.currency", "quote_mismatch", url, false);
                        return;
                    }
                    let code = string(&q["session"]);
                    if code == "4" {
                        add(row, "quote.session", "session_closed", url, true)
                    } else if !matches!(code, "0" | "1" | "2" | "3")
                        || row["preflight"]["market"]["quote_session"] != code
                    {
                        add(row, "quote.session", "session_conflict", url, false)
                    }
                    if let Some(step) = numeric(&q["trading_unit"]).filter(|n| *n > 0) {
                        if number(&self.b["quantity"]).unwrap() % step != 0 {
                            add(row, "body.quantity", "lot_size", url, true)
                        } else {
                            row["preflight"]["instrument"]["trading_unit"] = json!(text(step));
                        }
                    } else {
                        add(row, "quote.trading_unit", "status_review", url, false)
                    }
                }
            }
        }
    }
}

// @source https://developers.hanaw.com/apis/domestic-stock/screening/get-symbol-market-designations
// @field reason (string)
// @official 28: 거래정지, 29: 정리매매
fn designations(
    row: &mut Value,
    kind: &str,
    req: &Query,
    short: &str,
    d: Date,
    reader: &mut Reader,
) -> Result<()> {
    let halt = kind == "halts";
    let url = req.0.as_str();
    let mut query = req.clone();
    let mut visited = BTreeSet::new();
    for _ in 0..RULE["max_pages"].as_u64().unwrap() {
        reader.fetch([&query])?;
        let data = match reader.get(&query) {
            Ok(v) => v,
            Err(e) => {
                add(row, kind, e, url, false);
                return Ok(());
            }
        };
        let Some(items) = data["symbols"].as_array() else {
            break;
        };
        if items.iter().any(|entry| {
            let s = string(&entry["symbol"]);
            s.len() != 6
                || !s
                    .bytes()
                    .all(|x| x.is_ascii_digit() || x.is_ascii_uppercase())
        }) {
            break;
        }
        for item in items {
            if item["symbol"] != short {
                continue;
            }
            let start = day(string(&item["designation_date"]));
            let release = &item["designation_release_date"];
            let end = day(string(release));
            if start.is_some_and(|x| x > d) || end.is_some_and(|x| x < d) {
                continue;
            }
            let invalid_date = |v: &Value| !v.is_null() && v != "" && v != "00000000";
            if end == Some(d)
                || (end.is_none() && invalid_date(release))
                || (start.is_none() && invalid_date(&item["designation_date"]))
            {
                if halt {
                    row["preflight"]["instrument"]["trading_halt"] = json!("review");
                }
                add(row, kind, "status_review", url, false);
                return Ok(());
            }
            if !halt {
                let spec = RULE["designations"]
                    .as_array()
                    .unwrap()
                    .iter()
                    .find(|v| v[0] == kind)
                    .unwrap();
                let list = &mut row["preflight"]["instrument"]["designations"];
                if list.is_null() {
                    *list = json!([]);
                }
                list.as_array_mut().unwrap().push(spec[2].clone());
                add(row, kind, "market_designation", url, false);
                return Ok(());
            }
            row["preflight"]["instrument"]["trading_halt"] = json!("halted");
            add(row, "halts", "halted", url, true);
            return Ok(());
        }
        if data["next_cursor"].is_null() || data["next_cursor"] == "" {
            if halt {
                row["preflight"]["instrument"]["trading_halt"] = json!("not_listed");
            }
            return Ok(());
        }
        let cursor = string(&data["next_cursor"]);
        if cursor.is_empty()
            || cursor.len() > 512
            || !cursor.bytes().all(|x| (32..127).contains(&x))
            || !visited.insert(cursor.to_owned())
        {
            break;
        }
        query.1["cursor"] = json!(cursor);
    }
    add(row, kind, "halt_incomplete", url, false);
    Ok(())
}

// @rule 주식만 단가와 수량을 곱한다. 정수부 16자리와 소수부 18자리를 분리해 오버플로와 반올림을 피한다.
#[derive(Clone, Copy, Default, PartialEq, Eq, PartialOrd, Ord)]
struct Amount(i128, i128);
impl Amount {
    fn product(a: i128, b: i128) -> Self {
        let (i, x) = (a / UNIT, a % UNIT);
        let (j, y) = (b / UNIT, b % UNIT);
        let cross = i * y + j * x;
        let frac = cross % UNIT * UNIT + x * y;
        let scale = UNIT * UNIT;
        Self(i * j + cross / UNIT + frac / scale, frac % scale)
    }
    fn scaled(n: i128) -> Self {
        Self(n / UNIT, n % UNIT * UNIT)
    }
    fn over(self, n: i128) -> bool {
        self > Self::scaled(n)
    }
    fn plus(self, rhs: Self) -> Self {
        let frac = self.1 + rhs.1;
        Self(self.0 + rhs.0 + frac / (UNIT * UNIT), frac % (UNIT * UNIT))
    }
    fn remaining(self, rhs: Self) -> Self {
        if self < rhs {
            return Self::default();
        }
        let frac = self.1 - rhs.1;
        Self(
            self.0 - rhs.0 + frac.div_euclid(UNIT * UNIT),
            frac.rem_euclid(UNIT * UNIT),
        )
    }
    fn display(self) -> String {
        format!("{}.{:036}", self.0, self.1)
            .trim_end_matches('0')
            .trim_end_matches('.')
            .to_string()
    }
}
impl Order<'_> {
    fn funds(&self, row: &mut Value, kind: &str, url: &str, data: &Value, show: bool) {
        let a = self.a;
        let buy = self.b["side"] == "BUY";
        let qty = number(&self.b["quantity"]).unwrap();
        let cost = if buy && matches!(a, "KS" | "OS") {
            number(&self.b["price"])
                .ok()
                .map(|p| Amount::product(qty, p))
        } else {
            None
        };
        let key = if kind == "cash" {
            "balance"
        } else if url.ends_with("credit-buyable") {
            "credit_buyable"
        } else if buy {
            "buyable"
        } else {
            "sellable"
        };
        let r = &data[key];
        if !r.is_object() {
            add(row, kind, "capacity_unavailable", url, false);
            return;
        }
        let read = |row: &mut Value, name: &str| {
            let n = numeric(&r[name])
                .filter(|&x| x >= 0 && (!name.contains("quantity") || a == "OS" || x % UNIT == 0));
            if let Some(v) = n {
                if show {
                    row["preflight"]["capacity"][name] = json!(text(v));
                }
            } else {
                add(
                    row,
                    &format!("{key}.{name}"),
                    "capacity_unavailable",
                    url,
                    false,
                )
            }
            n
        };
        if kind == "cash" {
            let n = read(
                row,
                if a == "KS" {
                    "orderable_amount"
                } else {
                    "orderable_total_amount"
                },
            );
            if cost.zip(n).is_some_and(|(v, n)| v.over(n)) {
                add(row, "balance.orderable_amount", "account_cash", url, false)
            }
            return;
        }
        row["preflight"]["capacity"]["basis"] = json!(key);
        let maximum = if a == "KD" {
            let opened = read(row, "open_quantity");
            let closed = read(row, "close_quantity");
            let effect = string(&self.c["position_effect"]);
            if effect.is_empty() {
                add(
                    row,
                    "context.position_effect",
                    "position_effect",
                    url,
                    false,
                );
                return;
            }
            row["preflight"]["capacity"]["basis"] = json!(effect);
            if effect == "OPEN" {
                opened
            } else {
                closed
            }
        } else {
            read(row, "quantity")
        };
        if maximum.is_some_and(|n| qty > n) {
            add(row, "body.quantity", "quantity_exceeded", url, true)
        }
        if !buy || !matches!(a, "KS" | "OS") {
            return;
        }
        row["preflight"]["capacity"]["currency"] = if a == "KS" {
            json!("KRW")
        } else {
            RULE["currencies"][string(&self.b["market"])].clone()
        };
        if let Some(v) = cost.filter(|_| show) {
            row["preflight"]["capacity"]["order_amount"] = json!(v.display());
        }
        if key == "credit_buyable" || a == "OS" {
            let amount = read(row, "amount");
            if cost.zip(amount).is_some_and(|(v, n)| v.over(n)) {
                add(row, "body.price", "amount_exceeded", url, true)
            }
        }
        if a == "KS" {
            // @source https://developers.hanaw.com/apis/domestic-stock/accounts/get-buyable
            // @field buyable.min_amount (number)
            // @official 최소 주문가능금액(원). 결제일에 미수가 생기지 않는 범위에서 주문할 수 있는 금액입니다.
            let minimum = read(row, "min_amount");
            let safe = read(row, "min_quantity");
            if cost.zip(minimum).is_some_and(|(v, n)| v.over(n)) || safe.is_some_and(|n| qty > n) {
                add(
                    row,
                    &format!("{key}.min_amount"),
                    "settlement_risk",
                    url,
                    false,
                )
            }
        }
    }
}

type Pool = (String, String);
type BuyQuote = (Pool, String, String, i128);

#[derive(Default)]
struct Batch {
    spent: BTreeMap<Pool, Amount>,
    quantities: BTreeMap<BuyQuote, i128>,
    cash_limit: Option<i128>,
    uncertain: bool,
    sells: BTreeSet<(String, String, String)>,
}
impl Batch {
    fn apply(
        &mut self,
        row: &mut Value,
        order: &Order<'_>,
        reads: &Reads,
        reader: &Reader,
        show: bool,
    ) -> Result<()> {
        let Some((_, req)) = reads.iter().find(|(k, _)| *k == "capacity") else {
            return Ok(());
        };
        if !row["errors"].as_array().unwrap().is_empty() {
            return Ok(());
        }
        let (asset, body, url) = (order.a, order.b, req.0.as_str());
        if !matches!(asset, "KS" | "OS") {
            // @edge 파생상품은 계약 승수와 증거금을 주식 주문금액으로 환산하지 않는다.
            add(row, "capacity", "batch_review", url, false);
            return Ok(());
        }
        let venue = string(&body["market"]).to_owned();
        let symbol = string(&body["symbol"]).to_owned();
        if body["side"] != "BUY" {
            // @edge 매도대금은 가용 현금에 더하지 않는다. 같은 종목의 중복 매도는 별도 확인한다.
            if !self.sells.insert((asset.to_owned(), venue, symbol)) {
                add(row, "capacity", "batch_review", url, false);
            }
            return Ok(());
        }
        row["preflight"]["capacity"]["batch"] = json!({"status":"skipped"});
        if !row["warnings"].as_array().unwrap().is_empty() {
            return Ok(());
        }
        let info = &row["preflight"]["capacity"];
        let key = string(&info["basis"]).to_owned();
        let pool = (string(&info["currency"]).to_owned(), key.clone());
        // @edge 시장가의 체결가와 통합증거금의 환산액은 확정할 수 없다.
        if body["order_type"] != "LIMIT"
            || self.uncertain
            || (!self.spent.is_empty() && !self.spent.contains_key(&pool))
        {
            if body["order_type"] != "LIMIT" {
                self.uncertain = true;
            }
            row["preflight"]["capacity"]["batch"]["status"] = json!("unavailable");
            add(row, "capacity", "batch_review", url, false);
            return Ok(());
        }
        let limit = &reader.get(req)?[&key];
        let (source, amount) = if let Some((_, cash)) = reads.iter().find(|(k, _)| *k == "cash") {
            // @source https://developers.hanaw.com/apis/domestic-stock/accounts/get-balance
            // @field balance.orderable_amount (number)
            // @official 주문가능금액(원). 주문에 사용할 수 있는 현금 금액입니다.
            // @rule 동일 계좌의 KRX·NXT·SOR 주문은 현금을 공유한다. 거래소별로 한도를 재설정하지 않는다.
            let raw = numeric(&reader.get(cash)?["balance"]["orderable_amount"])
                .ok_or("capacity_unavailable")?;
            let amount = self.cash_limit.map_or(raw, |last| last.min(raw));
            self.cash_limit = Some(amount);
            (cash.0.as_str(), amount)
        } else {
            (
                url,
                numeric(&limit["amount"]).ok_or("capacity_unavailable")?,
            )
        };
        // @rule 개별 응답으로 검증한 금액만 사용한다. 출력 마스킹과 계산은 독립적이다.
        let spent = self.spent.get(&pool).copied().unwrap_or_default();
        let before = Amount::scaled(amount).remaining(spent);
        let (price, qty) = (number(&body["price"])?, number(&body["quantity"])?);
        let cost = Amount::product(price, qty);
        let quote = (pool.clone(), venue, symbol, price);
        let used = self.quantities.get(&quote).copied().unwrap_or_default() + qty;
        let mut reserved = Amount::default();
        let status = if cost > before {
            add(row, "capacity.batch", "batch_cash_exceeded", source, true);
            "insufficient"
        } else if used > numeric(&limit["quantity"]).ok_or("capacity_unavailable")? {
            add(row, "capacity.batch", "batch_quantity_exceeded", url, true);
            "insufficient"
        } else if asset == "KS"
            && (used > numeric(&limit["min_quantity"]).ok_or("capacity_unavailable")?
                || Amount::product(used, price)
                    .over(numeric(&limit["min_amount"]).ok_or("capacity_unavailable")?))
        {
            add(
                row,
                &format!("{key}.min_amount"),
                "settlement_risk",
                url,
                false,
            );
            "skipped"
        } else {
            reserved = cost;
            self.spent.insert(pool, spent.plus(cost));
            self.quantities.insert(quote, used);
            "reserved"
        };
        let result = &mut row["preflight"]["capacity"]["batch"];
        result["status"] = json!(status);
        if show {
            result["before"] = json!(before.display());
            result["reserved"] = json!(reserved.display());
            result["after"] = json!(before.remaining(reserved).display());
            if cost > before {
                result["shortfall"] = json!(cost.remaining(before).display());
            }
        }
        Ok(())
    }
}

pub fn run(jobs: &[Value], contexts: &[Value], opts: &Options) -> Result<Value> {
    let live = opts.contains_key("live");
    let start = Instant::now();
    let (d, t, bank, master) = if live {
        let (d, t) = now()?;
        (d, t, None, Master::new())
    } else {
        let (d, t, data, symbols) = snapshot(&opts["snapshot"])?;
        (d, t, Some(data), symbols)
    };
    let date_text = d
        .format(format_description!("[year][month][day]"))
        .map_err(|_| "clock_mismatch")?;
    let mut reader = Reader::new(
        opts.get("profile").map_or("default", String::as_str),
        bank,
        start,
    );
    let mut times = BTreeSet::new();
    let mut base = contexts.to_vec();
    for (i, context) in base.iter_mut().enumerate() {
        if let Some(c) = context.as_object_mut() {
            for key in EXTRA {
                c.remove(key);
            }
            if (live && (c.contains_key("as_of_date") || c.contains_key("as_of_time")))
                || c.get("as_of_date").is_some_and(|x| x != &date_text)
                || c.get("as_of_time").is_some_and(|x| x != &t)
            {
                times.insert(i);
            }
            c.insert("as_of_date".to_owned(), json!(date_text));
            c.insert("as_of_time".to_owned(), json!(t));
        }
    }
    let master = if live {
        stock_master(jobs)
    } else {
        Some(master)
    };
    let mut result = crate::check::validate_with_master(
        jobs,
        &base,
        opts.get("product").map(String::as_str),
        true,
        master.as_ref(),
    );
    let mut master = master.unwrap_or_default();
    let mut resolved = contexts.to_vec();
    for (job, ctx) in jobs.iter().zip(&mut resolved) {
        if ctx.is_object() && !has(ctx, "instrument") {
            if let Some(kind) = stock_type(&master, string(&job["body"]["symbol"])) {
                if crate::input::resolve(string(&job["url"]), false)
                    .is_some_and(|(path, _, _)| RULE["orders"][path] == "KS")
                {
                    ctx["instrument"] = json!(kind);
                }
            }
        }
    }
    let rows = result["results"].as_array_mut().unwrap();
    let mut eligible = vec![];
    for (i, row) in rows.iter_mut().enumerate() {
        row["preflight"] = json!({"market":{},"instrument":{},"capacity":{}});
        if times.contains(&i) {
            add(row, "context", "clock_mismatch", "", true);
            continue;
        }
        let route = string(&row["url"]).to_owned();
        let a = string(&RULE["orders"][&route]);
        if a.is_empty() {
            if !route.is_empty() {
                add(row, "url", "unsupported_order", "", false)
            }
            continue;
        }
        if row["errors"]
            .as_array()
            .unwrap()
            .iter()
            .any(|x| !session_error(x))
        {
            continue;
        }
        let b = &jobs[i]["body"];
        let c = &resolved[i];
        if !valid_meta(a, &route, b, c) {
            add(row, "context", "preflight_context", "", true);
            continue;
        }
        // Retain context errors but skip reads for an unavailable symbol cache.
        if row["warnings"]
            .as_array()
            .unwrap()
            .iter()
            .any(|w| w["code"] == "cache_unavailable")
        {
            continue;
        }
        let order = Order {
            a,
            route,
            b,
            c,
            d,
            t: &t,
        };
        order.session(row, None);
        if c["account_role"] == "AGENT"
            || c["wrap"] == true
            || b.as_object()
                .unwrap()
                .keys()
                .any(|k| k.starts_with("account_") || k.starts_with("wrap_"))
        {
            add(row, "context.account_role", "account_scope", "", false);
            continue;
        }
        eligible.push((i, order));
    }
    if live {
        master.extend(local_symbols(
            eligible
                .iter()
                .filter(|(_, o)| !matches!(o.a, "KS" | "OS"))
                .map(|(_, o)| string(&o.b["symbol"])),
        ));
    }
    let mut entries = vec![];
    for (i, order) in eligible {
        let row = &mut rows[i];
        let (a, b, c) = (order.a, order.b, order.c);
        let mut short = "";
        if let Some(symbol) = master.get(&(a.to_owned(), string(&b["symbol"]).to_owned())) {
            short = string(&symbol["quote_symbol"]);
            let venue = string(&b["exchange"]);
            if a == "KS" && venue != "SOR" && !includes(&symbol["venues"], venue) {
                add(row, "body.exchange", "venue_mismatch", "", true);
                continue;
            }
            if (a == "OD" && c.get("quote_symbol").is_some_and(|q| q != short))
                || (a == "KD"
                    && ["instrument", "quote_exchange"].iter().any(|k| {
                        has(c, k)
                            && string(&c[*k]).ends_with("_OPTION")
                                != (symbol["asset"] == "kr-option")
                    }))
                || (a == "KS"
                    && has(c, "instrument")
                    && (c["instrument"] == "ETF") != (symbol["asset"] == "kr-etf"))
            {
                add(row, "context", "preflight_context", "", true);
                continue;
            }
            if a == "KS"
                && venue == "SOR"
                && ["KRX", "NXT"]
                    .iter()
                    .any(|v| !includes(&symbol["venues"], v))
            {
                add(row, "body.exchange", "venue_mismatch", "", false);
            }
        }
        let reads = plans(
            a,
            &order.route,
            b,
            c,
            short,
            opts.contains_key("market-alerts"),
        );
        if let Some((_, q)) = reads.iter().find(|(k, _)| *k == "quote") {
            row["preflight"]["instrument"]["quote_symbol"] = q.1["symbol"].clone();
        }
        entries.push((i, order, reads));
    }
    reader.fetch(
        entries
            .iter()
            .flat_map(|(_, _, rs)| rs.iter().map(|(_, q)| q)),
    )?;
    for (i, order, reads) in &entries {
        let row = &mut rows[*i];
        if !reads.iter().any(|(k, _)| *k == "quote") {
            add(row, "body.symbol", "symbol_mapping", "", false)
        }
        if !reads.iter().any(|(k, _)| *k == "capacity") {
            add(row, "capacity", "capacity_scope", "", false)
        }
        for &(kind, ref q) in reads {
            if q.0.ends_with("/symbols/market-designations") {
                let short = string(&row["preflight"]["instrument"]["quote_symbol"]).to_owned();
                designations(row, kind, q, &short, d, &mut reader)?;
                continue;
            }
            match reader.get(q) {
                Err(e) => add(row, kind, e, &q.0, false),
                Ok(data) if kind == "quote" => {
                    let current = if live { now()?.1 } else { t.clone() };
                    order.quote(row, q, data, &current);
                }
                Ok(data) => order.funds(row, kind, &q.0, data, opts.contains_key("show-limits")),
            }
        }
    }
    let (end_date, end_time) = if live { now()? } else { (d, t.clone()) };
    let mut batch = Batch::default();
    for (i, o, reads) in &entries {
        let row = &mut rows[*i];
        let last = day(string(&row["preflight"]["instrument"]["last_trading_date"]));
        if live
            && (end_date != d
                || start.elapsed().as_secs_f64() > 60.0
                || market(o.a, &o.route, o.b, o.c, d, &t, last)
                    != market(o.a, &o.route, o.b, o.c, end_date, &end_time, last))
        {
            add(row, "market.session", "observation_expired", "", false)
        }
        if jobs.len() > 1 {
            batch.apply(row, o, reads, &reader, opts.contains_key("show-limits"))?;
        }
    }
    let (mut invalid, mut review) = (0, 0);
    for row in &mut *rows {
        for name in ["errors", "warnings"] {
            row[name].as_array_mut().unwrap().sort_by(|a, b| {
                (string(&a["field"]), string(&a["code"]))
                    .cmp(&(string(&b["field"]), string(&b["code"])))
            });
        }
        let ok = row["errors"].as_array().unwrap().is_empty();
        row["ok"] = json!(ok && row["warnings"].as_array().unwrap().is_empty());
        row["status"] = if !ok {
            invalid += 1;
            json!("invalid")
        } else if !row["warnings"].as_array().unwrap().is_empty() {
            review += 1;
            json!("review")
        } else {
            json!("pass")
        };
    }
    result["invalid"] = json!(invalid);
    result["review"] = json!(review);
    result["ok"] = json!(review + invalid == 0);
    result["mode"] = json!(if live { "live" } else { "snapshot" });
    result["as_of_date"] = json!(date_text);
    result["as_of_time"] = json!(t);
    result["timezone"] = json!("Asia/Seoul");
    result["lookup_count"] = json!(reader.count);
    result["market_alerts"] = json!(opts.contains_key("market-alerts"));
    Ok(result)
}

pub fn clock(t: &str) -> String {
    if &t[4..] == "00" {
        format!("{}:{}", &t[..2], &t[2..4])
    } else {
        format!("{}:{}:{}", &t[..2], &t[2..4], &t[4..])
    }
}
fn comma(n: &str) -> String {
    let (left, right) = n.split_at(n.find('.').unwrap_or(n.len()));
    let mut out = String::new();
    for (i, c) in left.chars().enumerate() {
        if i > 0 && (left.len() - i).is_multiple_of(3) {
            out.push(',');
        }
        out.push(c);
    }
    out.push_str(right);
    out
}
pub fn lines(info: &Value) -> Vec<String> {
    let m = &info["market"];
    let q = &info["instrument"];
    let cap = &info["capacity"];
    let mut lines = vec![];
    if let Some(intervals) = m["intervals"].as_array() {
        let parts = strings(&m["sessions"])
            .zip(intervals)
            .map(|(s, v)| format!("{s} {}~{}", clock(string(&v[0])), clock(string(&v[1]))))
            .collect::<Vec<_>>();
        lines.push(format!(
            "장 운영 · {}",
            if parts.is_empty() {
                "현재 확인된 거래 구간 없음".to_owned()
            } else {
                parts.join(" / ")
            }
        ));
        let types = strings(&m["allowed_order_types"])
            .map(|s| string(&RULE["order_labels"][s]))
            .collect::<Vec<_>>()
            .join(", ");
        let flags = strings(&m["allowed_time_in_force"])
            .collect::<Vec<_>>()
            .join(", ");
        if !types.is_empty() {
            let end = if flags.is_empty() {
                String::new()
            } else {
                format!(" · 선택한 호가의 유효 조건 {flags}")
            };
            lines.push(format!("허용 호가 · {types}{end}"));
        }
    }
    let mut parts = vec![];
    for (k, label) in [
        ("quote_symbol", ""),
        ("listing_status_name", ""),
        ("last_trading_date", "최종거래일 "),
        ("trading_unit", "매매 단위 "),
    ] {
        if let Some(v) = q[k].as_str() {
            parts.push(format!("{label}{v}"));
        }
    }
    parts.extend(strings(&q["designations"]).map(str::to_owned));
    if let Some(status) = q["trading_halt"].as_str() {
        parts.push(string(&RULE["halt_labels"][status]).to_owned());
    }
    for (k, label) in [
        ("limits", "하한가~상한가"),
        ("dynamic_limits", "동적 가격제한폭"),
    ] {
        if q[k].is_array() {
            parts.push(format!(
                "{label} {}",
                strings(&q[k]).map(comma).collect::<Vec<_>>().join("~")
            ));
        }
    }
    if !parts.is_empty() {
        lines.push(format!("종목 · {}", parts.join(" · ")));
    }
    if cap.as_object().is_some_and(|o| !o.is_empty()) {
        let how = string(&RULE["basis_labels"][string(&cap["basis"])]);
        let title = ["주문 여력", how, string(&cap["currency"])]
            .into_iter()
            .filter(|s| !s.is_empty())
            .collect::<Vec<_>>()
            .join(" · ");
        let values = RULE["capacity_labels"]
            .as_array()
            .unwrap()
            .iter()
            .filter_map(|pair| {
                Some(format!(
                    "{} {}",
                    string(&pair[1]),
                    comma(cap[string(&pair[0])].as_str()?)
                ))
            })
            .collect::<Vec<_>>();
        let msg = if values.is_empty() {
            "금액·수량 비공개".to_owned()
        } else {
            values.join(" · ")
        };
        lines.push(format!("{title} · {msg}"));
        let batch = &cap["batch"];
        if let Some(status) = batch["status"].as_str() {
            let mut fields = vec![
                "일괄 매수".to_owned(),
                string(&RULE["batch_status"][status]).to_owned(),
            ];
            for pair in RULE["batch_labels"].as_array().unwrap() {
                if let Some(x) = batch[string(&pair[0])].as_str() {
                    fields.push(format!("{} {}", string(&pair[1]), comma(x)));
                }
            }
            lines.push(fields.join(" · "));
        }
    }
    lines
}

#[cfg(test)]
mod amount_tests {
    use super::{Amount, UNIT};

    #[test]
    fn fractional_cost_keeps_carry_and_borrow() {
        let unit = Amount::scaled(UNIT);
        let part = Amount::product(29 * UNIT / 100, 3 * UNIT);
        assert_eq!(part.display(), "0.87");
        assert_eq!(unit.remaining(part).display(), "0.13");
        assert_eq!(part.plus(unit.remaining(part)).display(), "1");
        assert_eq!(part.remaining(unit).display(), "0");
        assert_eq!(part.plus(part).display(), "1.74");
    }

    #[test]
    fn minimum_fraction_is_not_rounded_to_zero() {
        let tiny = Amount::product(1, 1);
        assert_eq!(tiny.display(), format!("0.{}1", "0".repeat(35)));
        let one = Amount::scaled(UNIT);
        assert_eq!(
            one.remaining(tiny).display(),
            format!("0.{}", "9".repeat(36))
        );
        assert_eq!(one.remaining(tiny).plus(tiny).display(), "1");
    }
}
