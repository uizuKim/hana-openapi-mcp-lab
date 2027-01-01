use crate::{ErrCode, Result};
use base64::{engine::general_purpose::STANDARD, Engine};
use ring::{
    digest, hmac,
    rand::{SecureRandom, SystemRandom},
};
use serde::{
    de::{self, MapAccess, SeqAccess, Visitor},
    Deserialize, Deserializer,
};
use serde_json::{json, value::RawValue, Map, Value};
use std::{
    collections::{BTreeMap, HashSet},
    fmt,
    sync::OnceLock,
    time::{SystemTime, UNIX_EPOCH},
};

pub const ORIGIN: &str = "https://openapi.hanaw.com:18443";
pub const TOKEN_PATH: &str = "/v1/oauth2/token";
pub const PRODUCTS: [&str; 3] = ["010", "210", "220"];
pub fn product_code(code: &str) -> Result<&'static str> {
    PRODUCTS
        .into_iter()
        .find(|p| *p == code)
        .ok_or("invalid_product".into())
}
const INDEX_HASH: &str = "a455f2bc90212215bc815bbd428811b730b5aace8c40cae01043645a415a65df";
pub const MAX_INPUT: usize = 2 * 1024 * 1024;
pub const MAX_RESPONSE: usize = 16 * 1024 * 1024;
const SAFE_INT: u64 = 9007199254740991;

pub fn sha256(raw: &[u8]) -> String {
    let bytes = digest::digest(&digest::SHA256, raw);
    let mut result = String::with_capacity(64);
    const HEX: &[u8] = b"0123456789abcdef";
    for b in bytes.as_ref() {
        result.push(HEX[(b >> 4) as usize] as char);
        result.push(HEX[(b & 15) as usize] as char);
    }
    result
}

// @rule 중복 필드가 있는 JSON은 해석이 달라질 수 있으므로 서명 전 거절한다.
struct Unique(Value);
impl<'de> Deserialize<'de> for Unique {
    fn deserialize<D: Deserializer<'de>>(d: D) -> std::result::Result<Self, D::Error> {
        struct Strict;
        impl<'de> Visitor<'de> for Strict {
            type Value = Unique;
            fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
                f.write_str("JSON")
            }
            fn visit_map<A: MapAccess<'de>>(
                self,
                mut input: A,
            ) -> std::result::Result<Unique, A::Error> {
                let mut out = Map::new();
                while let Some((k, Unique(v))) = input.next_entry::<String, Unique>()? {
                    if out.insert(k, v).is_some() {
                        return Err(de::Error::custom("duplicate_field"));
                    }
                }
                Ok(Unique(Value::Object(out)))
            }
            fn visit_seq<A: SeqAccess<'de>>(
                self,
                mut input: A,
            ) -> std::result::Result<Unique, A::Error> {
                let mut out = Vec::new();
                while let Some(Unique(v)) = input.next_element::<Unique>()? {
                    out.push(v);
                }
                Ok(Unique(Value::Array(out)))
            }
            fn visit_str<E: de::Error>(self, v: &str) -> std::result::Result<Unique, E> {
                Ok(Unique(v.into()))
            }
            fn visit_i64<E: de::Error>(self, v: i64) -> std::result::Result<Unique, E> {
                Ok(Unique(v.into()))
            }
            fn visit_u64<E: de::Error>(self, v: u64) -> std::result::Result<Unique, E> {
                Ok(Unique(v.into()))
            }
            fn visit_f64<E: de::Error>(self, v: f64) -> std::result::Result<Unique, E> {
                Ok(Unique(v.into()))
            }
            fn visit_bool<E: de::Error>(self, v: bool) -> std::result::Result<Unique, E> {
                Ok(Unique(v.into()))
            }
            fn visit_unit<E: de::Error>(self) -> std::result::Result<Unique, E> {
                Ok(Unique(Value::Null))
            }
        }
        d.deserialize_any(Strict)
    }
}
pub fn decode(raw: &[u8]) -> Result<Value> {
    serde_json::from_slice::<Unique>(raw)
        .map(|v| v.0)
        .map_err(|e| {
            if e.to_string().starts_with("duplicate_field") {
                "duplicate_field".into()
            } else {
                "invalid_json".into()
            }
        })
}

#[derive(Deserialize)]
struct Rule {
    product: Option<String>,
    signed: bool,
    required: Vec<String>,
    types: BTreeMap<String, String>,
    choices: BTreeMap<String, Vec<Value>>,
}

fn routes() -> Result<&'static BTreeMap<String, Rule>> {
    static TABLE: OnceLock<Result<BTreeMap<String, Rule>>> = OnceLock::new();
    TABLE
        .get_or_init(|| {
            let raw = include_bytes!("../../routes.json");
            if sha256(raw) != INDEX_HASH {
                return Err("route_index_changed".into());
            }
            serde_json::from_slice(raw).map_err(|_| "route_index_changed".into())
        })
        .as_ref()
        .map_err(|e| *e)
}

fn resolve(url: &str) -> Result<(&str, &'static Rule)> {
    let path = url.strip_prefix(ORIGIN).unwrap_or(url);
    if url.len() > 512
        || !path.starts_with("/v1/")
        || path.len() <= 4
        || !path
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"_/-".contains(&b))
    {
        return Err("invalid_url".into());
    }
    let table = routes()?;
    if let Some(spec) = table.get(path) {
        return Ok((path, spec));
    }
    // @edge 정정·취소에서는 주문 식별자를 채운 실제 경로를 서명한다.
    let mut parts: Vec<_> = path.split('/').collect();
    let i = parts.len() - 2;
    if matches!(parts[i + 1], "cancel" | "replace")
        && (1..=40).contains(&parts[i].len())
        && parts[i].bytes().all(|b| b.is_ascii_digit())
    {
        parts[i] = "{order_id}";
        if let Some(spec) = table.get(&parts.join("/")).filter(|s| s.signed) {
            return Ok((path, spec));
        }
    }
    Err("unknown_route".into())
}

pub struct Job {
    pub index: usize,
    pub id: Value,
    pub path: String,
    pub payload: Vec<u8>,
    pub order: bool,
    pub product: &'static str,
    pub body: Value,
}

impl Job {
    pub fn preview(&self, all: bool) -> Value {
        let fields: Vec<_> = self.body.as_object().unwrap().keys().collect();
        json!({"index":self.index,"id":self.id,"ok":true,"dry_run":true,"method":"POST",
            "path":self.path,"product":self.product,"order":self.order,"signed":all||self.order,
            "body_bytes":self.payload.len(),"fields":fields})
    }
}

fn job(index: usize, id: Value, url: &str, raw: &[u8], selected: Option<&str>) -> Result<Job> {
    let (path, rule) = resolve(url)?;
    // @source https://developers.hanaw.com/guides/apply
    // @rule 상품 코드는 계좌 선택에 사용하며 전송할 본문에 추가하지 않는다.
    let fixed = rule.product.as_deref();
    if let Some(code) = selected {
        product_code(code)?;
        if fixed.is_some_and(|v| v != code) {
            return Err("product_mismatch".into());
        }
    }
    let product = product_code(fixed.or(selected).ok_or("product_required")?)?;
    let body = decode(raw)?;
    let fields = body.as_object().ok_or("body_object_required")?;
    if rule.required.iter().any(|k| !fields.contains_key(k)) {
        return Err("missing_field".into());
    }
    if fields.keys().any(|k| !rule.types.contains_key(k)) {
        return Err("unknown_field".into());
    }
    for (k, v) in fields {
        let valid = if rule.types[k] == "string" {
            v.as_str().is_some_and(|s| s.chars().all(|c| c >= '\u{20}'))
        } else {
            v.as_f64()
                .is_some_and(|n| n.is_finite() && n.abs() <= SAFE_INT as f64)
        };
        if !valid
            || rule
                .choices
                .get(k)
                .is_some_and(|values| !values.contains(v))
        {
            return Err("invalid_field".into());
        }
    }
    Ok(Job {
        index,
        id,
        path: path.into(),
        payload: raw.to_vec(),
        order: rule.signed,
        product,
        body,
    })
}

#[derive(Deserialize)]
struct Slice<'a> {
    #[serde(borrow)]
    body: &'a RawValue,
}
#[cfg(test)]
pub fn parse_jobs(raw: &[u8], url: Option<&str>) -> Result<Vec<Job>> {
    parse_jobs_for(raw, url, None)
}

pub fn parse_jobs_for(raw: &[u8], url: Option<&str>, product: Option<&str>) -> Result<Vec<Job>> {
    if raw.len() > MAX_INPUT {
        return Err("input_too_large".into());
    }
    if let Some(path) = url {
        return Ok(vec![job(0, json!(0), path, raw, product)?]);
    }
    let value = decode(raw)?;
    let items = value
        .as_array()
        .filter(|v| (1..=500).contains(&v.len()))
        .ok_or("batch_size")?;
    let mut seen = HashSet::new();
    let mut ids = Vec::new();
    for (i, row) in items.iter().enumerate() {
        let obj = row.as_object().ok_or(ErrCode::at("invalid_item", i))?;
        if !obj.contains_key("url")
            || !obj.contains_key("body")
            || obj
                .keys()
                .any(|k| !matches!(k.as_str(), "url" | "id" | "body" | "product"))
        {
            return Err(ErrCode::at("invalid_item", i));
        }
        let id = obj.get("id").cloned().unwrap_or_else(|| json!(i));
        let key = if let Some(s) = id.as_str().filter(|s| {
            (1..=64).contains(&s.len())
                && s.bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"_.-".contains(&b))
        }) {
            s.to_owned()
        } else if let Some(n) = id.as_u64().filter(|n| *n <= SAFE_INT) {
            n.to_string()
        } else {
            return Err(ErrCode::at("invalid_id", i));
        };
        if !seen.insert(key) {
            return Err(ErrCode::at("duplicate_id", i));
        }
        ids.push(id);
    }
    // @rule body를 다시 직렬화하지 않는다. 소수 자릿수와 공백도 서명 대상이다.
    let slices: Vec<Slice<'_>> = serde_json::from_slice(raw).map_err(|_| "invalid_json")?;
    ids.into_iter()
        .enumerate()
        .map(|(i, id)| {
            let url = items[i]["url"]
                .as_str()
                .ok_or(ErrCode::at("invalid_url", i))?;
            let selected = if let Some(value) = items[i].get("product") {
                let code = value
                    .as_str()
                    .and_then(|s| product_code(s).ok())
                    .ok_or(ErrCode::at("invalid_product", i))?;
                if product.is_some_and(|p| p != code) {
                    return Err(ErrCode::at("product_mismatch", i));
                }
                Some(code)
            } else {
                product
            };
            job(i, id, url, slices[i].body.get().as_bytes(), selected)
                .map_err(|e| ErrCode::at(e.code, i))
        })
        .collect()
}

/// @source https://developers.hanaw.com/apis/rest-api-guide#부인방지-서명
/// @field x-signature (string)
/// @official 부인방지 서명(Base64).
/// @rule 타임스탬프, UUID, 요청 경로, 본문 해시를 구분자 없이 연결한다.
/// @edge 해시를 계산한 바이트를 그대로 전송한다.
pub fn signature(secret: &str, path: &str, raw: &[u8], stamp: &str, nonce: &str) -> String {
    let key = hmac::Key::new(hmac::HMAC_SHA256, secret.as_bytes());
    let input = format!("{stamp}{nonce}{path}{}", sha256(raw));
    STANDARD.encode(hmac::sign(&key, input.as_bytes()).as_ref())
}

pub type Headers = BTreeMap<String, String>;
/// @source https://developers.hanaw.com/openapi.json
/// @field x-timestamp (string)
/// @official 요청 생성 시각(UTC epoch 밀리초).
/// @field x-nonce (string)
/// @official 요청 고유값(UUID).
/// @rule 주문은 서명 옵션과 관계없이 서명한다.
/// @edge 재시도에도 새 UUID를 사용한다.
pub fn headers(secret: &str, token: &str, job: &Job, all: bool) -> Result<Headers> {
    let mut values = Headers::from([
        ("Content-Type".to_owned(), "application/json".to_owned()),
        ("Authorization".to_owned(), format!("Bearer {token}")),
    ]);
    if all || job.order {
        let stamp = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_err(|_| "invalid_clock")?
            .as_millis()
            .to_string();
        let mut bytes = [0u8; 16];
        SystemRandom::new()
            .fill(&mut bytes)
            .map_err(|_| "random_unavailable")?;
        bytes[6] = (bytes[6] & 0x0f) | 0x40;
        bytes[8] = (bytes[8] & 0x3f) | 0x80;
        let id = u128::from_be_bytes(bytes);
        let hex = format!("{id:032x}");
        let nonce = format!(
            "{}-{}-{}-{}-{}",
            &hex[..8],
            &hex[8..12],
            &hex[12..16],
            &hex[16..20],
            &hex[20..]
        );
        values.insert(
            "x-signature".into(),
            signature(secret, &job.path, &job.payload, &stamp, &nonce),
        );
        values.insert("x-timestamp".into(), stamp);
        values.insert("x-nonce".into(), nonce);
    }
    Ok(values)
}
