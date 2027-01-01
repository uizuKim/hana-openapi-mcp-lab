use serde_json::json;

const NAME: &str = env!("CARGO_PKG_NAME");
const VERSION: &str = env!("CARGO_PKG_VERSION");
const BUILD_DATE: &str = env!("TRADING_OPENAPI_BUILD_DATE");

/// Handle version queries before accessing settings, accounts or the local engine.
pub fn version(args: &[String]) -> Result<Option<String>, &'static str> {
    let Some((flag, options)) = args.split_first() else {
        return Ok(None);
    };
    if !matches!(flag.as_str(), "--version" | "-V") {
        return Ok(None);
    }

    let output = match options {
        [] => format!("{NAME} {VERSION} (Rust, build-date: {BUILD_DATE} KST)"),
        [option] if option == "--json" => json!({
            "name": NAME,
            "version": VERSION,
            "implementation": "Rust",
            "build_date": BUILD_DATE,
            "timezone": "Asia/Seoul",
        })
        .to_string(),
        _ => return Err("usage"),
    };
    Ok(Some(output))
}
