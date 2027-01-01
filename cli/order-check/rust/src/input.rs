use serde::de::{self, Deserializer, MapAccess, Visitor};
use serde_json::{value::RawValue, Value};
use std::{
    collections::{BTreeMap, BTreeSet},
    fs::File,
    io::{self, Read},
    sync::LazyLock,
};
use time::Date;

pub type Result<T> = std::result::Result<T, &'static str>;
pub type Options = BTreeMap<String, String>;
pub const PRODUCTS: [&str; 3] = ["010", "210", "220"];
pub(crate) const LIMIT: u64 = 2 * 1024 * 1024;
const ORIGIN: &str = "https://openapi.hanaw.com:18443";
pub static CATALOG: LazyLock<Value> =
    LazyLock::new(|| serde_json::from_str(include_str!("../../catalog.json")).expect("catalog"));
pub static POLICY: LazyLock<Value> =
    LazyLock::new(|| serde_json::from_str(include_str!("../../policy.json")).expect("policy"));
pub static MESSAGES: LazyLock<Value> =
    LazyLock::new(|| serde_json::from_str(include_str!("../../messages.json")).expect("messages"));

pub fn string(v: &Value) -> &str {
    v.as_str().unwrap_or("")
}
pub fn text_ok(v: &Value) -> bool {
    let s = string(v);
    !s.is_empty() && s.trim() == s && !s.chars().any(char::is_control)
}
pub fn safe_key(k: &str) -> &str {
    if k.len() <= 31
        && k.starts_with(|c: char| c.is_ascii_lowercase())
        && k.bytes().all(|c| c.is_ascii_lowercase() || c == b'_')
    {
        k
    } else {
        "?"
    }
}
pub fn day(s: &str) -> Option<Date> {
    if s.len() != 8 || s.starts_with("0000") || !s.bytes().all(|c| c.is_ascii_digit()) {
        return None;
    }
    Date::parse(s, time::macros::format_description!("[year][month][day]")).ok()
}
pub fn valid_time(s: &str) -> bool {
    s.len() == 6
        && s.bytes().all(|c| c.is_ascii_digit())
        && &s[..2] < "24"
        && &s[2..4] < "60"
        && &s[4..] < "60"
}

// @rule 정수부 16자리와 소수부 18자리까지 계산한다. 이진 부동소수점 반올림을 거치지 않는다.
pub const UNIT: i128 = 1_000_000_000_000_000_000;
pub fn scaled(s: &str) -> Option<i128> {
    let v = s.strip_prefix('-').unwrap_or(s);
    let (base, exp) = v.split_once(['e', 'E']).unwrap_or((v, "0"));
    let mut digits = base.replace('.', "");
    if digits.bytes().all(|c| c == b'0') {
        return Some(0);
    }
    let tail = digits.len() - digits.trim_end_matches('0').len();
    digits.truncate(digits.len() - tail);
    let significant = digits.trim_start_matches('0');
    let places = base.split_once('.').map_or(0, |(_, f)| f.len());
    let shift = 18 + exp.parse::<i32>().ok()? as i64 + tail as i64 - places as i64;
    if shift < 0 || shift + significant.len() as i64 > 34 {
        return None;
    }
    let n = significant.parse::<i128>().ok()? * 10_i128.pow(shift as u32);
    Some(if s.starts_with('-') { -n } else { n })
}
pub fn number(v: &Value) -> Result<i128> {
    if !v.is_number() {
        return Err("number");
    }
    scaled(&v.to_string()).ok_or("number_limit")
}
pub fn ident(v: &Value) -> Option<String> {
    if let Some(n) = v.as_u64() {
        return (n <= 9_007_199_254_740_991).then(|| n.to_string());
    }
    let s = string(v);
    (s.len() <= 64
        && !s.is_empty()
        && s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"_-.".contains(&b)))
    .then(|| s.to_owned())
}

pub fn resolve(url: &str, describe: bool) -> Option<(&'static str, Option<&str>, bool)> {
    // @rule 모든 경로와 원주문번호는 ASCII다. 문자 수와 UTF-8 바이트 수가 달라지는 경로는 제외한다.
    if url.len() > 512 || !url.is_ascii() {
        return None;
    }
    let path = url.strip_prefix(ORIGIN).unwrap_or(url);
    let table = CATALOG.as_object()?;
    if let Some((key, _)) = table.get_key_value(path) {
        return Some((key.as_str(), None, describe || !key.contains("{order_id}")));
    }
    let (prefix, action) = path.rsplit_once('/')?;
    if !matches!(action, "cancel" | "replace") {
        return None;
    }
    let (prefix, id) = prefix.rsplit_once('/')?;
    let (key, spec) = table.get_key_value(&format!("{prefix}/{{order_id}}/{action}"))?;
    let valid = !id.is_empty()
        && id.len() <= 40
        && if spec["order_id"] == "string" {
            id.bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"_-".contains(&b))
        } else {
            id.bytes().all(|b| b.is_ascii_digit()) && !id.trim_start_matches('0').is_empty()
        };
    Some((key.as_str(), valid.then_some(id), valid))
}

// @edge JSON 객체를 Map으로 변환하기 전에 같은 이름의 키를 검출한다. 이스케이프한 키도 비교한다.
struct Unique(usize);
impl<'de> Visitor<'de> for Unique {
    type Value = ();
    fn expecting(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("a JSON object")
    }
    fn visit_map<M: MapAccess<'de>>(self, mut map: M) -> std::result::Result<(), M::Error> {
        let mut keys = BTreeSet::new();
        while let Some(k) = map.next_key::<String>()? {
            if matches!(
                k.as_str(),
                "$serde_json::private::Number" | "$serde_json::private::RawValue"
            ) || !keys.insert(k)
            {
                return Err(de::Error::custom("duplicate or reserved"));
            }
            let raw = map.next_value::<&RawValue>()?;
            shape(raw.get(), self.0 + 1).map_err(de::Error::custom)?;
        }
        Ok(())
    }
}
fn shape(raw: &str, level: usize) -> Result<()> {
    match raw.trim_start().as_bytes().first() {
        Some(b'-' | b'0'..=b'9') => {
            let s = raw.trim();
            if s.len() > 128
                || s.split_once(['e', 'E']).is_some_and(|(_, ex)| {
                    ex.parse::<i32>()
                        .map_or(true, |e| e.unsigned_abs() > 999999)
                })
            {
                return Err("invalid_json");
            }
        }
        Some(b'{' | b'[') if level >= 32 => return Err("invalid_json"),
        Some(b'{') => {
            let mut de = serde_json::Deserializer::from_str(raw);
            de.deserialize_map(Unique(level))
                .map_err(|_| "invalid_json")?;
        }
        Some(b'[') => {
            for el in serde_json::from_str::<Vec<&RawValue>>(raw).map_err(|_| "invalid_json")? {
                shape(el.get(), level + 1)?;
            }
        }
        _ => {}
    }
    Ok(())
}
pub fn parse(raw: &str) -> Result<Value> {
    let s = raw.strip_prefix('\u{feff}').unwrap_or(raw);
    shape(s, 0)?;
    serde_json::from_str(s).map_err(|_| "invalid_json")
}
pub fn read_json(path: &str) -> Result<Value> {
    let reader: Box<dyn Read> = if path == "-" {
        Box::new(io::stdin())
    } else {
        Box::new(File::open(path).map_err(|_| "unreadable")?)
    };
    let mut raw = Vec::new();
    reader
        .take(LIMIT + 1)
        .read_to_end(&mut raw)
        .map_err(|_| "unreadable")?;
    if raw.len() as u64 > LIMIT {
        return Err("input_size");
    }
    parse(std::str::from_utf8(&raw).map_err(|_| "invalid_json")?)
}
