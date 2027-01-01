//! KST schedule rules shared with Python in preflight.json.
use crate::input::{string, POLICY};
use serde_json::{json, Value};
use std::{collections::BTreeSet, sync::LazyLock};
use time::{Date, Duration, Month};

pub static RULE: LazyLock<Value> = LazyLock::new(|| {
    serde_json::from_str(include_str!("../../preflight.json")).expect("preflight")
});
pub fn strings(v: &Value) -> impl Iterator<Item = &str> {
    v.as_array().into_iter().flatten().map(string)
}
fn seasonal(d: Date, eu: bool) -> bool {
    let sun = |m, n| {
        let day = Date::from_calendar_date(d.year(), Month::try_from(m).unwrap(), n).unwrap();
        day + Duration::days(i64::from(6 - day.weekday().number_days_from_monday()))
    };
    if eu {
        (sun(3, 25)..sun(10, 25)).contains(&d)
    } else {
        (sun(3, 8)..sun(11, 1)).contains(&d)
    }
}
fn inside(t: &str, start: &str, end: &str) -> bool {
    if start < end {
        start <= t && t < end
    } else {
        t >= start || t < end
    }
}

// @source https://developers.hanaw.com/guides/order-policy
// @rule 시작 포함, 종료 제외. 자정 이후에는 야간 장을 시작한 날의 개장 여부를 적용한다.
pub fn market(
    a: &str,
    route: &str,
    b: &Value,
    c: &Value,
    d: Date,
    t: &str,
    last: Option<Date>,
) -> (Value, Option<&'static str>) {
    let table = &RULE["stock_windows"];
    let typ = string(&b["order_type"]);
    let venue = b["exchange"].as_str().unwrap_or(string(&b["market"]));
    let inst = string(&c["instrument"]);
    let mut labels: Vec<String> = vec![];
    let mut intervals = vec![];
    let mut types = BTreeSet::new();
    let mut tif = BTreeSet::new();
    let mut code = None;
    let mut known = true;
    let mut previous = false;
    let condition = b["time_in_force"]
        .as_str()
        .unwrap_or(if a == "KS" { "" } else { "FAS" });
    match a {
        "KS" => {
            let venues = if venue == "SOR" {
                vec!["KRX", "NXT"]
            } else {
                vec![venue]
            };
            for v in venues {
                let flags = if v == "NXT" && route.contains("/credit-orders/") {
                    &POLICY["credit_nxt_tif"]
                } else {
                    &POLICY["stock_tif"][v]
                };
                for row in table[v].as_array().into_iter().flatten() {
                    let start = string(&row[0]);
                    if !inside(t, start, string(&row[1]))
                        || (v == "KRX"
                            && start == "160000"
                            && d < Date::from_calendar_date(2026, Month::September, 14).unwrap())
                    {
                        continue;
                    }
                    let allowed: Vec<_> = strings(&row[3])
                        .filter(|&s| {
                            flags[s].is_array()
                                && (venue != "SOR" || POLICY["stock_tif"]["SOR"][s].is_array())
                                && (inst != "ELW" || s == "LIMIT")
                        })
                        .collect();
                    if allowed.is_empty() {
                        continue;
                    }
                    labels.push(format!("{v} {}", string(&row[2])));
                    intervals.push([start, string(&row[1])]);
                    types.extend(allowed.iter().copied());
                    if allowed.contains(&typ) {
                        let f = if venue == "SOR" {
                            &POLICY["stock_tif"]["SOR"][typ]
                        } else {
                            &flags[typ]
                        };
                        for flag in strings(f) {
                            if v == "KRX"
                                && (t < "090000" || ("152000".."153000").contains(&t))
                                && matches!(flag, "IOC" | "FOK")
                            {
                                continue;
                            }
                            if flag == "GTP" && !(v == "NXT" && t < "085000") {
                                continue;
                            }
                            tif.insert(flag);
                        }
                    }
                }
            }
        }
        "OS" => {
            let group = if venue == "US" && seasonal(d, false) {
                "US_DST"
            } else {
                venue
            };
            previous = venue == "US" && t < "083000";
            for row in table[group].as_array().into_iter().flatten() {
                if inside(t, string(&row[0]), string(&row[1])) {
                    labels.push(string(&row[2]).to_string());
                    intervals.push([string(&row[0]), string(&row[1])]);
                    types.extend(strings(&row[3]));
                    tif.insert("FAS");
                    code = Some(row[4].as_str().unwrap_or("0"));
                }
            }
        }
        "KD" => {
            if route.contains("/night-orders/") {
                previous = t < "060000";
                if t >= "175000" || previous {
                    let (label, interval) = if ("175000".."180000").contains(&t) {
                        ("야간 시가 단일가", ["175000", "180000"])
                    } else if ("055000".."060000").contains(&t) {
                        ("야간 종가 단일가", ["055000", "060000"])
                    } else {
                        ("야간 접속매매", ["180000", "055000"])
                    };
                    labels.push(label.to_owned());
                    intervals.push(interval);
                }
            } else {
                let (start, open) = if inst == "PORK_FUTURE" {
                    ("094500", "101500")
                } else {
                    ("083000", "084500")
                };
                let mut close = "154500";
                if last == Some(d) {
                    let end = RULE["final_close"]
                        .as_object()
                        .unwrap()
                        .iter()
                        .find(|(_, s)| strings(s).any(|x| x == inst));
                    known = end.is_some();
                    if let Some((k, _)) = end {
                        close = k;
                    }
                }
                if start <= t && t < close {
                    // @official 주간 종가 단일가는 종목의 주간 거래 종료 전 10분 동안입니다.
                    let auction = string(&RULE["closing_auction"][close]);
                    let (label, interval) = if t < open {
                        ("주간 시가 단일가", [start, open])
                    } else if t >= auction {
                        ("주간 종가 단일가", [auction, close])
                    } else {
                        ("주간 접속매매", [open, auction])
                    };
                    labels.push(label.to_owned());
                    intervals.push(interval);
                }
            }
            if !labels.is_empty() {
                types.insert("LIMIT");
                if !strings(&POLICY["limit_only"]).any(|x| x == inst) {
                    types.insert("MARKET");
                }
                tif.insert("FAS");
                if labels[0].contains("접속") {
                    tif.extend(["IOC", "FOK"]);
                }
            }
        }
        _ => {
            let group = string(&c["session_group"]);
            // @edge 거래소와 상품군이 불명확하거나 서머타임인 경우 표준시를 적용하지 않는다.
            known = !group.is_empty() && (group == "HKEX" || !seasonal(d, group == "EUREX"));
            if known {
                for row in RULE["foreign_hours"][group]
                    .as_array()
                    .into_iter()
                    .flatten()
                {
                    let (start, end) = (string(&row[0]), string(&row[1]));
                    if inside(t, start, end) {
                        labels.push(format!("{group} 거래"));
                        intervals.push([start, end]);
                        previous = start > end && t < end;
                        types.extend(["LIMIT", "MARKET", "STOP"]);
                        tif.insert("FAS");
                        if typ != "MARKET" {
                            tif.insert("GTD");
                        }
                    }
                }
            }
        }
    }
    let weekday = (u32::from(d.weekday().number_days_from_monday()) + 7 - u32::from(previous)) % 7;
    if weekday >= 5 || c["trading_day"] == false {
        labels.clear();
        types.clear();
        tif.clear();
        intervals.clear();
        known = true;
    }
    let issue = if !known {
        Some("session_review")
    } else if labels.is_empty() {
        Some("session_closed")
    } else if !types.contains(typ) {
        Some("session_type")
    } else if !tif.contains(condition) {
        Some("session_condition")
    } else {
        None
    };
    let flags: BTreeSet<_> = tif
        .into_iter()
        .map(|x| if x.is_empty() { "생략" } else { x })
        .collect();
    let mut info = json!({"basis":"normal_schedule","sessions":labels,"intervals":intervals,"allowed_order_types":types,"allowed_time_in_force":flags});
    if code.is_some() && !labels.is_empty() {
        info["quote_session"] = json!(code);
    }
    (info, issue)
}
