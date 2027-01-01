//! Per-process grants. Only digests are retained. A connection can authenticate once.
use crate::{protocol::sha256, Result};
use serde::Deserialize;
use std::{
    collections::{BTreeMap, BTreeSet},
    io::{self, BufRead, IsTerminal, Read},
};
use zeroize::Zeroizing;

#[derive(Default, Clone, Copy)]
pub(super) struct Rights {
    pub read: bool,
    pub order: bool,
    pub fills: bool,
    pub account: bool,
    pub stop: bool,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Client {
    name: String,
    token_sha256: String,
    permissions: Vec<String>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    clients: Vec<Client>,
}

#[derive(Default)]
pub(super) struct Grants(BTreeMap<String, Rights>);

fn valid_hex(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f'))
}

impl Grants {
    pub fn parse(raw: &[u8]) -> Result<Self> {
        let manifest: Manifest = serde_json::from_slice(raw).map_err(|_| "invalid_grants")?;
        if !(1..=64).contains(&manifest.clients.len()) {
            return Err("invalid_grants".into());
        }
        let mut names = BTreeSet::new();
        let mut clients = BTreeMap::new();
        for client in manifest.clients {
            if !(1..=48).contains(&client.name.len())
                || !client
                    .name
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"_-".contains(&b))
                || !names.insert(client.name)
                || !valid_hex(&client.token_sha256)
                || client.permissions.is_empty()
            {
                return Err("invalid_grants".into());
            }
            let mut rights = Rights::default();
            for item in client.permissions {
                let flag = match item.as_str() {
                    "read" => &mut rights.read,
                    "order" => &mut rights.order,
                    "fills" => &mut rights.fills,
                    "account" => &mut rights.account,
                    "stop" => &mut rights.stop,
                    _ => return Err("invalid_grants".into()),
                };
                if std::mem::replace(flag, true) {
                    return Err("invalid_grants".into());
                }
            }
            if (rights.account && !rights.fills)
                || clients.insert(client.token_sha256, rights).is_some()
            {
                return Err("invalid_grants".into());
            }
        }
        Ok(Self(clients))
    }

    pub fn permits_orders(&self) -> bool {
        self.0.values().any(|r| r.order)
    }

    pub fn authenticate(&self, token: &str) -> Result<Rights> {
        if !valid_hex(token) {
            return Err("permission_denied".into());
        }
        self.0
            .get(&sha256(token.as_bytes()))
            .copied()
            .ok_or("permission_denied".into())
    }
}

fn input(limit: u64) -> Result<Zeroizing<String>> {
    let handle = io::stdin();
    if handle.is_terminal() {
        return Err("auth_pipe_required".into());
    }
    let mut line = Zeroizing::new(String::new());
    handle
        .lock()
        .take(limit + 2)
        .read_line(&mut line)
        .map_err(|_| "invalid_auth_input")?;
    if !line.ends_with('\n') || line.trim_end_matches(['\n', '\r']).len() as u64 > limit {
        return Err("invalid_auth_input".into());
    }
    line.pop();
    if line.ends_with('\r') {
        line.pop();
    }
    Ok(line)
}

pub(super) fn load() -> Result<Grants> {
    Grants::parse(input(16384)?.as_bytes())
}

pub(crate) fn read_token() -> Result<Zeroizing<String>> {
    let token = input(64)?;
    if !valid_hex(&token) {
        return Err("invalid_auth_input".into());
    }
    Ok(token)
}
