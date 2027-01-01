use super::*;
use std::{
    ffi::CStr,
    os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle},
    ptr::null_mut,
};
use tokio::net::windows::named_pipe::{
    ClientOptions, NamedPipeClient, NamedPipeServer, ServerOptions,
};
use windows_sys::Win32::{
    Foundation::{LocalFree, ERROR_PIPE_BUSY, HANDLE},
    Security::{
        Authorization::{
            ConvertSidToStringSidA, ConvertStringSecurityDescriptorToSecurityDescriptorA,
            SDDL_REVISION_1,
        },
        GetTokenInformation, TokenUser, SECURITY_ATTRIBUTES, SECURITY_MAX_SID_SIZE, TOKEN_QUERY,
        TOKEN_USER,
    },
    System::{
        Pipes::GetNamedPipeServerProcessId,
        Threading::{
            GetCurrentProcess, OpenProcess, OpenProcessToken, PROCESS_QUERY_LIMITED_INFORMATION,
        },
    },
};

pub type Peer = NamedPipeServer;
pub type Client = NamedPipeClient;

fn user_sid(process: HANDLE) -> io::Result<String> {
    // SAFETY: process is a live process handle. The token is owned for this
    // call and TOKEN_USER plus its inline SID fit the aligned buffer below.
    unsafe {
        let mut token = null_mut();
        if OpenProcessToken(process, TOKEN_QUERY, &mut token) == 0 {
            return Err(io::Error::last_os_error());
        }
        let token = OwnedHandle::from_raw_handle(token);
        const SIZE: usize = size_of::<TOKEN_USER>() + SECURITY_MAX_SID_SIZE as usize;
        let mut storage = [0usize; SIZE.div_ceil(size_of::<usize>())];
        let mut len = 0;
        if GetTokenInformation(
            token.as_raw_handle(),
            TokenUser,
            storage.as_mut_ptr().cast(),
            size_of_val(&storage) as u32,
            &mut len,
        ) == 0
        {
            return Err(io::Error::last_os_error());
        }
        let sid = (*storage.as_ptr().cast::<TOKEN_USER>()).User.Sid;
        let mut raw = null_mut();
        if ConvertSidToStringSidA(sid, &mut raw) == 0 {
            return Err(io::Error::last_os_error());
        }
        let sid = CStr::from_ptr(raw.cast()).to_string_lossy().into_owned();
        LocalFree(raw.cast());
        Ok(sid)
    }
}

fn identity() -> Result<String> {
    // SAFETY: this pseudo-handle is valid in the current process and is not owned.
    user_sid(unsafe { GetCurrentProcess() }).map_err(|_| "ipc_identity".into())
}

fn address(sid: &str, profile: &str) -> String {
    format!(r"\\.\pipe\hana-engine-v1-{sid}-{profile}")
}

fn instance(path: &str, sid: &str, first: bool) -> io::Result<Peer> {
    let sddl = format!("D:P(A;;GA;;;{sid})\0");
    // SAFETY: the nul-terminated SDDL contains only the OS-provided SID.
    // The descriptor remains valid for CreateNamedPipeW and is freed once.
    unsafe {
        let mut descriptor = null_mut();
        if ConvertStringSecurityDescriptorToSecurityDescriptorA(
            sddl.as_ptr(),
            SDDL_REVISION_1,
            &mut descriptor,
            null_mut(),
        ) == 0
        {
            return Err(io::Error::last_os_error());
        }
        let mut security = SECURITY_ATTRIBUTES {
            nLength: size_of::<SECURITY_ATTRIBUTES>() as u32,
            lpSecurityDescriptor: descriptor,
            bInheritHandle: 0,
        };
        let pipe = ServerOptions::new()
            .first_pipe_instance(first)
            .reject_remote_clients(true)
            .create_with_security_attributes_raw(path, (&raw mut security).cast());
        LocalFree(descriptor);
        pipe
    }
}

pub struct Listener {
    path: String,
    sid: String,
    pending: Peer,
}
impl Listener {
    pub fn bind(_: &Limits, profile: &str) -> Result<Self> {
        let sid = identity()?;
        let path = address(&sid, profile);
        let pending = instance(&path, &sid, true).map_err(|e| {
            if e.kind() == io::ErrorKind::PermissionDenied {
                "engine_already_running"
            } else {
                "ipc_bind_failed"
            }
        })?;
        Ok(Self { path, sid, pending })
    }
    pub async fn accept(&mut self) -> io::Result<Peer> {
        let connection = self.pending.connect().await;
        let next = instance(&self.path, &self.sid, false)?;
        let peer = std::mem::replace(&mut self.pending, next);
        // A local client can open and close between pipe creation and connect.
        // Replace that pipe instance as well, so the listener can keep accepting.
        match connection {
            Err(e) if e.kind() == io::ErrorKind::BrokenPipe => {
                Err(io::ErrorKind::ConnectionAborted.into())
            }
            Err(e) => Err(e),
            Ok(()) => Ok(peer),
        }
    }
}

fn server_identity(pipe: &Client) -> io::Result<String> {
    // SAFETY: pipe and the output PID are valid throughout the query.
    unsafe {
        let mut pid = 0;
        if GetNamedPipeServerProcessId(pipe.as_raw_handle(), &mut pid) == 0 {
            return Err(io::Error::last_os_error());
        }
        let process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
        if process.is_null() {
            return Err(io::Error::last_os_error());
        }
        let process = OwnedHandle::from_raw_handle(process);
        user_sid(process.as_raw_handle())
    }
}

pub async fn connect(_: &Limits, profile: &str) -> Result<Client> {
    let sid = identity()?;
    let path = address(&sid, profile);
    for _ in 0..50 {
        match ClientOptions::new().open(&path) {
            Ok(pipe) => {
                if server_identity(&pipe).map_err(|_| "ipc_identity")? != sid {
                    return Err("ipc_identity".into());
                }
                return Ok(pipe);
            }
            Err(e) if e.raw_os_error() == Some(ERROR_PIPE_BUSY as i32) => {
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
            Err(_) => return Err("engine_unavailable".into()),
        }
    }
    Err("engine_busy".into())
}
