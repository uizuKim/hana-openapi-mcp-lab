use super::*;

const CASH: &str = "/v1/domestic/stocks/orders/create";
fn single(url: &str, body: Value, meta: Value) -> Value {
    check::validate(&[json!({"url":url,"body":body})], &[meta], None, false)
}
fn codes(r: &Value) -> Vec<&str> {
    r["results"][0]["errors"]
        .as_array()
        .unwrap()
        .iter()
        .map(|issue| string(&issue["code"]))
        .collect()
}

#[test]
fn catalog_and_path_types() {
    let table = CATALOG.as_object().unwrap();
    assert_eq!(table.len(), 57);
    assert_eq!(
        table.values().filter(|op| op["action"] != "read").count(),
        22
    );
    assert_eq!(
        table
            .values()
            .map(|op| op["fields"].as_object().unwrap().len())
            .sum::<usize>(),
        415
    );
    assert!(resolve(
        "https://invalid.example/v1/domestic/stocks/orders/create",
        false
    )
    .is_none());
    assert!(resolve("/v1/domestic/stocks/orders/create?x", false).is_none());
    assert!(
        !resolve("/v1/domestic/stocks/orders/{order_id}/cancel", false)
            .unwrap()
            .2
    );
    assert!(
        resolve("/v1/domestic/stocks/orders/{order_id}/cancel", true)
            .unwrap()
            .2
    );
    assert!(
        !resolve("/v1/domestic/stocks/orders/AB12/cancel", false)
            .unwrap()
            .2
    );
    assert!(
        resolve("/v1/overseas/derivatives/orders/AB12/cancel", false)
            .unwrap()
            .2
    );
}

#[test]
fn strict_json_and_request_ids() {
    for s in [
        r#"{"a":1,"a":2}"#,
        r#"[{"body":{"x":2,"\u0078":3}}]"#,
        r#"{"a":1}{}"#,
        r#"{"x":NaN}"#,
        r#"{"$serde_json::private::Number":"1"}"#,
        "1e9999999",
        r#""\ud800""#,
    ] {
        assert_eq!(parse(s), Err("invalid_json"))
    }
    assert_eq!(ident(&parse("1.0").unwrap()), None);
    assert_eq!(ident(&parse("10").unwrap()), Some("10".to_owned()));
    assert!(parse(&format!("{}0{}", "[".repeat(33), "]".repeat(33))).is_err());
    assert!(parse(&format!("{}0{}", "[".repeat(32), "]".repeat(32))).is_ok());
}

#[test]
fn exact_price() {
    assert_eq!(scaled("4.50e-2"), Some(45 * UNIT / 1000));
    assert_eq!(scaled("-1E-18"), Some(-1));
    assert_eq!(scaled("0.0000000000000000001"), None);
    assert_eq!(scaled("1e16"), None);
    let body=parse(r#"{"symbol":"ESH27","side":"BUY","order_type":"LIMIT","price":5012.250000000000001,"quantity":1}"#).unwrap();
    let r = single(
        "/v1/overseas/derivatives/orders/create",
        body,
        json!({"tick_size":0.25}),
    );
    assert_eq!(codes(&r), vec!["precision", "tick"]);
}

#[test]
fn cash_credit_and_clock() {
    let mut order = json!({"symbol":"KR7005930003","side":"BUY","order_type":"AFTER_HOURS_CLOSE","quantity":10,"exchange":"NXT"});
    let when = json!({"as_of_time":"153000"});
    assert_eq!(single(CASH, order.clone(), when.clone())["ok"], true);
    order["credit_type"] = json!("01");
    let r = single("/v1/domestic/stocks/credit-orders/create", order, when);
    assert_eq!(codes(&r), vec!["exchange_type"]);
    let market = json!({"symbol":"KR7005930003","side":"SELL","order_type":"MARKET","quantity":1,"exchange":"NXT","time_in_force":"IOC"});
    for (time, expected) in [
        ("084959", vec!["TS1222"]),
        ("085000", vec!["TS1224"]),
        ("090029", vec!["TS1224"]),
        ("090030", vec![]),
    ] {
        assert_eq!(
            codes(&single(CASH, market.clone(), json!({"as_of_time":time}))),
            expected
        )
    }
}

#[test]
fn missing_context_is_visible() {
    let order = json!({"url":"/v1/domestic/stocks/orders/54321/cancel","body":{"symbol":"KR7005930003","cancel_type":"ALL","exchange":"KRX"}});
    for strict in [false, true] {
        let r = check::validate(std::slice::from_ref(&order), &[json!({})], None, strict);
        assert_eq!(r["ok"], !strict);
        assert_eq!(r["review"], 1);
        assert_eq!(r["sent"], false);
        assert!(!r.to_string().contains("54321"));
    }
}

#[test]
fn reject_excess_and_partial_fills() {
    let r = single(
        "/v1/domestic/derivatives/orders/98765/replace",
        json!({"order_type":"MARKET","replace_type":"PARTIAL","quantity":3}),
        json!({"original":{"order_id":98765,"order_type":"MARKET","time_in_force":"FAS","filled_quantity":1,"remaining_quantity":2}}),
    );
    assert_eq!(codes(&r), vec!["remaining", "filled"]);
    assert_eq!(r["review"], 0);
}

#[test]
fn calendar_boundaries() {
    for (start, end, expected) in [
        ("20240131", "20240229", vec![]),
        ("20240131", "20240230", vec!["date"]),
        ("20240131", "20240301", vec!["month"]),
        ("20260131", "20260301", vec![]),
        ("20260201", "20260302", vec![]),
        ("20261001", "20261031", vec!["month"]),
        ("20261001", "20261101", vec!["month"]),
    ] {
        let r = single(
            "/v1/domestic/stocks/orders/list",
            json!({"start_date":start,"end_date":end}),
            json!({}),
        );
        assert_eq!(codes(&r), expected)
    }
}
