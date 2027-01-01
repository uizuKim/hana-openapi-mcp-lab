//! Local, per-user, per-profile byte streams. The broker credentials never cross IPC.
use crate::{limits::Limits, protocol::MAX_INPUT, Result};
use std::{io, time::Duration};
use tokio::io::{AsyncBufRead, AsyncBufReadExt, AsyncWrite, AsyncWriteExt};

#[cfg(unix)]
pub use unix::*;
#[cfg(windows)]
pub use windows::*;

// The CLI can send the original request as an escaped UTF-8 string to preserve
// decimal precision and whitespace. The unescaped body still has MAX_INPUT.
pub const COMMAND_LIMIT: usize = 2 * MAX_INPUT + 4096;

#[derive(Clone, Copy)]
pub(super) struct Policy {
    pub ordinary: usize,
    pub idle: Duration,
    pub complete: Duration,
}

impl Default for Policy {
    fn default() -> Self {
        Self {
            ordinary: 64,
            idle: Duration::from_secs(60),
            complete: Duration::from_secs(5),
        }
    }
}

// Bound the total time from the first byte, not just gaps between reads.
// A fill subscription may wait indefinitely for the first unsubscribe byte.
pub(super) async fn command(
    input: &mut (impl AsyncBufRead + Unpin),
    limit: usize,
    idle: Option<Duration>,
    complete: Duration,
) -> Result<Option<Vec<u8>>> {
    let first = input.fill_buf();
    let buf = match idle {
        Some(duration) => tokio::time::timeout(duration, first)
            .await
            .map_err(|_| "ipc_idle_timeout")?,
        None => first.await,
    }
    .map_err(|_| "ipc_read_failed")?;
    if buf.is_empty() {
        return Ok(None);
    }
    tokio::time::timeout(complete, read_line(input, limit))
        .await
        .map_err(|_| "ipc_input_timeout")?
}

pub async fn read_line(
    input: &mut (impl AsyncBufRead + Unpin),
    limit: usize,
) -> Result<Option<Vec<u8>>> {
    let mut row = Vec::new();
    loop {
        let buf = input.fill_buf().await.map_err(|_| "ipc_read_failed")?;
        if buf.is_empty() {
            return if row.is_empty() {
                Ok(None)
            } else {
                Err("incomplete_command".into())
            };
        }
        let end = buf.iter().position(|b| *b == b'\n');
        let n = end.unwrap_or(buf.len());
        if row.len() + n > limit {
            return Err("input_too_large".into());
        }
        row.extend_from_slice(&buf[..n]);
        input.consume(n + usize::from(end.is_some()));
        if end.is_some() {
            return Ok(Some(row));
        }
    }
}

pub async fn write_line(out: &mut (impl AsyncWrite + Unpin), line: &str) -> Result<()> {
    tokio::time::timeout(Duration::from_secs(5), async {
        out.write_all(line.as_bytes()).await?;
        out.write_all(b"\n").await?;
        out.flush().await
    })
    .await
    .map_err(|_| "ipc_write_timeout")?
    .map_err(|_| "ipc_write_failed".into())
}

#[cfg(unix)]
mod unix {
    use super::*;
    use crate::limits::try_lock;
    use std::{
        fs::{self, File},
        os::unix::fs::{FileTypeExt, MetadataExt, PermissionsExt},
        path::PathBuf,
    };
    use tokio::net::{UnixListener, UnixStream};

    pub type Peer = UnixStream;
    pub type Client = UnixStream;
    pub struct Listener {
        listener: UnixListener,
        path: PathBuf,
        _lock: File,
    }

    pub fn endpoint(limits: &Limits, profile: &str) -> PathBuf {
        limits.directory().join(format!("engine-{profile}.sock"))
    }

    impl Listener {
        pub fn bind(limits: &Limits, profile: &str) -> Result<Self> {
            let path = endpoint(limits, profile);
            let lock = try_lock(&path.with_extension("lock"))?.ok_or("engine_already_running")?;
            // Only the lock owner may reclaim a socket left by an unclean shutdown.
            match fs::symlink_metadata(&path) {
                Ok(m) if m.file_type().is_socket() && m.uid() == unsafe { libc::geteuid() } => {
                    fs::remove_file(&path).map_err(|_| "ipc_bind_failed")?;
                }
                Err(e) if e.kind() == io::ErrorKind::NotFound => {}
                _ => return Err("unsafe_state".into()),
            }
            let listener = UnixListener::bind(&path).map_err(|_| "ipc_bind_failed")?;
            fs::set_permissions(&path, fs::Permissions::from_mode(0o600))
                .map_err(|_| "unsafe_state")?;
            Ok(Self {
                listener,
                path,
                _lock: lock,
            })
        }

        pub async fn accept(&mut self) -> io::Result<Peer> {
            loop {
                let (stream, _) = self.listener.accept().await?;
                // SAFETY: geteuid has no arguments and only reads the current uid.
                if stream.peer_cred()?.uid() == unsafe { libc::geteuid() } {
                    return Ok(stream);
                }
            }
        }
    }
    impl Drop for Listener {
        fn drop(&mut self) {
            let _ = fs::remove_file(&self.path);
        }
    }
    pub async fn connect(limits: &Limits, profile: &str) -> Result<Client> {
        let stream = UnixStream::connect(endpoint(limits, profile))
            .await
            .map_err(|_| "engine_unavailable")?;
        // SAFETY: geteuid has no arguments and only reads the current uid.
        if stream.peer_cred().map_err(|_| "ipc_identity")?.uid() != unsafe { libc::geteuid() } {
            return Err("ipc_identity".into());
        }
        Ok(stream)
    }
}

#[cfg(windows)]
#[path = "windows.rs"]
mod windows;
