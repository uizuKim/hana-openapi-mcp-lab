use time::{Duration, OffsetDateTime};

fn main() {
    // Cargo tracks option_env! and the crate's inputs, including when the variable is removed.
    let instant = match option_env!("SOURCE_DATE_EPOCH") {
        None => OffsetDateTime::now_utc(),
        Some(raw) => raw
            .parse::<i64>()
            .ok()
            .filter(|_| raw.bytes().all(|b| b.is_ascii_digit()))
            .and_then(|epoch| OffsetDateTime::from_unix_timestamp(epoch).ok())
            .expect("SOURCE_DATE_EPOCH must be a valid nonnegative integer Unix timestamp"),
    };
    let date = instant
        .checked_add(Duration::hours(9))
        .expect("SOURCE_DATE_EPOCH is outside the supported KST date range")
        .date();
    println!("cargo::rustc-env=TRADING_OPENAPI_BUILD_DATE={date}");
}
