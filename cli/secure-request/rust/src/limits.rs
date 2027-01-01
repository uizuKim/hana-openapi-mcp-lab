use crate::{ErrCode, Result};
#[cfg(unix)]
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt};
use std::{
    fs::{self, File, OpenOptions, TryLockError},
    io::{self, Read, Seek, Write},
    path::{Path, PathBuf},
    thread,
    time::{Duration, Instant},
};

const COOLDOWN_MS: u64 = 1020;
const TIMEOUT: Duration = Duration::from_secs(75);

pub fn ticks() -> Result<u64> {
    #[cfg(windows)]
    {
        // SAFETY: GetTickCount64 takes no pointers and uses the machine uptime.
        Ok(unsafe { windows_sys::Win32::System::SystemInformation::GetTickCount64() })
    }
    #[cfg(unix)]
    {
        let mut ts = libc::timespec {
            tv_sec: 0,
            tv_nsec: 0,
        };
        // SAFETY: ts is a writable timespec. The return code is checked.
        if unsafe { libc::clock_gettime(libc::CLOCK_MONOTONIC, &mut ts) } != 0 {
            return Err("invalid_clock".into());
        }
        Ok(ts.tv_sec as u64 * 1000 + ts.tv_nsec as u64 / 1_000_000)
    }
}

fn unavailable(_: io::Error) -> ErrCode {
    "state_unavailable".into()
}

fn safe(info: &fs::Metadata, dir: bool) -> Result<()> {
    if (dir && !info.is_dir()) || (!dir && !info.is_file()) {
        return Err("unsafe_state".into());
    }
    #[cfg(unix)]
    {
        // SAFETY: geteuid reads the process identity and takes no arguments.
        if info.uid() != unsafe { libc::geteuid() }
            || info.mode() & 0o077 != 0
            || (!dir && info.nlink() != 1)
        {
            return Err("unsafe_state".into());
        }
    }
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        if info.file_attributes() & 0x400 != 0 {
            return Err("unsafe_state".into());
        }
    }
    Ok(())
}

pub(crate) fn try_lock(path: &Path) -> Result<Option<File>> {
    try_lock_mode(path, false)
}

fn try_lock_mode(path: &Path, shared: bool) -> Result<Option<File>> {
    if path.is_symlink() {
        return Err("unsafe_state".into());
    }
    let mut opts = OpenOptions::new();
    opts.read(true).write(true).create(true).truncate(false);
    #[cfg(unix)]
    opts.mode(0o600).custom_flags(libc::O_NOFOLLOW);
    let file = opts.open(path).map_err(unavailable)?;
    #[cfg(windows)]
    {
        use std::os::windows::io::AsRawHandle;
        use windows_sys::Win32::Storage::FileSystem::{
            GetFileInformationByHandle, BY_HANDLE_FILE_INFORMATION,
        };
        let mut info = BY_HANDLE_FILE_INFORMATION::default();
        // SAFETY: the file owns the handle and info is writable for the entire call.
        if unsafe { GetFileInformationByHandle(file.as_raw_handle(), &mut info) } == 0
            || info.nNumberOfLinks != 1
        {
            return Err("unsafe_state".into());
        }
    }
    safe(&file.metadata().map_err(unavailable)?, false)?;
    safe(&fs::symlink_metadata(path).map_err(unavailable)?, false)?;
    match if shared {
        file.try_lock_shared()
    } else {
        file.try_lock()
    } {
        Ok(()) => Ok(Some(file)),
        Err(TryLockError::WouldBlock) => Ok(None),
        Err(TryLockError::Error(e)) => Err(unavailable(e)),
    }
}

fn mark(file: &mut File, value: &str) -> Result<()> {
    file.rewind().map_err(unavailable)?;
    file.write_all(value.as_bytes()).map_err(unavailable)?;
    file.set_len(value.len() as u64).map_err(unavailable)?;
    file.sync_data().map_err(unavailable)?;
    Ok(())
}

fn ready(file: &mut File) -> Result<bool> {
    let mut buf = [0u8; 32];
    let n = file.read(&mut buf).map_err(unavailable)?;
    if n == 0 {
        return Ok(true);
    }
    let now = ticks()?;
    let data = &buf[..n];
    if n <= 19 && data.iter().all(u8::is_ascii_digit) {
        if let Some(last) = std::str::from_utf8(data)
            .ok()
            .and_then(|s| s.parse::<u64>().ok())
        {
            if last <= now {
                return Ok(now - last >= COOLDOWN_MS);
            }
        }
    }
    // @edge 이전 프로세스가 중단된 슬롯은 한 구간을 더 기다린다.
    mark(file, &now.to_string())?;
    Ok(false)
}

pub struct Limits {
    root: PathBuf,
}
impl Limits {
    #[cfg(unix)]
    pub(crate) fn directory(&self) -> &Path {
        &self.root
    }

    pub fn new() -> Result<Self> {
        let key = if cfg!(windows) { "USERPROFILE" } else { "HOME" };
        let home = std::env::var_os(key)
            .map(PathBuf::from)
            .filter(|p| p.is_absolute())
            .ok_or("state_unavailable")?;
        Self::at(home.join(".hana-secure-v1"))
    }

    pub fn at(root: PathBuf) -> Result<Self> {
        #[cfg(unix)]
        let created = fs::DirBuilder::new().mode(0o700).create(&root);
        #[cfg(windows)]
        let created = fs::create_dir(&root);
        if let Err(e) = created {
            if e.kind() != io::ErrorKind::AlreadyExists {
                return Err(unavailable(e));
            }
        }
        safe(&fs::symlink_metadata(&root).map_err(unavailable)?, true)?;
        Ok(Self { root })
    }

    /// @rule 같은 앱 키의 연결 한도는 두 언어와 프로필을 통틀어 두 개다.
    pub fn streams(&self, key: &str, count: usize) -> Result<Vec<File>> {
        let mut slots = vec![];
        for i in 0..2 {
            if let Some(slot) = try_lock(&self.root.join(format!("w-{key}-{i}")))? {
                slots.push(slot);
                if slots.len() == count {
                    return Ok(slots);
                }
            }
        }
        Err("connection_limit".into())
    }
    pub fn lock(&self, name: &str) -> Result<File> {
        self.lock_mode(name, false)
    }
    fn lock_mode(&self, name: &str, shared: bool) -> Result<File> {
        let start = Instant::now();
        while start.elapsed() < TIMEOUT {
            if let Some(f) = try_lock_mode(&self.root.join(name), shared)? {
                return Ok(f);
            }
            thread::sleep(Duration::from_millis(12));
        }
        Err("lock_timeout".into())
    }

    // Both CLIs use one revision per profile/product. Empty files predate
    // revision tracking. No credential or account data is written here.
    pub fn registration(&self, name: &str, change: bool) -> Result<(File, u64)> {
        let mut file = self.lock_mode(&format!("r-{name}"), !change)?;
        let size = file.metadata().map_err(unavailable)?.len();
        let mut value = if size == 0 {
            0u64
        } else {
            let mut bytes = [0; 20];
            let digits = bytes
                .get_mut(..usize::try_from(size).map_err(|_| "state_unavailable")?)
                .ok_or("state_unavailable")?;
            file.read_exact(digits).map_err(unavailable)?;
            if !digits.iter().all(u8::is_ascii_digit) {
                return Err("state_unavailable".into());
            }
            std::str::from_utf8(digits)
                .ok()
                .and_then(|s| s.parse().ok())
                .ok_or("state_unavailable")?
        };
        if change {
            value = value.checked_add(1).ok_or("state_unavailable")?;
            mark(&mut file, &value.to_string())?;
        }
        Ok((file, value))
    }

    /// @source https://developers.hanaw.com/apis/rate-limit
    /// @rule App Key별 10개 슬롯을 Python과 공유한다. 발급과 재시도도 각각 한 번으로 센다.
    /// @edge 요청이 끝난 시점부터 시간을 재므로 응답 지연이나 프로세스 전환에도 여유를 둔다.
    pub fn send<T>(&self, key: &str, run: impl FnOnce() -> Result<T>) -> Result<T> {
        self.send_if(key, || true, run)
    }

    pub(crate) fn send_if<T>(
        &self,
        key: &str,
        active: impl Fn() -> bool,
        run: impl FnOnce() -> Result<T>,
    ) -> Result<T> {
        let start = Instant::now();
        while start.elapsed() < TIMEOUT {
            if !active() {
                return Err("cancelled".into());
            }
            for i in 0..10 {
                let Some(mut file) = try_lock(&self.root.join(format!("q-{key}-{i}")))? else {
                    continue;
                };
                if !ready(&mut file)? {
                    continue;
                }
                mark(&mut file, "X")?;
                let outcome = run();
                mark(&mut file, &ticks()?.to_string())?;
                return outcome;
            }
            thread::sleep(Duration::from_millis(25));
        }
        Err("quota_timeout".into())
    }
}
