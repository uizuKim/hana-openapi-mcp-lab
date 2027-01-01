//! Edit a single operating system vault entry without network access.
use crate::{
    auth::Manager,
    client::Post,
    limits::Limits,
    preferences::{Result, Screen},
    protocol::Headers,
    vault::Native,
};
use serde_json::Value;
use zeroize::Zeroizing;

struct Offline;
impl Post for Offline {
    fn post(&self, _: &str, _: &Headers, _: &[u8]) -> crate::Result<(u16, Value)> {
        Err("offline".into())
    }
}

fn read_private(
    ui: &Screen,
    title: &str,
    prompt: &str,
    limit: usize,
) -> Result<Option<Zeroizing<String>>> {
    // @rule 키와 시크릿은 화면, 설정, 진단 메시지에 포함하지 않는다. 잘못된 문자를 건너뛰어 저장하지 않는다.
    let mut value = Zeroizing::new(String::with_capacity(limit));
    let mut invalid = false;
    let mut previous = "";
    loop {
        let state = if invalid {
            "입력 오류"
        } else if value.is_empty() {
            "입력 대기"
        } else {
            "입력 중"
        };
        if state != previous {
            ui.draw(
                title,
                "보관함 등록",
                &[(prompt.into(), state.into())],
                0,
                "입력한 문자는 보이지 않습니다. 공백 없는 영문, 숫자, 기호만 쓸 수 있습니다.",
                "Enter 다음  Backspace 삭제  Esc 취소",
            )?;
            previous = state;
        }
        let key = Zeroizing::new(ui.key()?);
        match key.as_str() {
            "esc" => return Ok(None),
            "resize" => previous = "",
            "back" => {
                value.pop();
            }
            "enter" if invalid => return Err("invalid_credentials"),
            "enter" if !value.is_empty() => return Ok(Some(value)),
            "enter" => (),
            _ if !invalid
                && key.len() == 1
                && key.as_bytes()[0].is_ascii_graphic()
                && value.len() < limit =>
            {
                value.push_str(&key)
            }
            _ => invalid = true,
        }
    }
}
fn action(ui: &Screen, profile: &str, code: &str) -> Result<String> {
    // @source https://developers.hanaw.com/guides/apply
    // @rule 상품을 선택한 뒤에만 보관함을 열고, 사용자가 확인한 상품의 앱 키만 등록한다.
    let label = match code {
        "010" => "국내·해외주식",
        "210" => "국내파생",
        "220" => "해외파생",
        _ => return Err("invalid_product"),
    };
    let limits = Limits::new().map_err(|e| e.code)?;
    let manager =
        Manager::for_product(profile, code, &Native, &limits, &Offline).map_err(|e| e.code)?;
    let status = manager.account_status().map_err(|e| e.code)?;
    let exists = status["configured"] == true;
    let title = format!("{label}  {code}  ·  {profile}");
    let op = if exists { "교체" } else { "등록" };
    let state = match status["token"].as_str() {
        Some("valid") => "유효",
        Some("expired") => "만료",
        Some("renew_due") => "갱신 예정",
        Some("clock_changed") => "시계 확인",
        _ => "미발급",
    };
    let mut rows = vec![
        (
            "앱 키".into(),
            if exists { "등록됨" } else { "미등록" }.into(),
        ),
        ("토큰".into(), state.into()),
    ];
    if let Some(expires) = status["expires_at"].as_str().and_then(|s| s.get(..19)) {
        rows.push(("만료 시각 (KST)".into(), expires.replace('T', " ")));
    }
    loop {
        ui.draw(
            &title,
            "운영체제 보관함",
            &rows,
            0,
            "여기서는 토큰을 발급하지 않습니다. 앱 키는 일반 설정과 따로 저장합니다.",
            &format!("Enter 앱 키 {op}  Esc 돌아가기"),
        )?;
        match ui.key()?.as_str() {
            "resize" => continue,
            "enter" => break,
            _ => return Ok(String::new()),
        }
    }
    let cancel = "앱 키 입력을 취소했습니다.";
    let Some(mut key) = read_private(ui, &title, "App Key", 512)? else {
        return Ok(cancel.into());
    };
    let Some(mut secret) = read_private(ui, &title, "App Secret", 1024)? else {
        return Ok(cancel.into());
    };
    let note = if exists {
        "기존 앱 키를 교체하면 이전 키의 토큰을 삭제합니다."
    } else {
        "선택한 상품의 앱 키를 보관함에 등록합니다."
    };
    loop {
        if ui.columns() < profile.len() + 10 {
            ui.draw(
                &title,
                "프로필 전체를 확인하세요.",
                &[("상품".into(), code.into())],
                0,
                "창을 넓혀야 앱 키를 저장할 수 있습니다.",
                "Esc 취소",
            )?;
            if ui.key()? == "esc" {
                return Ok(cancel.into());
            }
            continue;
        }
        ui.draw(
            &title,
            &format!("앱 키 {op} 확인"),
            &[
                ("프로필".into(), profile.into()),
                ("상품".into(), code.into()),
            ],
            1,
            note,
            &format!("Y 지금 {op}  Esc 취소"),
        )?;
        match ui.key()?.as_str() {
            "resize" => continue,
            "y" | "Y" => break,
            _ => return Ok(cancel.into()),
        }
    }
    manager
        .configure(
            std::mem::take(&mut key),
            std::mem::take(&mut secret),
            exists,
        )
        .map_err(|e| e.code)?;
    Ok(format!("{code} 앱 키를 보관함에 저장했습니다."))
}
pub fn edit(ui: &Screen, profile: &str, code: &str) -> Result<String> {
    match action(ui, profile, code) {
        Ok(s) => Ok(s),
        Err(e @ ("interrupted" | "settings_io" | "terminal_unavailable")) => Err(e),
        Err(e) => Ok(match e {
            "profile_exists" => "이미 등록된 상품입니다. 상태를 다시 확인하세요.",
            "duplicate_app_key" => "같은 앱 키가 다른 상품에 등록돼 있습니다.",
            "invalid_credentials" => "앱 키 또는 시크릿 형식을 확인하세요.",
            _ => "보관함을 확인할 수 없습니다. 운영체제의 자격 증명 관리자를 확인하세요.",
        }
        .into()),
    }
}
