use super::*;
#[test]
fn normalize_and_validate() {
    assert_eq!(normalize("ＳＫ 하이닉스"), "SK하이닉스");
    assert_eq!(normalize("BRK.B"), "BRKB");
    assert_eq!(normalize("ㅅㅅㅈㅈ"), "\u{1109}\u{1109}\u{110c}\u{110c}");
    assert_eq!(instruments::files().len(), 35);
}

use crate::cache::{Fetch, Metadata, Method, DAY};
use std::{fs, io::Cursor};
use zip::{write::SimpleFileOptions, ZipWriter};

fn stock_zip(name: &str, rows: &[(&str, &str)]) -> Vec<u8> {
    let mut out = ZipWriter::new(Cursor::new(Vec::new()));
    out.start_file(format!("{name}.cod"), SimpleFileOptions::default())
        .unwrap();
    for (symbol, label) in rows {
        let (raw, _, bad) = encoding_rs::EUC_KR.encode(label);
        assert!(!bad);
        let mut line = format!("KR7{symbol}001{symbol}").into_bytes();
        line.extend_from_slice(&raw);
        line.resize(58, b' ');
        line.extend_from_slice(b"\r\n");
        out.write_all(&line).unwrap();
    }
    out.finish().unwrap().into_inner()
}
fn fixture() -> Vec<u8> {
    stock_zip(
        "stkcode",
        &[
            ("005930", "삼성전자"),
            ("005935", "삼성전자우"),
            ("009150", "삼성전기"),
            ("009155", "삼성전기우"),
            ("000660", "SK하이닉스"),
        ],
    )
}
#[test]
fn decode_merge_cp949() {
    let rows = instruments::merge(&[
        (
            "nxtcode".into(),
            stock_zip("nxtcode", &[("005930", "삼성전자")]),
        ),
        ("stkcode".into(), fixture()),
    ])
    .unwrap();
    assert_eq!(rows.len(), 5);
    let r = rows.iter().find(|r| r.quote_symbol == "005930").unwrap();
    assert_eq!(r.name, "삼성전자");
    assert_eq!(r.market_code, "KRX");
    assert_eq!(r.venues.len(), 2);
    assert_eq!(r.order_symbol.as_deref(), Some("KR7005930001"));
}
#[test]
fn reject_wrong_archive() {
    for raw in [
        vec![0; 40],
        stock_zip("../stkcode", &[("005930", "예시")]),
        stock_zip("stkcode", &[("005930", "예시\u{1b}")]),
    ] {
        assert!(instruments::records("stkcode", &raw, |_| Ok(())).is_err())
    }
}
#[test]
fn reject_bad_flags() {
    for vals in [
        vec!["update", "--force"],
        vec!["preview", "--limit", "5"],
        vec!["search", "a", "--limit", "0"],
        vec!["search", "a", "--market", "?"],
    ] {
        assert!(args(&vals.into_iter().map(str::to_owned).collect::<Vec<_>>()).is_err());
    }
}
fn seeded_db() -> rusqlite::Connection {
    let db = rusqlite::Connection::open_in_memory().unwrap();
    db.execute_batch(include_str!("../../schema.sql")).unwrap();
    db.execute("INSERT INTO stamp VALUES(1,0,0,1,'initial')", [])
        .unwrap();
    let raw = fixture();
    for name in instruments::files().keys() {
        db.execute(
            "INSERT INTO archives VALUES(?,?,?,?,?,?)",
            rusqlite::params![name, "v1", "day", raw.len(), raw, 0],
        )
        .unwrap();
    }
    db
}
struct Same {
    log: Vec<Method>,
    fail: bool,
}
impl Fetch for Same {
    fn request(&mut self, n: &str, method: Method) -> Result<(Metadata, Vec<u8>)> {
        self.log.push(method);
        if self.fail && n == "futcode" {
            return Err(Problem::at("master_unavailable", n));
        }
        let raw = fixture();
        let tag = if n == "stkcode" { "second-host" } else { "v1" };
        let body = match method {
            Method::Head => vec![],
            Method::Range => raw[..30].to_owned(),
            Method::Get => panic!("unchanged content"),
        };
        Ok((
            Metadata {
                tag: tag.into(),
                modified: "day".into(),
                size: raw.len(),
            },
            body,
        ))
    }
}
#[test]
fn cooldown_and_mirror() {
    let mut db = seeded_db();
    let mut remote = Same {
        log: vec![],
        fail: false,
    };
    cache::refresh(&mut db, false, &mut remote, || DAY - 1).unwrap();
    assert!(remote.log.is_empty());
    let inputs = instruments::files()
        .keys()
        .map(|s| (s.clone(), fixture()))
        .collect::<Vec<_>>();
    db.execute("UPDATE stamp SET revision=?", [cache::revision(&inputs)])
        .unwrap();
    let summary = cache::refresh(&mut db, false, &mut remote, || DAY).unwrap();
    assert_eq!(summary["head_requests"], 35);
    assert_eq!(summary["header_probes"], 1);
    assert_eq!(summary["downloads"], 0);
    assert_eq!(remote.log.len(), 36);
    assert_eq!(summary["indexed_at"], 0);
}
#[test]
fn fallback_to_complete_index() {
    let mut db = seeded_db();
    let mut remote = Same {
        log: vec![],
        fail: true,
    };
    let state = cache::refresh(&mut db, false, &mut remote, || DAY).unwrap();
    assert_eq!(state["warning"], "master_unavailable");
    assert_eq!(state["stale"], true);
    assert_eq!(state["total"], 1);
}
#[test]
fn rank_and_filter() {
    let db = rusqlite::Connection::open_in_memory().unwrap();
    db.execute_batch(include_str!("../../schema.sql")).unwrap();
    cache::rebuild(&db, &[("stkcode".into(), fixture())]).unwrap();
    let mut f = Filter {
        asset: Some("kr-stock".into()),
        market: Some("KRX".into()),
        limit: 4,
        exact: false,
    };
    for q in [
        "삼성전쟈",
        "삼성잔자",
        "삼전",
        "ㅅㅅㅈㅈ",
        "005930",
        "KR7005930001",
    ] {
        let rows = search(&db, q, &f).unwrap();
        assert_eq!(rows[0]["quote_symbol"], "005930");
        assert!(rows.len() <= 4);
    }
    assert_eq!(search(&db, "삼성전쟈", &f).unwrap().len(), 4);
    f.exact = true;
    assert!(search(&db, "삼성전쟈", &f).unwrap().is_empty());
    assert!(search(&db, "#", &f).is_err());
}
#[test]
fn preview_width() {
    let mut row = json!({"name":"삼성전자","asset":"kr-stock","venues":["KRX","NXT"],"quote_symbol":"005930","order_symbol":"KR7005930003","match":"fuzzy"});
    let normal = preview_line(1, &row, 78);
    assert!(normal.ends_with("유사") && normal.contains("KR7005930003"));
    row["name"] = json!("장기채권 상장지수펀드 ".repeat(7));
    let compact = preview_line(1, &row, 42);
    assert!(
        compact.contains('…') && compact.contains("KRX/NXT 005930") && !compact.contains("주문")
    );
    for width in 1..=140 {
        let line = preview_line(1, &row, width);
        assert!(line.width() <= width);
        assert_eq!(line.contains("005930"), width >= 6);
    }
}
struct Local {
    root: PathBuf,
    update: bool,
}
impl Fetch for Local {
    fn request(&mut self, name: &str, method: Method) -> Result<(Metadata, Vec<u8>)> {
        let raw = fs::read(self.root.join(format!("{name}.cod.zip")))?;
        let meta = Metadata {
            tag: if self.update && name == "etfcode" {
                "v2"
            } else {
                "v1"
            }
            .into(),
            modified: "old".into(),
            size: raw.len(),
        };
        Ok((
            meta,
            match method {
                Method::Get => {
                    if self.update {
                        assert_eq!(name, "etfcode");
                    }
                    raw
                }
                Method::Range => raw[..30].to_owned(),
                Method::Head => vec![],
            },
        ))
    }
}
#[test]
#[ignore = "Used by checks/interop.py with local ZIP fixtures."]
fn local_index() {
    let dir = PathBuf::from(env::var_os("SYMBOL_FIXTURES").unwrap());
    let home = PathBuf::from(env::var_os("SYMBOL_CHECK_DIR").unwrap());
    assert!(!home.join("v1.sqlite3").exists());
    let clock = env::var("SYMBOL_SAMPLE_TIME")
        .unwrap()
        .parse::<i64>()
        .unwrap();
    let mut db = cache::connect(&home, false).unwrap();
    let mut remote = Local {
        root: dir,
        update: false,
    };
    let first = cache::refresh(&mut db, false, &mut remote, || clock).unwrap();
    assert_eq!(first["downloads"], 35);
    let later = cache::refresh(&mut db, false, &mut remote, || clock + DAY - 1).unwrap();
    assert_eq!(later["head_requests"], 0);
}

#[test]
#[ignore = "Used by checks/interop.py after replacing one ZIP fixture."]
fn local_update() {
    let root = PathBuf::from(env::var_os("SYMBOL_FIXTURES").unwrap());
    let home = PathBuf::from(env::var_os("SYMBOL_CHECK_DIR").unwrap());
    let clock = env::var("SYMBOL_SAMPLE_TIME")
        .unwrap()
        .parse::<i64>()
        .unwrap()
        + DAY;
    let mut db = cache::connect(&home, false).unwrap();
    let mut remote = Local { root, update: true };
    let update = cache::refresh(&mut db, false, &mut remote, || clock).unwrap();
    assert_eq!(update["head_requests"], 35);
    assert_eq!(update["header_probes"], 1);
    assert_eq!(update["downloads"], 1);
    let later = cache::refresh(&mut db, false, &mut remote, || clock + DAY - 1).unwrap();
    assert_eq!(later["head_requests"], 0);
    assert_eq!(later["downloads"], 0);
}
