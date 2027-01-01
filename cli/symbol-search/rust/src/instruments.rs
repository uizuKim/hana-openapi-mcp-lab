use crate::{Problem, Result};
use serde::{Deserialize, Serialize};
use std::{
    collections::{BTreeMap, BTreeSet},
    io::{Cursor, Read},
    sync::OnceLock,
};

pub const MAX_ZIP: usize = 8 * 1024 * 1024;
pub const MAX_TEXT: usize = 40 * 1024 * 1024;
pub const SOURCES: &str = include_str!("../../sources.json");
pub const ALIASES: &str = include_str!("../../aliases.json");
pub const ASSETS: [&str; 9] = [
    "kr-stock",
    "global-stock",
    "kr-etf",
    "kr-index",
    "fx",
    "global-future",
    "kr-future",
    "kr-option",
    "indicator",
];
pub fn files() -> &'static BTreeMap<String, String> {
    static FILES: OnceLock<BTreeMap<String, String>> = OnceLock::new();
    FILES.get_or_init(|| {
        let groups: BTreeMap<String, Vec<String>> =
            serde_json::from_str(SOURCES).expect("source registry");
        groups
            .into_iter()
            .flat_map(|(kind, files)| files.into_iter().map(move |f| (f, kind.clone())))
            .collect()
    })
}

#[derive(Serialize, Deserialize, Clone, Default, Debug)]
pub struct Record {
    pub asset: String,
    pub market_code: String,
    pub market_name: String,
    pub venues: BTreeSet<String>,
    pub quote_symbol: String,
    pub order_symbol: Option<String>,
    pub stream_key: Option<String>,
    pub name: String,
    pub name_en: Option<String>,
    pub product: String,
}
impl Record {
    pub fn priority(&self) -> usize {
        ASSETS.iter().position(|k| *k == self.asset).unwrap_or(8)
    }
}

fn unpack(source: &str, raw: &[u8]) -> Result<Vec<u8>> {
    let bad = || Problem::at("invalid_archive", source);
    if !files().contains_key(source) || raw.is_empty() || raw.len() > MAX_ZIP {
        return Err(bad());
    }
    let mut archive = zip::ZipArchive::new(Cursor::new(raw)).map_err(|_| bad())?;
    if archive.len() != 1 {
        return Err(bad());
    }
    let f = archive.by_index(0).map_err(|_| bad())?;
    if f.name().map_err(|_| bad())? != format!("{source}.cod")
        || f.is_symlink()
        || f.encrypted()
        || !matches!(
            f.compression(),
            zip::CompressionMethod::Stored | zip::CompressionMethod::Deflated
        )
        || !(1..=MAX_TEXT as u64).contains(&f.size())
    {
        return Err(bad());
    }
    let n = f.size() as usize;
    let mut bytes = Vec::with_capacity(n);
    f.take(MAX_TEXT as u64 + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| bad())?;
    if bytes.len() != n {
        return Err(bad());
    }
    Ok(bytes)
}

fn field(line: &[u8], from: usize, to: usize, required: bool) -> Result<String> {
    let bytes = line.get(from..to).ok_or("invalid_record")?;
    let text = encoding_rs::EUC_KR
        .decode_without_bom_handling_and_without_replacement(bytes)
        .ok_or("invalid_record")?;
    let v = text.trim();
    if (required&&v.is_empty())||v.chars().any(|c|c.is_control()||matches!(c,'\u{200b}'..='\u{200f}'|'\u{202a}'..='\u{202e}'|'\u{2066}'..='\u{2069}'|'\u{feff}')){
        return Err("invalid_record".into())
    }
    Ok(v.to_owned())
}

fn alnum(s: &str) -> bool {
    !s.is_empty()
        && s.bytes()
            .all(|c| c.is_ascii_digit() || c.is_ascii_uppercase())
}

/// @source https://developers.hanaw.com/apis/symbol-master
/// @field quote_symbol (string)
/// @official 단축코드
/// @field order_symbol (string)
/// @official 표준종목코드
/// @rule CP949 바이트 경계에서 각 필드를 자른다. 숫자로 변환하면 선행 0이 사라진다.
fn parse(source: &str, kind: &str, line: &[u8]) -> Result<Record> {
    let f = |a, b| field(line, a, b, true);
    let english = |a, b| field(line, a, b, false).map(|v| (!v.is_empty()).then_some(v));
    let mut r = Record {
        asset: kind.into(),
        market_code: "KRX".into(),
        ..Record::default()
    };
    match kind {
        "market" => {
            r.market_code = f(0, 2)?;
            r.name = f(2, 50)?;
            return Ok(r);
        }
        "kr-stock" => {
            r.order_symbol = Some(f(0, 12)?);
            r.quote_symbol = f(12, 18)?;
            r.name = f(18, 58)?;
            if source == "nxtcode" {
                r.market_code = "NXT".into()
            }
        }
        "kr-etf" => {
            r.quote_symbol = f(0, 6)?;
            r.name = f(7, 47)?;
        }
        "kr-index" => {
            r.market_code = match source {
                "kspicode" => "KOSPI",
                "ksdicode" => "KOSDAQ",
                _ => "KRX",
            }
            .into();
            r.quote_symbol = f(0, 3)?;
            r.name = f(3, 43)?;
        }
        "kr-future" | "kr-option" => {
            r.quote_symbol = f(0, 8)?;
            r.order_symbol = Some(f(8, 20)?);
            r.name = f(20, if source == "cfutcode" { 60 } else { 50 })?;
        }
        "global-stock" => {
            r.quote_symbol = f(0, 16)?;
            r.market_code = f(16, 18)?;
            r.name = f(18, 82)?;
            r.name_en = english(82, 146)?;
        }
        "global-future" => {
            // @edge 해외선물의 시세용 코드와 주문용 코드는 각각 원본에서 읽는다.
            r.order_symbol = Some(f(0, 15)?);
            r.quote_symbol = f(15, 30)?;
            r.name_en = Some(f(30, 80)?);
            r.market_code = f(169, 179)?;
            r.name = f(534, 634)?;
        }
        "indicator" => {
            r.quote_symbol = f(2, 18)?;
            r.name = f(18, 66)?;
            r.name_en = english(66, 114)?;
            if line.starts_with(b"51") && alnum(&r.quote_symbol) {
                r.asset = "fx".into();
                r.market_code = "FX".into();
            } else {
                r.market_code = "INDICATOR".into()
            }
        }
        _ => return Err("invalid_source".into()),
    }
    let expected = match kind {
        "kr-stock" | "kr-etf" => 6,
        "kr-index" => 3,
        "kr-future" | "kr-option" => 8,
        _ => 0,
    };
    if (expected > 0 && (r.quote_symbol.len() != expected || !alnum(&r.quote_symbol)))
        || !r.quote_symbol.is_ascii()
        || !alnum(&r.market_code)
        || r.order_symbol.as_ref().is_some_and(|v| !v.is_ascii())
    {
        return Err(Problem::at("invalid_record", source));
    }
    r.stream_key = if r.asset == "indicator" || matches!(source, "vfutcode" | "xfutcode") {
        None
    } else if kind == "global-stock" {
        Some(format!("{}{}", r.market_code, r.quote_symbol))
    } else {
        Some(r.quote_symbol.clone())
    };
    Ok(r)
}

pub fn records(
    source: &str,
    raw: &[u8],
    mut consume: impl FnMut(Record) -> Result<()>,
) -> Result<()> {
    let bytes = unpack(source, raw)?;
    let kind = &files()[source];
    let mut count = 0;
    for line in bytes.split(|&b| b == b'\n') {
        let line = line.strip_suffix(b"\r").unwrap_or(line);
        if line.is_empty() {
            continue;
        }
        count += 1;
        if count > 200000 {
            return Err(Problem::at("invalid_archive", source));
        }
        consume(parse(source, kind, line)?)?;
    }
    if count == 0 {
        return Err(Problem::at("invalid_archive", source));
    }
    Ok(())
}

type Identity = (String, String, String);
#[derive(Default)]
struct Groups {
    rows: BTreeMap<Identity, (u8, Record)>,
    markets: BTreeMap<String, String>,
}
impl Groups {
    fn add(&mut self, source: &str, mut r: Record) -> Result<()> {
        if r.asset == "market" {
            self.markets.insert(r.market_code, r.name);
            return Ok(());
        }
        let venue = r.market_code.clone();
        let is_etf = r.asset == "kr-etf";
        let (id, mut rank) = match r.asset.as_str() {
            "kr-stock" | "kr-etf" => (
                ("equity".to_string(), String::new(), r.quote_symbol.clone()),
                match source {
                    "stkcode" => 0,
                    "nxtcode" => 1,
                    _ => 2,
                },
            ),
            "kr-future" | "kr-option" => (
                (
                    r.asset.clone(),
                    venue.clone(),
                    r.order_symbol.clone().ok_or("invalid_record")?,
                ),
                u8::from(source.starts_with("ex") || source.starts_with("erx")),
            ),
            _ => ((r.asset.clone(), venue.clone(), r.quote_symbol.clone()), 0),
        };
        if let Some((prev_rank, prev)) = self.rows.get(&id) {
            if r.quote_symbol != prev.quote_symbol
                || (r.order_symbol.is_some()
                    && prev.order_symbol.is_some()
                    && r.order_symbol != prev.order_symbol)
            {
                return Err(Problem::at("conflicting_symbols", source));
            }
            if rank >= *prev_rank {
                r = prev.clone();
                rank = *prev_rank;
            }
            if is_etf || prev.asset == "kr-etf" {
                r.asset = "kr-etf".into()
            }
            r.venues = prev.venues.clone();
        }
        r.venues.insert(venue);
        self.rows.insert(id, (rank, r));
        Ok(())
    }
}
pub fn merge(inputs: &[(String, Vec<u8>)]) -> Result<Vec<Record>> {
    let mut groups = Groups::default();
    for (source, raw) in inputs {
        records(source, raw, |r| groups.add(source, r))?;
    }
    Ok(groups
        .rows
        .into_values()
        .map(|(_, mut row)| {
            row.market_name = if row.asset == "global-stock" {
                groups
                    .markets
                    .get(&row.market_code)
                    .unwrap_or(&row.market_code)
                    .clone()
            } else {
                row.market_code.clone()
            };
            row.product = match row.asset.as_str() {
                "kr-future" | "kr-option" => "210",
                "global-future" => "220",
                _ => "010",
            }
            .into();
            row
        })
        .collect())
}
