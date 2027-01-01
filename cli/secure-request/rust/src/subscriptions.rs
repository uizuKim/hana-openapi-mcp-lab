use crate::{
    protocol::{decode, MAX_INPUT, PRODUCTS},
    ErrCode, Options, Result,
};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{collections::BTreeMap, sync::OnceLock};

pub const STREAM_OPTIONS: &[&str] = &[
    "--batch",
    "--list",
    "--channel",
    "--symbols",
    "--industry-codes",
    "--markets",
    "--max-events",
    "--seconds",
    "--no-reconnect",
    "--dry-run",
];
#[derive(Deserialize)]
pub struct Rule {
    pub product: String,
    pub key: String,
    pub schema: usize,
    guide: String,
}
impl Rule {
    pub fn field(&self) -> &'static str {
        match self.key.as_str() {
            "industry_codes" => "industry_code",
            "markets" => "market",
            _ => "symbol",
        }
    }
}
#[derive(Deserialize)]
pub struct Catalog {
    pub channels: BTreeMap<String, Rule>,
    pub schemas: Vec<Vec<String>>,
    market_codes: Vec<String>,
}

pub fn catalog() -> &'static Catalog {
    static DATA: OnceLock<Catalog> = OnceLock::new();
    DATA.get_or_init(|| {
        serde_json::from_str(include_str!("../../channels.json")).expect("embedded channel catalog")
    })
}
pub fn listing(product: Option<&str>) -> Value {
    let rows: Vec<_> = catalog()
        .channels
        .iter()
        .filter(|(_, r)| product.is_none_or(|p| p == r.product))
        .map(|(name, r)| json!({"channel":name,"product":r.product,"key":r.key,"guide":r.guide}))
        .collect();
    json!({"ok":true,"channels":rows})
}

#[derive(Serialize, Debug)]
pub struct Link {
    pub product: &'static str,
    pub connection: usize,
    pub count: usize,
    pub subscriptions: Vec<Value>,
}

#[derive(Serialize)]
pub struct Plan {
    pub ok: bool,
    pub count: usize,
    pub connections: Vec<Link>,
}

fn alnum(b: u8) -> bool {
    b.is_ascii_uppercase() || b.is_ascii_digit()
}
fn digits(v: &str) -> bool {
    !v.is_empty() && v.bytes().all(|b| b.is_ascii_digit())
}

fn contract(code: &str, option: bool) -> bool {
    if code.len() > 15 {
        return false;
    }
    let future = if option {
        let Some((future, strike)) = code.split_once(' ') else {
            return false;
        };
        let Some(price) = strike.strip_prefix(['C', 'P']) else {
            return false;
        };
        if !price
            .split_once('.')
            .map_or_else(|| digits(price), |(a, b)| digits(a) && digits(b))
        {
            return false;
        }
        future
    } else {
        code
    };
    let base = future.trim_end_matches(|c: char| c.is_ascii_digit());
    (1..=2).contains(&(future.len() - base.len()))
        && base.len() >= 2
        && base.bytes().all(alnum)
        && b"FGHJKMNQUVXZ".contains(&base.as_bytes()[base.len() - 1])
}

/// @source https://developers.hanaw.com/apis/domestic-stock/websocket/trades/krx
/// @field body.subscribe.channel (string)
/// @official 채널 식별자(고정값).
/// @field body.subscribe.symbols (array[string])
/// @official 종목코드 목록(단축코드, 6자리).
/// @rule 종목 마스터의 시세용 코드를 쓴다. 상장 여부와 시세 권한은 별도로 확인한다.
pub fn valid_key(name: &str, value: &str) -> bool {
    if !value.is_ascii() || value.is_empty() || value.len() > 18 {
        return false;
    }
    let n = value.len();
    let simple = value.bytes().all(alnum);
    if name.starts_with("domestic.stocks.") {
        n == 6 && simple
    } else if name.starts_with("domestic.indices.") {
        n == 3 && simple
    } else if name.starts_with("domestic.markets.") {
        matches!(value, "KOSPI" | "KOSDAQ")
    } else if name.starts_with("domestic.derivatives.") {
        n == 8 && simple
    } else if name.starts_with("overseas.stocks.") {
        n >= 3
            && catalog().market_codes.iter().any(|p| p == &value[..2])
            && alnum(value.as_bytes()[2])
            && value[3..]
                .bytes()
                .all(|b| alnum(b) || b == b'.' || b == b'-')
    } else if name == "overseas.fx.trades" {
        n <= 16 && simple
    } else if name.starts_with("overseas.derivatives.") {
        contract(value, name.ends_with(".options"))
    } else {
        false
    }
}

/// @source https://developers.hanaw.com/apis/rate-limit
/// @rule 종목과 채널을 한 쌍으로 센다. 상품별로 두 연결에 최대 30건씩 배정한다.
/// @edge 61번째 구독은 토큰 발급 전에 거절한다.
pub fn plan(rows: &Value, product: Option<&str>) -> Result<Plan> {
    let rows = rows
        .as_array()
        .filter(|a| (1..=500).contains(&a.len()))
        .ok_or("invalid_batch")?;
    let mut groups = PRODUCTS.map(|_| Vec::<(&str, Vec<&str>)>::new());
    let mut counts = [0; 3];
    for (i, row) in rows.iter().enumerate() {
        let invalid = ErrCode::at("invalid_subscription", i);
        let obj = row.as_object().ok_or(invalid)?;
        let name = row["channel"].as_str().ok_or(invalid)?;
        let rule = catalog()
            .channels
            .get(name)
            .ok_or(ErrCode::at("channel_not_allowed", i))?;
        let p = rule.product.as_str();
        if product.is_some_and(|v| v != p) || obj.get("product").is_some_and(|v| v != p) {
            return Err(ErrCode::at("product_mismatch", i));
        }
        if obj
            .keys()
            .any(|k| !matches!(k.as_str(), "product" | "channel") && k != &rule.key)
        {
            return Err(invalid);
        }
        let keys = row[&rule.key]
            .as_array()
            .filter(|a| (1..=500).contains(&a.len()))
            .ok_or(invalid)?;
        let idx = PRODUCTS
            .iter()
            .position(|v| *v == p)
            .ok_or("invalid_product")?;
        let group = &mut groups[idx];
        let pos = group
            .iter()
            .position(|(s, _)| *s == name)
            .unwrap_or_else(|| {
                group.push((name, Vec::new()));
                group.len() - 1
            });
        let values = &mut group[pos].1;
        for v in keys {
            let s = v
                .as_str()
                .filter(|s| valid_key(name, s))
                .ok_or(ErrCode::at("invalid_subscription_key", i))?;
            if !values.contains(&s) {
                values.push(s);
                counts[idx] += 1;
                if counts[idx] > 60 {
                    return Err(ErrCode::at("subscription_limit", i));
                }
            }
        }
    }
    let mut connections = Vec::new();
    for (product, group) in PRODUCTS.into_iter().zip(groups) {
        let mut n = 0usize;
        for (name, values) in group {
            let key = &catalog().channels[name].key;
            let mut tail = values.as_slice();
            while !tail.is_empty() {
                if n.is_multiple_of(30) {
                    connections.push(Link {
                        product,
                        connection: 1 + n / 30,
                        count: 0,
                        subscriptions: vec![],
                    });
                }
                let link = connections.last_mut().ok_or("invalid_subscription")?;
                let (chunk, remaining) = tail.split_at(tail.len().min(30 - link.count));
                link.subscriptions.push(json!({"channel":name,(key):chunk}));
                n += chunk.len();
                link.count += chunk.len();
                tail = remaining;
            }
        }
    }
    Ok(Plan {
        ok: true,
        count: counts.iter().sum(),
        connections,
    })
}

pub(crate) fn validate_duration(opts: &Options) -> Result<()> {
    for (flag, max) in [("--seconds", 86400), ("--max-events", 1_000_000_000)] {
        if let Some(s) = opts.get(flag) {
            if s.starts_with('0') || !digits(s) || s.parse::<u32>().map_or(true, |n| n > max) {
                return Err("usage".into());
            }
        }
    }
    Ok(())
}

pub fn prepare(opts: &Options) -> Result<Plan> {
    validate_duration(opts)?;
    let flags: Vec<_> = [
        ("--symbols", "symbols"),
        ("--industry-codes", "industry_codes"),
        ("--markets", "markets"),
    ]
    .into_iter()
    .filter(|(flag, _)| opts.contains_key(flag))
    .collect();
    let rows = match (opts.get("--batch"), opts.get("--channel"), flags.as_slice()) {
        (Some(path), None, []) => {
            let raw = crate::read_input(path)?;
            if raw.len() > MAX_INPUT {
                return Err("input_too_large".into());
            }
            decode(&raw)?
        }
        (None, Some(ch), [(flag, key)]) => {
            let values: Vec<_> = opts[flag].split(',').collect();
            json!([{"channel":ch,(*key):values}])
        }
        _ => return Err("usage".into()),
    };
    plan(&rows, opts.get("--product").copied())
}
