use crate::Result;
use zeroize::Zeroizing;
const SERVICE: &str = "io.github.uizukim.hana-secure.v1";
const MAX_ENTRY: usize = 2560;

pub type Bytes = Zeroizing<Vec<u8>>;
pub trait Vault: Sync {
    fn read(&self, name: &str) -> Result<Option<Bytes>>;
    fn write(&self, name: &str, value: &[u8]) -> Result<()>;
    fn delete(&self, name: &str) -> Result<()>;
}

pub struct Native;
impl Vault for Native {
    fn read(&self, name: &str) -> Result<Option<Bytes>> {
        let data = platform::read(name)?;
        if data
            .as_ref()
            .is_some_and(|v| v.is_empty() || v.len() > MAX_ENTRY)
        {
            return Err("vault_corrupt".into());
        }
        Ok(data)
    }
    fn write(&self, name: &str, value: &[u8]) -> Result<()> {
        if value.len() > MAX_ENTRY {
            return Err("vault_entry_too_large".into());
        }
        platform::write(name, value)?;
        if self.read(name)?.is_none_or(|v| v.as_slice() != value) {
            return Err("vault_verify_failed".into());
        }
        Ok(())
    }
    fn delete(&self, name: &str) -> Result<()> {
        platform::delete(name)?;
        if self.read(name)?.is_some() {
            return Err("vault_verify_failed".into());
        }
        Ok(())
    }
}

#[cfg(windows)]
mod platform {
    use super::*;
    use windows_sys::Win32::{
        Foundation::{GetLastError, ERROR_NOT_FOUND},
        Security::Credentials::*,
    };
    fn wide(value: &str) -> Vec<u16> {
        value.encode_utf16().chain(std::iter::once(0)).collect()
    }
    fn target(name: &str) -> Vec<u16> {
        wide(&format!("{SERVICE}/{name}"))
    }

    pub fn read(name: &str) -> Result<Option<Bytes>> {
        let target = target(name);
        let mut ptr = std::ptr::null_mut();
        // SAFETY: target is NUL-terminated. CredReadW allocates the entry, released once by CredFree.
        unsafe {
            if CredReadW(target.as_ptr(), CRED_TYPE_GENERIC, 0, &mut ptr) == 0 {
                if GetLastError() == ERROR_NOT_FOUND {
                    return Ok(None);
                }
                return Err("vault_unavailable".into());
            }
            if ptr.is_null() {
                return Err("vault_corrupt".into());
            }
            let size = (*ptr).CredentialBlobSize as usize;
            let data = (*ptr).CredentialBlob;
            let result = if (1..=MAX_ENTRY).contains(&size) && !data.is_null() {
                Ok(Some(Zeroizing::new(
                    std::slice::from_raw_parts(data, size).to_vec(),
                )))
            } else {
                Err("vault_corrupt".into())
            };
            CredFree(ptr.cast());
            result
        }
    }
    pub fn write(name: &str, value: &[u8]) -> Result<()> {
        let mut target = target(name);
        let mut user = wide(name);
        let mut raw = Zeroizing::new(value.to_vec());
        let entry = CREDENTIALW {
            Type: CRED_TYPE_GENERIC,
            TargetName: target.as_mut_ptr(),
            UserName: user.as_mut_ptr(),
            CredentialBlobSize: raw.len() as u32,
            CredentialBlob: raw.as_mut_ptr(),
            Persist: CRED_PERSIST_LOCAL_MACHINE,
            ..Default::default()
        };
        // SAFETY: entry points to the buffers above, which live through the synchronous call.
        if unsafe { CredWriteW(&entry, 0) } == 0 {
            return Err("vault_unavailable".into());
        }
        Ok(())
    }
    pub fn delete(name: &str) -> Result<()> {
        let target = target(name);
        // SAFETY: target is a live NUL-terminated UTF-16 array.
        unsafe {
            if CredDeleteW(target.as_ptr(), CRED_TYPE_GENERIC, 0) == 0
                && GetLastError() != ERROR_NOT_FOUND
            {
                return Err("vault_unavailable".into());
            }
        }
        Ok(())
    }
}

#[cfg(target_os = "linux")]
mod platform {
    use super::*;
    use std::{
        io::Write,
        process::{Command, Stdio},
        thread,
        time::{Duration, Instant},
    };

    fn secret(action: &str, name: &str, raw: Option<&[u8]>) -> Result<Option<Bytes>> {
        let mut command = Command::new("/usr/bin/secret-tool");
        command.arg(action);
        if action == "store" {
            command.arg("--label=Hana Secure CLI");
        }
        // @rule 비밀값은 자식 프로세스의 인자에 넣지 않고 표준 입력으로 보낸다.
        let mut child = command
            .args(["application", SERVICE, "profile", name])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .map_err(|_| "vault_unavailable")?;
        let mut input = child.stdin.take().ok_or("vault_unavailable")?;
        if let Some(raw) = raw {
            if input.write_all(raw).is_err() {
                let _ = child.kill();
                let _ = child.wait();
                return Err("vault_unavailable".into());
            }
        }
        drop(input);
        let start = Instant::now();
        while child.try_wait().map_err(|_| "vault_unavailable")?.is_none() {
            if start.elapsed() > Duration::from_secs(20) {
                let _ = child.kill();
                let _ = child.wait();
                return Err("vault_unavailable".into());
            }
            thread::sleep(Duration::from_millis(5));
        }
        let result = child.wait_with_output().map_err(|_| "vault_unavailable")?;
        let mut data = Zeroizing::new(result.stdout);
        if result.status.code() == Some(1)
            && action != "store"
            && result.stderr.is_empty()
            && data.is_empty()
        {
            return Ok(None);
        }
        if !result.status.success() {
            return Err("vault_unavailable".into());
        }
        if action == "lookup" {
            while data.last() == Some(&b'\n') {
                data.pop();
            }
            return Ok(Some(data));
        }
        Ok(None)
    }
    pub fn read(name: &str) -> Result<Option<Bytes>> {
        secret("lookup", name, None)
    }
    pub fn write(name: &str, raw: &[u8]) -> Result<()> {
        secret("store", name, Some(raw)).map(|_| ())
    }
    pub fn delete(name: &str) -> Result<()> {
        secret("clear", name, None).map(|_| ())
    }
}

#[cfg(target_os = "macos")]
mod platform {
    use super::*;
    use security_framework::passwords::{
        delete_generic_password, get_generic_password, set_generic_password,
    };
    pub fn read(name: &str) -> Result<Option<Bytes>> {
        match get_generic_password(SERVICE, name) {
            Ok(v) => Ok(Some(Zeroizing::new(v))),
            Err(e) if e.code() == -25300 => Ok(None),
            Err(_) => Err("vault_unavailable".into()),
        }
    }
    pub fn write(name: &str, raw: &[u8]) -> Result<()> {
        set_generic_password(SERVICE, name, raw).map_err(|_| "vault_unavailable".into())
    }
    pub fn delete(name: &str) -> Result<()> {
        match delete_generic_password(SERVICE, name) {
            Ok(()) => Ok(()),
            Err(e) if e.code() == -25300 => Ok(()),
            Err(_) => Err("vault_unavailable".into()),
        }
    }
}
