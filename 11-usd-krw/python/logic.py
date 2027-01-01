"""달러·원화 등락률 비교

@source https://developers.hanaw.com/apis/overseas-stock/quotes/get-quote  getOverseasStockQuote  (2026-12-28)
@field quote.change_rate (string)
@official 전일대비율(%).
@field quote.session (string)
@official 장 운영 구간 코드.
@source https://developers.hanaw.com/apis/overseas-stock/quotes/get-quote-krw  getOverseasStockQuoteKrw  (2026-12-28)
@field quote.converted_current_price_change_rate (string)
@official 환산 현재가 전일대비율(%).
@field quote.exchange_rate (string)
@official 환율(원).
@rule 같은 종목의 달러 등락률과 원화 환산 등락률을 비교하고 두 값의 차이와 적용 환율을 표시합니다.
@edge 시세 종류가 다르면 비교하지 않습니다. 두 응답의 시각이 다를 수 있어 등락률 차이를 개인의 환차손익으로 해석할 수 없습니다.
"""

from datetime import datetime, timezone


def decimal(x):
    if not isinstance(x, str):
        raise ValueError("invalid_number")
    parts = (x[1:] if x[:1] in ("+", "-") else x).split(".")
    if (
        len(parts) > 2
        or len(x) > 22
        or not all(v.isascii() and v.isdigit() for v in parts)
    ):
        raise ValueError("invalid_number")
    return float(x)


def collect(opts, api, now):
    out = {}
    for sym in dict.fromkeys(opts["symbols"]):
        try:
            if len(sym) > 12 or not sym.replace(".", "").replace("-", "").isalnum():
                raise ValueError("invalid_symbol")
            params = {"symbol": sym, "market_code": opts["market_code"]}
            q = api.post("local", params)["quote"]
            t = (
                datetime.now(timezone.utc)
                .isoformat(timespec="seconds")
                .replace("+00:00", "Z")
            )
            k = api.post("krw", params)["quote"]
            out[sym] = {
                "market_code": opts["market_code"],
                "local": q,
                "krw": k,
                "local_read_utc": t,
                "krw_read_utc": datetime.now(timezone.utc)
                .isoformat(timespec="seconds")
                .replace("+00:00", "Z"),
            }
        except (KeyError, ValueError) as e:
            out[sym] = {"error": str(e)}
    return out


def one(opts, item):
    q, k = item["local"], item["krw"]
    if not isinstance(q, dict) or not isinstance(k, dict):
        raise ValueError("invalid_data")
    if q.get("session") not in ("", "0", "1", "2", "3", "4"):
        raise ValueError("invalid_data")
    if item.get("market_code") != opts["market_code"] or q.get("currency") != "USD":
        raise ValueError("inconsistent_symbol")
    a, b = (
        decimal(q.get("change_rate")),
        decimal(k.get("converted_current_price_change_rate")),
    )
    return {
        "usd_pct": a,
        "krw_pct": b,
        "gap_pp": round(b - a, 6),
        "reversed": a * b < 0,
        "fx": decimal(k.get("exchange_rate")),
        "session": q["session"],
        "read_utc": [item.get("local_read_utc"), item.get("krw_read_utc")],
    }


def analyze(opts, data):
    rows = []
    excluded = []
    for sym in dict.fromkeys(opts["symbols"]):
        try:
            item = data.get(sym)
            if not isinstance(item, dict):
                raise ValueError("unavailable")
            if "error" in item:
                # @edge 지정한 오류 식별자만 내보내고 원문은 반환하지 않는다.
                reason = item["error"]
                if reason not in [
                    "invalid_symbol",
                    "http_400",
                    "http_401",
                    "http_403",
                    "http_404",
                    "http_429",
                    "transport_error",
                    "invalid_response",
                    "cursor_cycle",
                    "missing_rows",
                    "page_limit",
                ]:
                    reason = "unavailable"
                excluded.append({"symbol": sym, "reason": reason})
                continue
            result = one(opts, item)
            rows.append({"symbol": sym, **result})
        except (KeyError, ValueError, TypeError, AttributeError, IndexError) as exc:
            reason = str(exc) if isinstance(exc, ValueError) else "invalid_data"
            excluded.append(
                {
                    "symbol": sym,
                    "reason": reason
                    if reason
                    in {
                        "unavailable",
                        "invalid_number",
                        "invalid_date",
                        "invalid_time",
                        "duplicate_date",
                        "missing_interval",
                        "short_history",
                        "zero_baseline",
                        "invalid_data",
                        "no_trades",
                        "inconsistent_symbol",
                        "incomplete_session",
                    }
                    else "invalid_data",
                }
            )

    return {
        "rows": rows,
        "excluded": excluded,
        "market_code": opts["market_code"],
        "delayed": opts["market_code"].startswith("D"),
    }
