//! 달러·원화 등락률 비교
//!
//! @source https://developers.hanaw.com/apis/overseas-stock/quotes/get-quote  getOverseasStockQuote  (2026-12-28)
//! @field quote.change_rate (string)
//! @official 전일대비율(%).
//! @field quote.session (string)
//! @official 장 운영 구간 코드.
//! @source https://developers.hanaw.com/apis/overseas-stock/quotes/get-quote-krw  getOverseasStockQuoteKrw  (2026-12-28)
//! @field quote.converted_current_price_change_rate (string)
//! @official 환산 현재가 전일대비율(%).
//! @field quote.exchange_rate (string)
//! @official 환율(원).
//! @rule 같은 종목의 달러 등락률과 원화 환산 등락률을 비교하고 두 값의 차이와 적용 환율을 표시합니다.
//! @edge 시세 종류가 다르면 비교하지 않습니다. 두 응답의 시각이 다를 수 있어 등락률 차이를 개인의 환차손익으로 해석할 수 없습니다.
use super::{json, Quotes, R, V};
use chrono::{DateTime, FixedOffset};
fn decimal(v: &V) -> R<f64> {
    let s = v.as_str().ok_or("invalid_number")?;
    let digits = s.strip_prefix(['+', '-']).unwrap_or(s);
    if s.len() > 22
        || digits.split('.').count() > 2
        || digits
            .split('.')
            .any(|x| x.is_empty() || !x.bytes().all(|b| b.is_ascii_digit()))
    {
        return Err("invalid_number");
    }
    s.parse().map_err(|_| "invalid_number")
}

pub fn collect(opts: &V, api: &mut Quotes, _now: DateTime<FixedOffset>) -> R<V> {
    let mut out = json!({});
    for v in opts["symbols"].as_array().unwrap() {
        let sym = v.as_str().unwrap();
        if out.get(sym).is_some() {
            continue;
        }
        let mut one = || -> R<V> {
            if sym.len() > 12
                || !sym
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b == b'.' || b == b'-')
            {
                return Err("invalid_symbol");
            }
            let body = json!({"symbol":sym,"market_code":opts["market_code"]});
            let q = api.post("local", &body)?;
            let t = chrono::Utc::now().format("%Y-%m-%dT%H:%M:%SZ").to_string();
            let k = api.post("krw", &body)?;
            Ok(
                json!({"market_code":opts["market_code"],"local":q["quote"],"krw":k["quote"],"local_read_utc":t,"krw_read_utc":chrono::Utc::now().format("%Y-%m-%dT%H:%M:%SZ").to_string()}),
            )
        };
        out[sym] = one().unwrap_or_else(|e| json!({"error":e}));
    }
    Ok(out)
}

fn one(o: &V, item: &V) -> R<V> {
    let q = &item["local"];
    let k = &item["krw"];
    if !q.is_object()
        || !k.is_object()
        || !matches!(
            q["session"].as_str(),
            Some("" | "0" | "1" | "2" | "3" | "4")
        )
    {
        return Err("invalid_data");
    }
    if item["market_code"] != o["market_code"] || q["currency"] != "USD" {
        return Err("inconsistent_symbol");
    }
    let a = decimal(&q["change_rate"])?;
    let b = decimal(&k["converted_current_price_change_rate"])?;
    Ok(
        json!({"usd_pct":a,"krw_pct":b,"gap_pp":((b-a)*1e6).round_ties_even()/1e6,"reversed":a*b<0.,"fx":decimal(&k["exchange_rate"])?,"session":q["session"],"read_utc":[item["local_read_utc"],item["krw_read_utc"]]}),
    )
}
pub fn analyze(opts: &V, data: &V) -> R<V> {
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

    Ok(
        json!({"rows":rows,"excluded":excluded,"market_code":opts["market_code"],"delayed":opts["market_code"].as_str().unwrap().starts_with('D')}),
    )
}
