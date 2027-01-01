//! 차트 요약
//!
//! @source https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-daily  getDomesticStockCandleDaily  (2026-12-28)
//! @field candles[].high_price (string)
//! @official 고가(원).
//! @field candles[].low_price (string)
//! @official 저가(원).
//! @field candles[].accumulated_volume (string)
//! @official 누적거래량(주).
//! @rule KRX 수정주가 일봉에서 최고가·최저가와 최대 거래량을 기록한 날짜를 모두 찾습니다.
//! @edge 동률이면 날짜순으로 보여 줍니다. 서버에서 조회할 때는 당일 일봉을 제외합니다.
use super::{json, Quotes, R, V};
use chrono::{DateTime, FixedOffset};

use std::collections::BTreeMap;

fn date_key(x: &str) -> R<&str> {
    if x.len() != 8
        || !x.bytes().all(|b| b.is_ascii_digit())
        || x.starts_with("0000")
        || chrono::NaiveDate::parse_from_str(x, "%Y%m%d").is_err()
    {
        return Err("invalid_date");
    }
    Ok(x)
}
fn by_date<'a>(rows: &'a V, cutoff: &str) -> R<BTreeMap<&'a str, &'a V>> {
    let mut out = BTreeMap::new();
    for row in rows.as_array().ok_or("invalid_data")? {
        let key = date_key(row["date"].as_str().ok_or("invalid_date")?)?;
        if cutoff != "AUTO" && key > cutoff {
            continue;
        }
        if out.insert(key, row).is_some() {
            return Err("duplicate_date");
        }
    }
    Ok(out)
}

fn number(v: &V) -> R<i64> {
    let s = v.as_str().ok_or("invalid_number")?;
    let digits = s.strip_prefix(['+', '-']).unwrap_or(s);
    if digits.len() > 15 || !digits.bytes().all(|b| b.is_ascii_digit()) {
        return Err("invalid_number");
    }
    s.parse().map_err(|_| "invalid_number")
}
fn cutoff_date(opts: &V, now: DateTime<FixedOffset>) -> R<String> {
    let latest = (now.date_naive() - chrono::Duration::days(1))
        .format("%Y%m%d")
        .to_string();
    let user = opts["as_of"].as_str().unwrap();
    if user == "AUTO" {
        Ok(latest)
    } else {
        Ok(date_key(user)?.min(latest.as_str()).to_string())
    }
}
pub fn collect(opts: &V, api: &mut Quotes, now: DateTime<FixedOffset>) -> R<V> {
    let end = cutoff_date(opts, now)?;
    let mut out = json!({});
    for v in opts["symbols"].as_array().unwrap() {
        let sym = v.as_str().unwrap();
        if out.get(sym).is_some() {
            continue;
        }
        let mut one = || -> R<V> {
            if sym.len() != 6 || !sym.bytes().all(|b| b.is_ascii_alphanumeric()) {
                return Err("invalid_symbol");
            }
            let rows=api.rows("daily",json!({"symbol":sym,"exchange":"KRX","base_date":end,"price_adjustment_type":"ADJUSTED"}),"candles",opts["days"].as_u64().unwrap() as usize)?;
            Ok(json!({"daily":rows}))
        };
        out[sym] = one().unwrap_or_else(|e| json!({"error":e}));
    }
    Ok(out)
}

fn one(opts: &V, item: &V) -> R<V> {
    let daily = by_date(&item["daily"], opts["as_of"].as_str().unwrap())?;
    let days = opts["days"].as_u64().unwrap() as usize;
    if daily.len() < days {
        return Err("short_history");
    }
    let keys: Vec<_> = daily.keys().copied().skip(daily.len() - days).collect();
    let mut out = json!({"start":keys[0],"end":keys[days-1]});
    for (key, field) in [
        ("high", "high_price"),
        ("low", "low_price"),
        ("volume", "accumulated_volume"),
    ] {
        let mut values = Vec::new();
        for d in &keys {
            let v = number(&daily[d][field])?;
            if v < 0 {
                return Err("invalid_number");
            }
            values.push(v)
        }
        let extreme = if key == "low" {
            values.iter().min()
        } else {
            values.iter().max()
        }
        .unwrap();
        let dates: Vec<_> = keys
            .iter()
            .zip(&values)
            .filter_map(|(d, v)| (v == extreme).then_some(d))
            .collect();
        out[key] = json!({"value":extreme,"dates":dates});
    }
    Ok(out)
}
pub fn analyze(opts: &V, data: &V) -> R<V> {
    if opts["as_of"] != "AUTO" {
        date_key(opts["as_of"].as_str().unwrap())?;
    }
    let mut rows = Vec::new();
    let mut excluded = Vec::new();
    let mut seen = std::collections::HashSet::new();
    for sym in opts["symbols"].as_array().unwrap() {
        let key = sym.as_str().unwrap();
        if !seen.insert(key) {
            continue;
        }
        let item = &data[key];
        let r = if item.get("error").is_some() || !item.is_object() {
            // @edge 지정한 오류 식별자만 내보내고 원문은 반환하지 않는다.
            Err(match item["error"].as_str() {
                Some("invalid_symbol") => "invalid_symbol",
                Some("http_400") => "http_400",
                Some("http_401") => "http_401",
                Some("http_403") => "http_403",
                Some("http_404") => "http_404",
                Some("http_429") => "http_429",
                Some("transport_error") => "transport_error",
                Some("invalid_response") => "invalid_response",
                Some("cursor_cycle") => "cursor_cycle",
                Some("missing_rows") => "missing_rows",
                Some("page_limit") => "page_limit",
                _ => "unavailable",
            })
        } else {
            one(opts, item)
        };
        match r {
            Ok(mut row) => {
                row["symbol"] = sym.clone();
                rows.push(row);
            }
            Err(reason) => excluded.push(json!({"symbol":sym,"reason":reason})),
        }
    }

    Ok(json!({"rows":rows,"excluded":excluded,"price_basis":"ADJUSTED"}))
}
