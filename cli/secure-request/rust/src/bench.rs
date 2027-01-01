use crate::protocol::signature;
use serde_json::Value;
use std::{hint::black_box, time::Instant};

#[test]
#[ignore = "run with checks/benchmark.py in release mode"]
fn sign_sample() {
    let v: Value = serde_json::from_slice(include_bytes!("../../checks/signature.json")).unwrap();
    let key = v["example_key"].as_str().unwrap();
    let path = v["path"].as_str().unwrap();
    let body = v["body"].as_str().unwrap().as_bytes();
    let stamp = v["timestamp"].as_str().unwrap();
    let nonce = v["nonce"].as_str().unwrap();
    let run = || signature(key, path, black_box(body), stamp, nonce);
    assert_eq!(v["signature"], run());
    let mut values = Vec::new();
    for i in 0..34 {
        let start = Instant::now();
        for _ in 0..2000 {
            black_box(run());
        }
        if i >= 3 {
            values.push(start.elapsed().as_nanos() / 2000);
        }
    }
    println!("sign_times_ns={values:?}");
}
