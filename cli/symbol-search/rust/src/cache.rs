use crate::{
    instruments::{files, merge, records, ALIASES, MAX_TEXT, MAX_ZIP, SOURCES},
    search::terms,
    Problem, Result,
};
use reqwest::{
    blocking::Client,
    header::{CONTENT_LENGTH, CONTENT_RANGE, ETAG, LAST_MODIFIED},
    redirect::Policy,
};
use ring::digest::{digest, Context, SHA256};
use rusqlite::{params, Connection, OpenFlags, OptionalExtension, TransactionBehavior};
use serde_json::{json, Value};
use std::{io::Read, path::Path, time::Duration};

pub const DAY: i64 = 86400;
const SCHEMA: &str = include_str!("../../schema.sql");
const HOST: &str = "https://developers.hanaw.com/master";

pub fn connect(directory: &Path, offline: bool) -> Result<Connection> {
    let path = crate::cache_guard::prepare_cache(directory, !offline).map_err(|e| {
        if e.kind() == std::io::ErrorKind::NotFound {
            "cache_missing"
        } else {
            "unsafe_cache"
        }
    })?;
    let flags = if offline {
        OpenFlags::SQLITE_OPEN_READ_ONLY
    } else {
        OpenFlags::SQLITE_OPEN_READ_WRITE
    };
    let db = Connection::open_with_flags(
        path,
        flags | OpenFlags::SQLITE_OPEN_NO_MUTEX | OpenFlags::SQLITE_OPEN_NOFOLLOW,
    )?;
    db.busy_timeout(Duration::from_secs(240))?;
    db.execute_batch("PRAGMA trusted_schema=OFF; PRAGMA temp_store=MEMORY;")?;
    if !offline {
        db.execute_batch(SCHEMA)?;
    }
    Ok(db)
}

#[derive(Debug, Clone)]
pub struct Metadata {
    pub tag: String,
    pub modified: String,
    pub size: usize,
}
impl Metadata {
    fn same(&self, other: &Self) -> bool {
        if self.size != other.size {
            return false;
        }
        if !self.tag.is_empty() && !other.tag.is_empty() {
            self.tag == other.tag
        } else {
            !self.modified.is_empty() && self.modified == other.modified
        }
    }
}

#[derive(PartialEq, Eq, Debug, Clone, Copy)]
pub enum Method {
    Head,
    Range,
    Get,
}
pub trait Fetch {
    fn request(&mut self, source: &str, method: Method) -> Result<(Metadata, Vec<u8>)>;
}
#[derive(Default)]
pub struct Remote(Option<Client>);
impl Fetch for Remote {
    fn request(&mut self, source: &str, method: Method) -> Result<(Metadata, Vec<u8>)> {
        // @source https://developers.hanaw.com/apis/symbol-master
        // @rule 정해진 파일만 다운로드한다. 다른 호스트로 이동하거나 ZIP을 디스크에 풀지 않는다.
        if !files().contains_key(source) {
            return Err("invalid_source".into());
        }
        let unavailable = || Problem::at("master_unavailable", source);
        let missing = || Problem::at("metadata_unavailable", source);
        if self.0.is_none() {
            self.0 = Some(
                Client::builder()
                    .https_only(true)
                    .no_proxy()
                    .redirect(Policy::none())
                    .connect_timeout(Duration::from_secs(6))
                    .timeout(Duration::from_secs(12))
                    .retry(reqwest::retry::never())
                    .build()
                    .map_err(|_| unavailable())?,
            );
        }
        let c = self.0.as_ref().ok_or_else(unavailable)?;
        let url = format!("{HOST}/{source}.cod.zip");
        let req = match method {
            Method::Head => c.head(url),
            Method::Get => c.get(url),
            Method::Range => c.get(url).header("Range", "bytes=0-29"),
        };
        let response = req
            .header("Accept-Encoding", "identity")
            .send()
            .map_err(|_| unavailable())?;
        let probe = method == Method::Range;
        if response.status() != if probe { 206 } else { 200 } {
            return Err(unavailable());
        }
        let hdr = |field: reqwest::header::HeaderName| {
            response
                .headers()
                .get(field)
                .and_then(|v| v.to_str().ok())
                .unwrap_or("")
                .trim()
        };
        let mut size = hdr(CONTENT_LENGTH)
            .parse::<usize>()
            .map_err(|_| missing())?;
        if probe {
            if size != 30 {
                return Err(missing());
            }
            size = hdr(CONTENT_RANGE)
                .strip_prefix("bytes 0-29/")
                .ok_or_else(missing)?
                .parse()
                .map_err(|_| missing())?;
        }
        let meta = Metadata {
            size,
            tag: hdr(ETAG).into(),
            modified: hdr(LAST_MODIFIED).into(),
        };
        if !(1..=MAX_ZIP).contains(&size) || (meta.tag.is_empty() && meta.modified.is_empty()) {
            return Err(missing());
        }
        let mut body = vec![];
        if method != Method::Head {
            let expected = if probe { 30 } else { size };
            response
                .take(expected as u64 + 1)
                .read_to_end(&mut body)
                .map_err(|_| unavailable())?;
            if body.len() != expected {
                return Err(Problem::at("incomplete_download", source));
            }
        }
        Ok((meta, body))
    }
}

/// @edge 서버별 수정 시각 차이로 ETag가 달라질 수 있어 CRC32와 원본 크기를 비교한다.
fn fingerprint(raw: &[u8], source: &str) -> Result<(u32, u32)> {
    let missing = || Problem::at("metadata_unavailable", source);
    if raw.len() < 30 || !raw.starts_with(b"PK\x03\x04") || raw[6] & 9 != 0 {
        return Err(missing());
    }
    let crc = u32::from_le_bytes(raw[14..18].try_into().map_err(|_| missing())?);
    let size = u32::from_le_bytes(raw[22..26].try_into().map_err(|_| missing())?);
    if !(1..=MAX_TEXT).contains(&(size as usize)) {
        return Err(missing());
    }
    Ok((crc, size))
}

fn sync_file(
    db: &Connection,
    source: &str,
    remote: &mut impl Fetch,
    clock: &impl Fn() -> i64,
) -> Result<(i64, i64, i64)> {
    let prior = db
        .query_row(
            "SELECT etag,modified,size,checked FROM archives WHERE source=?",
            [source],
            |r| {
                Ok((
                    Metadata {
                        tag: r.get(0)?,
                        modified: r.get(1)?,
                        size: r.get(2)?,
                    },
                    r.get::<_, i64>(3)?,
                ))
            },
        )
        .optional()?;
    let mut expected = None;
    if let Some((old, checked)) = prior {
        if checked > clock() {
            return Err(Problem::at("clock_changed", source));
        }
        if clock().saturating_sub(checked) < DAY {
            return Ok((0, 0, 0));
        }
        let (current, _) = remote.request(source, Method::Head)?;
        if old.same(&current) {
            db.execute(
                "UPDATE archives SET checked=? WHERE source=?",
                params![clock(), source],
            )?;
            return Ok((1, 0, 0));
        }
        let (meta, header) = remote.request(source, Method::Range)?;
        let previous: Vec<u8> = db.query_row(
            "SELECT substr(body,1,30) FROM archives WHERE source=?",
            [source],
            |r| r.get(0),
        )?;
        let signature = fingerprint(&header, source)?;
        if fingerprint(&previous, source)? == signature {
            db.execute(
                "UPDATE archives SET etag=?,modified=?,size=?,checked=? WHERE source=?",
                params![meta.tag, meta.modified, meta.size, clock(), source],
            )?;
            return Ok((1, 1, 0));
        }
        expected = Some(signature);
    }
    let (meta, raw) = remote.request(source, Method::Get)?;
    if let Some(signature) = expected {
        if fingerprint(&raw, source)? != signature {
            return Err(Problem::at("source_changed_during_update", source));
        }
    }
    records(source, &raw, |_| Ok(()))?;
    db.execute(
        "INSERT OR REPLACE INTO archives VALUES(?,?,?,?,?,?)",
        params![source, meta.tag, meta.modified, meta.size, raw, clock()],
    )?;
    let n = i64::from(expected.is_some());
    Ok((n, n, 1))
}

pub(crate) fn revision(files: &[(String, Vec<u8>)]) -> String {
    let mut hasher = Context::new(&SHA256);
    hasher.update(b"hana-symbol-v1.2\n");
    for config in [ALIASES, SOURCES] {
        hasher.update(config.replace("\r\n", "\n").as_bytes());
    }
    for (source, data) in files {
        hasher.update(source.as_bytes());
        hasher.update(digest(&SHA256, data).as_ref());
    }
    hasher
        .finish()
        .as_ref()
        .iter()
        .map(|v| format!("{v:02x}"))
        .collect()
}

pub(crate) fn rebuild(db: &Connection, files: &[(String, Vec<u8>)]) -> Result<usize> {
    let rows = merge(files)?;
    if rows.is_empty() {
        return Err("empty_index".into());
    }
    db.execute_batch("DELETE FROM terms; DELETE FROM instrument;")?;
    let mut instruments = db.prepare("INSERT INTO instrument VALUES(?,?,?,?)")?;
    let mut indices = db.prepare("INSERT INTO terms VALUES(?,?,?,?,?)")?;
    let mut term_rows = vec![];
    for (idx, r) in rows.iter().enumerate() {
        let venues = format!(
            ",{},",
            r.venues.iter().cloned().collect::<Vec<_>>().join(",")
        );
        let data = serde_json::to_string(r).map_err(|_| "invalid_record")?;
        instruments.execute(params![idx + 1, r.asset, venues, data])?;
        for (t, k) in terms(r) {
            let len = t.chars().count();
            term_rows.push((t, idx + 1, k, r.priority(), len));
        }
    }
    term_rows.sort_unstable();
    for term in term_rows {
        indices.execute(term)?;
    }
    // @rule 기본 색인과 FTS5 색인은 같은 트랜잭션에서 교체한다.
    db.execute_batch(include_str!("../../fragments.sql"))?;
    Ok(rows.len())
}

fn status(db: &Connection, now: i64) -> Result<Option<Value>> {
    Ok(db.query_row("SELECT checked,indexed,total FROM stamp WHERE id=1",[],|row|{
        let checked=row.get::<_,i64>(0)?;
        Ok(json!({"checked_at":checked,"indexed_at":row.get::<_,i64>(1)?,"total":row.get::<_,usize>(2)?,
            "files":files().len(),"next_check_at":checked.saturating_add(DAY),"stale":!(0..DAY).contains(&now.saturating_sub(checked)),
            "head_requests":0,"header_probes":0,"downloads":0}))
    }).optional()?)
}

/// @rule 저장소를 잠근 뒤 마지막 확인 시각을 다시 읽는다. 수동 갱신과 첫 검색은 같은 24시간을 쓴다.
pub fn refresh(
    db: &mut Connection,
    offline: bool,
    remote: &mut impl Fetch,
    clock: impl Fn() -> i64,
) -> Result<Value> {
    let prev = status(db, clock())?;
    if offline || prev.as_ref().is_some_and(|r| r["stale"] == false) {
        return prev.ok_or_else(|| "cache_missing".into());
    }
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    let prev = status(&tx, clock())?;
    if prev.as_ref().is_some_and(|r| r["stale"] == false) {
        tx.commit()?;
        return prev.ok_or_else(|| "cache_missing".into());
    }
    let (mut headers, mut probes, mut downloads) = (0, 0, 0);
    for source in files().keys() {
        match sync_file(&tx, source, remote, &clock) {
            Ok((h, p, d)) => {
                headers += h;
                probes += p;
                downloads += d;
            }
            Err(e) => {
                tx.commit()?;
                if let Some(mut v) = prev {
                    v["head_requests"] = json!(headers);
                    v["header_probes"] = json!(probes);
                    v["downloads"] = json!(downloads);
                    v["warning"] = json!(e.code);
                    v["source"] = json!(e.source);
                    return Ok(v);
                }
                return Err(e);
            }
        }
    }
    let mut inputs = vec![];
    {
        let mut q = tx.prepare("SELECT source,body FROM archives ORDER BY source")?;
        let mut rows = q.query([])?;
        while let Some(row) = rows.next()? {
            let source: String = row.get(0)?;
            if files().contains_key(&source) {
                inputs.push((source, row.get::<_, Vec<u8>>(1)?));
            }
        }
    }
    let rev = revision(&inputs);
    let existing = tx
        .query_row(
            "SELECT indexed,total FROM stamp WHERE id=1 AND revision=?",
            [&rev],
            |r| Ok((r.get::<_, i64>(0)?, r.get::<_, usize>(1)?)),
        )
        .optional()?;
    let (indexed, count) = if let Some(t) = existing {
        t
    } else {
        let n = rebuild(&tx, &inputs)?;
        (clock(), n)
    };
    tx.execute(
        "INSERT OR REPLACE INTO stamp VALUES(1,?,?,?,?)",
        params![clock(), indexed, count, rev],
    )?;
    tx.commit()?;
    let mut v = status(db, clock())?.ok_or("cache_missing")?;
    v["head_requests"] = json!(headers);
    v["header_probes"] = json!(probes);
    v["downloads"] = json!(downloads);
    Ok(v)
}
