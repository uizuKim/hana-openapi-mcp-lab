use crate::{
    instruments::{Record, ALIASES},
    Result,
};
use rusqlite::{params_from_iter, types::Value as Param, Connection};
use serde_json::{json, Value};
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::OnceLock,
};
use unicode_normalization::UnicodeNormalization;

const SQL: &str = include_str!("../../candidates.sql");
const KINDS: [&str; 7] = [
    "quote_symbol",
    "name",
    "order_symbol",
    "stream_key",
    "name_en",
    "alias",
    "initials",
];
const FUZZY: &str = "((substr(t.term,1,1) IN (?2,?3) AND t.n BETWEEN ?4 AND ?5)
    OR (substr(t.term,2,1) IN (?2,?3) AND t.n BETWEEN ?4 AND ?5))";
const FORDER: &str = "(substr(t.term,1,2)=?6) DESC, (substr(t.term,2,2)=?7) DESC, abs(t.n-?8), ";

pub fn normalize(text: &str) -> String {
    text.nfkc()
        .flat_map(char::to_uppercase)
        .filter(|c| {
            c.is_ascii_uppercase()
                || c.is_ascii_digit()
                || matches!(*c,'가'..='힣'|'\u{1100}'..='\u{1112}')
        })
        .collect()
}
fn initials(text: &str) -> String {
    text.chars()
        .map(|c| {
            if ('가'..='힣').contains(&c) {
                char::from_u32(0x1100 + (c as u32 - 0xac00) / 588).unwrap_or(c)
            } else {
                c
            }
        })
        .collect()
}

pub fn terms(r: &Record) -> BTreeMap<String, i64> {
    static NAMES: OnceLock<BTreeMap<String, Vec<String>>> = OnceLock::new();
    let mut result = BTreeMap::new();
    let input = [
        Some(r.quote_symbol.as_str()),
        Some(&r.name),
        r.order_symbol.as_deref(),
        r.stream_key.as_deref(),
        r.name_en.as_deref(),
    ];
    for (kind, value) in input.into_iter().enumerate() {
        if let Some(v) = value {
            let t = normalize(v);
            if !t.is_empty() {
                result.entry(t).or_insert(kind as i64);
            }
        }
    }
    if r.asset == "kr-stock" {
        let aliases = NAMES.get_or_init(|| serde_json::from_str(ALIASES).expect("alias list"));
        if let Some(values) = aliases.get(&r.quote_symbol) {
            for v in values {
                let a = normalize(v);
                result.entry(a.clone()).or_insert(5);
                result.entry(initials(&a)).or_insert(6);
            }
        }
    }
    let name = normalize(&r.name);
    if !name.is_empty() {
        result.entry(initials(&name)).or_insert(6);
    }
    result
}

fn distance(a: &[char], b: &[char]) -> i64 {
    if a == b {
        return 0;
    }
    let mut prev: Vec<i64> = (0..=b.len() as i64).collect();
    let mut before = vec![0; b.len() + 1];
    let mut cur = before.clone();
    for (i, &x) in a.iter().enumerate() {
        cur[0] = (i + 1) as i64;
        for (j, &y) in b.iter().enumerate() {
            let mut m = (prev[j + 1] + 1)
                .min(cur[j] + 1)
                .min(prev[j] + i64::from(x != y));
            if i > 0 && j > 0 && x == b[j - 1] && y == a[i - 1] {
                m = m.min(before[j - 1] + 1)
            }
            cur[j + 1] = m;
        }
        std::mem::swap(&mut prev, &mut before);
        std::mem::swap(&mut cur, &mut prev);
    }
    prev[b.len()]
}

/// @rule 점수는 검색 순위만 결정한다. 한글 오타는 초성·중성·종성 차이로 한 번 더 비교한다.
fn score(q: &str, term: &str, kind: i64, priority: i64) -> Option<(i64, &'static str)> {
    if q == term {
        return Some((1000 - kind, "exact"));
    }
    let n = q.chars().count();
    let m = term.chars().count();
    let mut penalty = (m.saturating_sub(n) as i64 * 2).min(40) + kind;
    if matches!(priority, 5..=7) && kind == 1 {
        penalty += 20
    }
    if priority == 8 {
        penalty += 24
    }
    if term.starts_with(q) {
        return Some((950 - penalty, "prefix"));
    }
    if let Some(pos) = term.find(q) {
        return Some((
            840 - penalty - (term[..pos].chars().count() as i64).min(30),
            "contains",
        ));
    }
    if !(2..=32).contains(&n) || n > m + 2 {
        return None;
    }
    let a: Vec<_> = q.chars().collect();
    let mut b: Vec<_> = term.chars().collect();
    if m > n && matches!(kind, 1 | 4 | 5 | 6) && n >= 3 && distance(&a, &b[..n]) == 1 {
        b.truncate(n)
    }
    if b.len() > n + 2 {
        return None;
    }
    let d = distance(&a, &b);
    if d > if n < 5 { 1 } else { 2 } {
        return None;
    }
    let jd = distance(
        &q.nfd().collect::<Vec<_>>(),
        &b.iter().copied().nfd().collect::<Vec<_>>(),
    );
    if n == 2 && (m < 2 || jd > 1) {
        return None;
    }
    Some((760 - 50 * d - (jd * 12).min(80) - penalty, "fuzzy"))
}

#[derive(Debug)]
pub struct Filter {
    pub asset: Option<String>,
    pub market: Option<String>,
    pub exact: bool,
    pub limit: usize,
}

#[derive(PartialEq, Eq, PartialOrd, Ord)]
struct Hit {
    negative: i64,
    priority: i64,
    kind: i64,
    id: i64,
    term: String,
    reason: &'static str,
}
struct Candidates<'a> {
    db: &'a Connection,
    filter: &'a Filter,
    q: &'a str,
    hits: BTreeMap<i64, Hit>,
}
impl Candidates<'_> {
    fn enough(&self) -> bool {
        self.hits.values().filter(|v| v.priority != 8).count() >= self.filter.limit
    }
    fn add(&mut self, clause: &str, args: Vec<Param>, order: &str, limit: usize) -> Result<()> {
        let mut params = vec![Param::Integer(limit as i64)];
        params.extend(args);
        let mut filters = String::new();
        if let Some(asset) = &self.filter.asset {
            params.push(asset.clone().into());
            filters.push_str(&format!(" AND i.asset=?{}", params.len()));
        }
        if let Some(market) = &self.filter.market {
            params.push(format!(",{market},").into());
            filters.push_str(&format!(" AND instr(i.venues,?{})>0", params.len()));
        }
        let join = if filters.is_empty() {
            ""
        } else {
            "JOIN instrument i ON i.id=t.id"
        };
        let sql = SQL
            .replace("/*JOIN*/", join)
            .replace("/*MATCH*/", clause)
            .replace("/*FILTER*/", &filters)
            .replace("/*ORDER*/", order);
        let mut stmt = self.db.prepare_cached(&sql)?;
        let mut rows = stmt.query(params_from_iter(params))?;
        while let Some(row) = rows.next()? {
            let term: String = row.get(0)?;
            let id = row.get(1)?;
            let kind = row.get(2)?;
            let priority = row.get(3)?;
            if let Some((points, reason)) = score(self.q, &term, kind, priority) {
                let hit = Hit {
                    negative: -points,
                    priority,
                    kind,
                    id,
                    term,
                    reason,
                };
                if self.hits.get(&id).is_none_or(|prev| &hit < prev) {
                    self.hits.insert(id, hit);
                }
            }
        }
        Ok(())
    }
}

pub fn search(db: &Connection, query: &str, f: &Filter) -> Result<Vec<Value>> {
    let q = normalize(query);
    let chars: Vec<char> = q.chars().collect();
    let n = chars.len();
    if query.chars().count() > 128 || !(1..=64).contains(&n) {
        return Err("invalid_query".into());
    }
    if !(1..=100).contains(&f.limit) {
        return Err("invalid_limit".into());
    }
    let mut c = Candidates {
        db,
        filter: f,
        q: &q,
        hits: BTreeMap::new(),
    };
    let limit = (f.limit * 4).max(48);
    c.add("t.term=?2", vec![q.clone().into()], "", limit)?;
    if !f.exact && !c.enough() {
        c.add(
            "t.term>=?2 AND t.term<?3",
            vec![q.clone().into(), format!("{q}\u{ffff}").into()],
            "t.n, ",
            limit,
        )?;
    }
    if !f.exact && !c.enough() && n >= 2 {
        let clause = if n >= 3
            && db.query_row("PRAGMA user_version", [], |r| r.get::<_, i64>(0))? == 1
        {
            r#"instr(t.term,?2)>1 AND t.id IN (SELECT rowid FROM fragments WHERE fragments MATCH ('"'||substr(?2,1,3)||'"'))"#
        } else {
            "instr(t.term,?2)>1"
        };
        c.add(clause, vec![q.clone().into()], "t.n, ", limit)?;
    }
    if !f.exact && !c.enough() && (2..=32).contains(&n) {
        c.add(
            FUZZY,
            vec![
                chars[0].to_string().into(),
                chars[1].to_string().into(),
                ((n as i64 - 2).max(2)).into(),
                ((n + 5) as i64).into(),
                chars[..2].iter().collect::<String>().into(),
                chars[1..n.min(3)].iter().collect::<String>().into(),
                (n as i64).into(),
            ],
            FORDER,
            600,
        )?;
    }
    let mut hits: Vec<_> = c.hits.into_values().collect();
    hits.sort();
    let mut names = BTreeSet::new();
    let mut result = vec![];
    let mut stmt = db.prepare_cached("SELECT payload FROM instrument WHERE id=?")?;
    for hit in hits {
        let payload: String = stmt.query_row([hit.id], |r| r.get(0))?;
        let mut row: Value = serde_json::from_str(&payload).map_err(|_| "invalid_cache")?;
        let name = row["name"].as_str().ok_or("invalid_cache")?.to_owned();
        if hit.priority == 8 && (hit.kind != 0 || hit.reason != "exact") && names.contains(&name) {
            continue;
        }
        names.insert(name);
        row["score"] = json!(-hit.negative);
        row["matched_by"] = json!(KINDS.get(hit.kind as usize).ok_or("invalid_cache")?);
        row["match"] = json!(hit.reason);
        result.push(row);
        if result.len() == f.limit {
            break;
        }
    }
    Ok(result)
}
