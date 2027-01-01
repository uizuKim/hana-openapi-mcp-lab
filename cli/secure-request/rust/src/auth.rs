use crate::{
    client::Post,
    limits::Limits,
    protocol::{product_code, sha256, Headers, PRODUCTS, TOKEN_PATH},
    vault::Vault,
    Result,
};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{fs::File, sync::Mutex};
use time::{
    macros::{format_description, offset},
    OffsetDateTime, PrimitiveDateTime,
};
use zeroize::{Zeroize, ZeroizeOnDrop, Zeroizing};

const MARGIN: i64 = 600;
const KST: time::UtcOffset = offset!(+9);

pub(crate) fn now_seconds() -> i64 {
    OffsetDateTime::now_utc().unix_timestamp()
}

pub fn valid_profile(value: &str) -> bool {
    (1..=48).contains(&value.len())
        && value.as_bytes()[0].is_ascii_alphanumeric()
        && value
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b"_-".contains(&b))
}
fn printable(value: &str, max: usize) -> bool {
    (1..=max).contains(&value.len()) && value.bytes().all(|b| b.is_ascii_graphic())
}

#[derive(Serialize, Deserialize, Zeroize, ZeroizeOnDrop, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Credentials {
    v: u8,
    pub client_id: String,
    pub client_secret: String,
}
impl Credentials {
    fn valid(&self) -> bool {
        self.v == 1 && printable(&self.client_id, 512) && printable(&self.client_secret, 1024)
    }
    pub fn key(&self) -> String {
        sha256(self.client_id.as_bytes())
    }
    fn binding(&self) -> String {
        let material = Zeroizing::new(format!("{}\0{}", self.client_id, self.client_secret));
        sha256(material.as_bytes())
    }
}

#[derive(Serialize, Deserialize, Zeroize, ZeroizeOnDrop)]
#[serde(deny_unknown_fields)]
pub struct Token {
    v: u8,
    binding: String,
    pub access_token: String,
    issued_at: i64,
    expires_at: i64,
}

pub struct Session {
    pub cred: Credentials,
    pub token: Token,
    pub issued: bool,
    pub(crate) identity: Identity,
}

// Separate enrollment from token renewal. A deletion followed by registering
// the very same key is a new enrollment, even between two vault reads.
#[derive(Clone, PartialEq, Eq)]
pub(crate) struct Identity {
    binding: Zeroizing<String>,
    revision: u64,
}
impl Identity {
    fn new(cred: &Credentials, revision: u64) -> Self {
        Self {
            binding: Zeroizing::new(cred.binding()),
            revision,
        }
    }
}

/// @source https://developers.hanaw.com/apis/auth/issue-access-token
/// @field expires_date (string)
/// @official 토큰 만료 일시(`YYYY-MM-DD HH:mm:ss`, KST).
/// @field expires_in (number)
/// @official 유효 기간(초).
/// @rule 유효 기간과 서버 만료 일시 중 먼저 도래하는 시각을 사용한다.
/// @edge 확인할 수 없는 토큰이나 10분 이하로 남은 토큰은 저장하지 않는다.
pub fn token_info(reply: &Value, started: i64, now: i64, binding: String) -> Result<Token> {
    let bad = "invalid_token_response";
    let access = reply["access_token"]
        .as_str()
        .filter(|s| printable(s, 2048))
        .ok_or(bad)?;
    let date = reply["expires_date"].as_str().ok_or(bad)?;
    let ttl = reply["expires_in"]
        .as_i64()
        .filter(|n| (1..=86400).contains(n))
        .ok_or(bad)?;
    if reply["scope"] != "login" || reply["token_type"] != "Bearer" {
        return Err(bad.into());
    }
    let fmt = format_description!("[year]-[month]-[day] [hour]:[minute]:[second]");
    let time = PrimitiveDateTime::parse(date, fmt).map_err(|_| bad)?;
    if time.year() < 1 || time.format(fmt).map_err(|_| bad)? != date {
        return Err(bad.into());
    }
    let expires_at = time.assume_offset(KST).unix_timestamp().min(started + ttl);
    if started > now || expires_at <= now + MARGIN {
        return Err("token_lifetime_too_short".into());
    }
    Ok(Token {
        v: 1,
        binding,
        access_token: access.into(),
        issued_at: started,
        expires_at,
    })
}

pub fn state(token: Option<&Token>, now: i64) -> &'static str {
    match token {
        None => "missing",
        Some(t) if t.issued_at > now => "clock_changed",
        Some(t) if t.expires_at <= now => "expired",
        Some(t) if t.expires_at <= now + MARGIN => "renew_due",
        Some(_) => "valid",
    }
}

fn describe(profile: &str, token: Option<&Token>) -> Value {
    let now = now_seconds();
    let expires = token
        .and_then(|t| OffsetDateTime::from_unix_timestamp(t.expires_at).ok())
        .and_then(|t| t.checked_to_offset(KST))
        .and_then(|d| {
            d.format(&time::format_description::well_known::Rfc3339)
                .ok()
        });
    let remaining = token.map_or(0, |t| (t.expires_at - now).max(0));
    json!({"ok":true,"profile":profile,"token":state(token,now),"expires_at":expires,"remaining_s":remaining})
}

#[derive(Default)]
struct Guard {
    identity: Option<Identity>,
    blocked: Option<&'static str>,
}

enum Action {
    Use,
    Invalidate,
    Stop,
}

pub struct Manager<'a> {
    profile: &'a str,
    pub product: &'static str,
    name: String,
    vault: &'a dyn Vault,
    pub limits: &'a Limits,
    pub post: &'a dyn Post,
    guard: Mutex<Guard>,
}
impl<'a> Manager<'a> {
    #[cfg(test)]
    pub fn new(
        profile: &'a str,
        vault: &'a dyn Vault,
        limits: &'a Limits,
        post: &'a dyn Post,
    ) -> Result<Self> {
        Self::for_product(profile, "010", vault, limits, post)
    }

    pub fn for_product(
        profile: &'a str,
        product: &str,
        vault: &'a dyn Vault,
        limits: &'a Limits,
        post: &'a dyn Post,
    ) -> Result<Self> {
        if !valid_profile(profile) {
            return Err("invalid_profile".into());
        }
        Ok(Self {
            profile,
            product: product_code(product)?,
            name: format!("p-{profile}.{product}"),
            vault,
            limits,
            post,
            guard: Mutex::default(),
        })
    }

    fn credentials(&self) -> Result<Credentials> {
        self.read_credentials(&self.name)
    }

    fn read_credentials(&self, name: &str) -> Result<Credentials> {
        let raw = self.vault.read(name)?.ok_or("not_configured")?;
        let cred: Credentials = serde_json::from_slice(&raw).map_err(|_| "vault_corrupt")?;
        if !cred.valid() {
            return Err("vault_corrupt".into());
        }
        Ok(cred)
    }

    fn bind(&self, guard: &mut Guard) -> Result<Credentials> {
        let (_lease, revision) = self.limits.registration(&self.name, false)?;
        let cred = self.credentials()?;
        let identity = Identity::new(&cred, revision);
        if guard.identity.as_ref().is_some_and(|v| v != &identity) {
            return Err("profile_changed".into());
        }
        guard.identity = Some(identity);
        Ok(cred)
    }

    pub(crate) fn bound_identity(&self) -> Result<Identity> {
        self.guard
            .lock()
            .map_err(|_| "lock_failed")?
            .identity
            .clone()
            .ok_or_else(|| "not_configured".into())
    }

    // A shared lease covers the final check through dispatch. Replacing the
    // key takes the exclusive side, without serializing concurrent readers.
    pub(crate) fn current(&self) -> Result<(File, Identity)> {
        let (lease, revision) = self.limits.registration(&self.name, false)?;
        let cred = self.credentials()?;
        Ok((lease, Identity::new(&cred, revision)))
    }
    pub(crate) fn verify(&self, expected: &Identity) -> Result<File> {
        let (lease, current) = self.current()?;
        if current != *expected {
            return Err("profile_changed".into());
        }
        Ok(lease)
    }

    pub(crate) fn check_registration(&self, expected: &Identity) -> Result<()> {
        // Idle fill subscriptions need only a local revision read. A full
        // vault check is also made on registration and before IPC delivery.
        let (_, revision) = self.limits.registration(&self.name, false)?;
        if revision != expected.revision {
            self.verify(expected)?;
        }
        Ok(())
    }

    fn cached(&self, name: &str, cred: &Credentials) -> Result<Option<Token>> {
        let Some(raw) = self.vault.read(name)? else {
            return Ok(None);
        };
        let t: Token = serde_json::from_slice(&raw).map_err(|_| "vault_corrupt")?;
        if t.v != 1
            || !printable(&t.access_token, 2048)
            || t.issued_at <= 0
            || t.expires_at <= t.issued_at
            || t.expires_at > 253402268399
            || t.expires_at - t.issued_at > 86400
        {
            return Err("vault_corrupt".into());
        }
        Ok((t.binding == cred.binding()).then_some(t))
    }
    fn save(&self, name: &str, value: &impl Serialize) -> Result<()> {
        let raw = Zeroizing::new(serde_json::to_vec(value).map_err(|_| "vault_corrupt")?);
        self.vault.write(name, &raw)
    }

    pub fn configure(&self, key: String, secret: String, replace: bool) -> Result<Value> {
        let cred = Credentials {
            v: 1,
            client_id: key,
            client_secret: secret,
        };
        if !cred.valid() {
            return Err("invalid_credentials".into());
        }
        // @rule 프로필 안에서 같은 앱 키를 서로 다른 상품에 중복 등록하지 않는다.
        let mut guard = self.guard.lock().map_err(|_| "lock_failed")?;
        let _group = self.limits.lock(&format!("g-{}", self.profile))?;
        let _profile = self.limits.lock(&self.name)?;
        for other in PRODUCTS {
            if other == self.product {
                continue;
            }
            let name = format!("p-{}.{other}", self.profile);
            match self.read_credentials(&name) {
                Ok(s) if s.client_id == cred.client_id => return Err("duplicate_app_key".into()),
                Err(e) if e.code != "not_configured" => return Err(e),
                _ => {}
            }
        }
        let mut changed = true;
        if self.vault.read(&self.name)?.is_some() {
            if !replace {
                return Err("profile_exists".into());
            }
            let old = self.credentials()?;
            changed = old != cred;
            if changed {
                let name = format!("t-{}", old.key());
                let _token = self.limits.lock(&name)?;
                self.vault.delete(&name)?;
            }
        }
        if changed {
            let _change = self.limits.registration(&self.name, true)?;
            self.save(&self.name, &cred)?;
        }
        *guard = Guard::default();
        Ok(json!({"ok":true,"profile":self.profile,"product":self.product,"configured":true}))
    }

    pub fn migrate(&self, source: &str) -> Result<Value> {
        // @edge 단일 키에 상품을 추정해 붙이지 않는다. 저장과 검증이 끝나야 이전 항목을 지운다.
        if !valid_profile(source) {
            return Err("invalid_profile".into());
        }
        let name = format!("p-{source}");
        let _legacy = self.limits.lock(&name)?;
        let old = self.read_credentials(&name)?;
        self.configure(old.client_id.clone(), old.client_secret.clone(), false)?;
        self.vault.delete(&name)?;
        Ok(json!({"ok":true,"profile":self.profile,"product":self.product,"migrated":true}))
    }

    pub fn forget(&self) -> Result<Value> {
        let _profile = self.limits.lock(&self.name)?;
        let name = format!("t-{}", self.credentials()?.key());
        let _token = self.limits.lock(&name)?;
        self.vault.delete(&name)?;
        let _change = self.limits.registration(&self.name, true)?;
        self.vault.delete(&self.name)?;
        Ok(json!({"ok":true,"profile":self.profile,"product":self.product,"forgotten":true}))
    }

    pub fn stream_key(&self) -> Result<String> {
        let mut guard = self.guard.lock().map_err(|_| "lock_failed")?;
        let _profile = self.limits.lock(&self.name)?;
        Ok(self.bind(&mut guard)?.key())
    }

    pub fn status(&self) -> Result<Value> {
        let mut guard = self.guard.lock().map_err(|_| "lock_failed")?;
        let _profile = self.limits.lock(&self.name)?;
        let cred = self.bind(&mut guard)?;
        let name = format!("t-{}", cred.key());
        let _token = self.limits.lock(&name)?;
        let mut value = describe(self.profile, self.cached(&name, &cred)?.as_ref());
        value["product"] = self.product.into();
        value["configured"] = true.into();
        Ok(value)
    }

    pub fn account_status(&self) -> Result<Value> {
        match self.status() {
            Err(e) if e.code == "not_configured" => Ok(json!({"ok":true,"profile":self.profile,
                "product":self.product,"configured":false})),
            other => other,
        }
    }

    fn issue(&self, cred: &Credentials, name: &str) -> Result<Token> {
        let form = Zeroizing::new(
            form_urlencoded::Serializer::new(String::new())
                .append_pair("client_id", &cred.client_id)
                .append_pair("client_secret", &cred.client_secret)
                .append_pair("grant_type", "client_credentials")
                .append_pair("scope", "login")
                .finish(),
        );
        let headers = Headers::from([(
            "Content-Type".into(),
            "application/x-www-form-urlencoded".into(),
        )]);
        let (start, status, reply) = self.limits.send(&cred.key(), || {
            let start = now_seconds();
            let (status, reply) = self.post.post(TOKEN_PATH, &headers, form.as_bytes())?;
            Ok((start, status, reply))
        })?;
        if status == 429 {
            return Err("issuance_rate_limited".into());
        }
        if status != 200 {
            return Err("issuance_failed".into());
        }
        let token = token_info(&reply, start, now_seconds(), cred.binding())?;
        self.save(name, &token)?;
        Ok(token)
    }

    /// @source https://developers.hanaw.com/guides/authentication
    /// @rule 같은 App Key를 쓰는 프로필은 발급 잠금과 토큰을 공유한다.
    /// @edge 늦게 도착한 401 응답이 새 토큰을 지우지 않도록 거절된 값과 비교한다.
    fn acquire(
        &self,
        force: bool,
        rejected: Option<&str>,
        action: Action,
    ) -> Result<Option<Session>> {
        let mut guard = self.guard.lock().map_err(|_| "lock_failed")?;
        if let Some(reason) = guard.blocked {
            return Err(reason.into());
        }
        let _profile = self.limits.lock(&self.name)?;
        let cred = self.bind(&mut guard)?;
        let name = format!("t-{}", cred.key());
        let _token = self.limits.lock(&name)?;
        let mut cached = self.cached(&name, &cred)?;
        if cached
            .as_ref()
            .is_some_and(|t| Some(t.access_token.as_str()) == rejected)
        {
            self.vault.delete(&name)?;
            cached = None;
            // @edge 새 토큰도 거절되면 같은 배열에서 발급을 반복하지 않는다.
            if matches!(action, Action::Stop) {
                guard.blocked = Some("token_rejected");
            }
        }
        if !matches!(action, Action::Use) {
            return Ok(None);
        }
        let issued = force || state(cached.as_ref(), now_seconds()) != "valid";
        let token = if issued {
            self.issue(&cred, &name)
                .inspect_err(|e| guard.blocked = Some(e.code))?
        } else {
            cached.ok_or("vault_corrupt")?
        };
        Ok(Some(Session {
            identity: guard.identity.clone().ok_or("not_configured")?,
            cred,
            token,
            issued,
        }))
    }

    pub fn session(&self, force: bool, rejected: Option<&str>) -> Result<Session> {
        self.acquire(force, rejected, Action::Use)?
            .ok_or("vault_corrupt".into())
    }
    pub fn invalidate(&self, rejected: &str, stop: bool) -> Result<()> {
        let action = if stop {
            Action::Stop
        } else {
            Action::Invalidate
        };
        self.acquire(false, Some(rejected), action).map(|_| ())
    }
    pub fn token(&self, force: bool) -> Result<Value> {
        let session = self.session(force, None)?;
        let mut data = describe(self.profile, Some(&session.token));
        data["product"] = self.product.into();
        data["issued"] = session.issued.into();
        Ok(data)
    }
}
