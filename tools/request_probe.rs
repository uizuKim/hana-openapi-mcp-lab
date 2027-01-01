//! Offline transport for verifying the Rust collector against the same fixtures as Python.
//! Only this temporary test binary links this module instead of a network adapter.
#![allow(dead_code)]
mod logic;

use serde_json::{json, Value as V};
type R<T> = Result<T, &'static str>;

struct Quotes {
    input: V,
    calls: Vec<V>,
    subscriptions: Vec<V>,
}

impl Quotes {
    fn post(&mut self, name: &str, body: &V) -> R<V> {
        let endpoint = self.input["paths"][name].as_str().ok_or("unknown_path")?;
        self.calls.push(json!([endpoint, body]));
        let mut page = self.input["responses"][name].clone();
        if self.input["two_pages"] == true && body.get("cursor").is_none() {
            page["next_cursor"] = json!("offline-page-2");
        }
        Ok(page)
    }

    fn rows(&mut self, name: &str, body: V, field: &str, limit: usize) -> R<V> {
        let mut page = self.post(name, &body)?;
        let rows = page[field].as_array_mut().ok_or("missing_rows")?;
        if limit > 0 {
            rows.truncate(limit);
        }
        Ok(page[field].take())
    }

    fn capture(&mut self, symbol: &str, channels: &[&str], duration: u64) -> R<Vec<V>> {
        self.subscriptions.push(json!([symbol, channels, duration]));
        Ok(self.input["frames"]
            .as_array()
            .ok_or("missing_frames")?
            .clone())
    }
}

fn main() {
    let input: V = serde_json::from_reader(std::io::stdin()).expect("fixture");
    let now = chrono::DateTime::parse_from_rfc3339(input["now"].as_str().unwrap()).unwrap();
    let params = input["params"].clone();
    let mut api = Quotes {
        input,
        calls: vec![],
        subscriptions: vec![],
    };
    logic::collect(&params, &mut api, now).expect("offline collection");
    println!(
        "{}",
        json!({"calls":api.calls,"subscriptions":api.subscriptions})
    );
}
