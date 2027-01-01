//! Shared guard for the instrument cache. Keep both CLI copies identical.
use std::{
    fs::{self, OpenOptions},
    io::{self, ErrorKind},
    path::{Component, Path, PathBuf},
};
const FILES: [&str; 4] = [
    "v1.sqlite3",
    "v1.sqlite3-journal",
    "v1.sqlite3-wal",
    "v1.sqlite3-shm",
];

fn require(valid: bool) -> io::Result<()> {
    if valid {
        Ok(())
    } else {
        Err(ErrorKind::PermissionDenied.into())
    }
}

#[cfg(windows)]
fn verify_acl(path: &Path, directory: bool) -> io::Result<()> {
    use std::{
        os::windows::{fs::OpenOptionsExt, io::AsRawHandle},
        ptr::{addr_of, null_mut},
    };
    use windows_sys::Win32::{
        Foundation::LocalFree,
        Security::{
            Authorization::{GetSecurityInfo, SE_FILE_OBJECT},
            *,
        },
        Storage::FileSystem::{
            GetFileInformationByHandle, BY_HANDLE_FILE_INFORMATION, FILE_FLAG_BACKUP_SEMANTICS,
            FILE_FLAG_OPEN_REPARSE_POINT,
        },
    };

    let file = OpenOptions::new()
        .access_mode(0x0002_0080) // READ_CONTROL | FILE_READ_ATTRIBUTES
        .custom_flags(FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT)
        .open(path)?;
    let handle = file.as_raw_handle();
    struct Descriptor(PSECURITY_DESCRIPTOR);
    impl Drop for Descriptor {
        fn drop(&mut self) {
            unsafe {
                LocalFree(self.0);
            }
        }
    }
    // The OS owns the layout of the descriptor. All ACE pointers remain valid
    // until the enclosing LocalFree guard drops, including on early returns.
    unsafe {
        let mut info = BY_HANDLE_FILE_INFORMATION::default();
        require(
            GetFileInformationByHandle(handle, &mut info) != 0
                && info.dwFileAttributes & 1024 == 0
                && (directory || info.nNumberOfLinks == 1),
        )?;
        let (mut owner, mut acl, mut sd) = (null_mut(), null_mut(), null_mut());
        require(
            GetSecurityInfo(
                handle,
                SE_FILE_OBJECT,
                OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
                &mut owner,
                null_mut(),
                &mut acl,
                null_mut(),
                &mut sd,
            ) == 0,
        )?;
        let _descriptor = Descriptor(sd);
        require(!owner.is_null() && !acl.is_null())?;
        let mut buffer = [0usize; 64];
        let mut size = 0;
        // Windows SDK GetCurrentProcessToken() pseudo handle.
        require(
            GetTokenInformation(
                (-4isize) as _,
                TokenUser,
                buffer.as_mut_ptr().cast(),
                std::mem::size_of_val(&buffer) as u32,
                &mut size,
            ) != 0,
        )?;
        let user = (*buffer.as_ptr().cast::<TOKEN_USER>()).User.Sid;
        let trusted = |sid| {
            EqualSid(sid, user) != 0
                || IsWellKnownSid(sid, WinLocalSystemSid) != 0
                || IsWellKnownSid(sid, WinBuiltinAdministratorsSid) != 0
        };
        require(trusted(owner))?;
        for i in 0..(*acl).AceCount {
            let mut raw = null_mut();
            require(GetAce(acl, u32::from(i), &mut raw) != 0 && !raw.is_null())?;
            let header = &*raw.cast::<ACE_HEADER>();
            if header.AceFlags & 8 != 0 || header.AceType == 1 {
                continue;
            } // inherit-only or deny
            require(header.AceType == 0)?;
            let entry = raw.cast::<ACCESS_ALLOWED_ACE>();
            // File/directory mutations, delete, owner, DACL, generic write or all.
            if (*entry).Mask & 0x500d_0156 != 0 {
                // OWNER RIGHTS (S-1-3-4) represents the owner checked above.
                let sid = addr_of!((*entry).SidStart).cast_mut().cast();
                require(trusted(sid) || IsWellKnownSid(sid, WinCreatorOwnerRightsSid) != 0)?;
            }
        }
    }
    Ok(())
}

fn check_type(meta: &fs::Metadata, directory: bool) -> io::Result<()> {
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        require(meta.file_attributes() & 1024 == 0)?;
    }
    require(if directory {
        meta.is_dir()
    } else {
        meta.is_file()
    })
}

pub fn check_node(path: &Path, directory: bool, _system: bool) -> io::Result<()> {
    let meta = path.symlink_metadata()?;
    check_type(&meta, directory)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        require(
            (meta.uid() == unsafe { libc::geteuid() } || (_system && meta.uid() == 0))
                && meta.mode() & 0o022 == 0
                && (directory || meta.nlink() == 1),
        )?;
    }
    #[cfg(windows)]
    verify_acl(path, directory).map_err(|_| io::Error::from(ErrorKind::PermissionDenied))?;
    Ok(())
}

fn mkdir(path: &Path) -> io::Result<()> {
    let builder = fs::DirBuilder::new();
    #[cfg(unix)]
    let builder = {
        use std::os::unix::fs::DirBuilderExt;
        let mut builder = builder;
        builder.mode(0o700);
        builder
    };
    match builder.create(path) {
        Err(e) if e.kind() == ErrorKind::AlreadyExists => Ok(()),
        result => result,
    }
}

pub fn trusted_dir(path: &Path, create: bool, system: bool) -> io::Result<PathBuf> {
    require(!path.components().any(|p| p == Component::ParentDir))?;
    let path = std::path::absolute(path)?;
    #[cfg(target_os = "macos")]
    let path = if path.starts_with("/var") || path.starts_with("/tmp") {
        Path::new("/private").join(path.strip_prefix("/").unwrap())
    } else {
        path
    };
    let parents: Vec<_> = path.ancestors().skip(1).collect();
    for parent in parents.into_iter().rev().skip(1) {
        let meta = match parent.symlink_metadata() {
            Err(e) if create && e.kind() == ErrorKind::NotFound => {
                mkdir(parent)?;
                parent.symlink_metadata()?
            }
            info => info?,
        };
        check_type(&meta, true)?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::MetadataExt;
            require(
                (meta.uid() == 0 || meta.uid() == unsafe { libc::geteuid() })
                    && (meta.mode() & 0o022 == 0 || meta.mode() & 0o1000 != 0),
            )?;
        }
    }
    if create {
        mkdir(&path)?;
    }
    check_node(&path, true, system)?;
    Ok(path)
}

pub fn prepare_cache(folder: &Path, create: bool) -> io::Result<PathBuf> {
    require(rusqlite::version_number() >= 3_054_000)?;
    let folder = trusted_dir(folder, create, false)?;
    let mut present = [false; FILES.len()];
    for (i, name) in FILES.iter().enumerate() {
        match check_node(&folder.join(name), false, false) {
            Err(e) if e.kind() == ErrorKind::NotFound => (),
            result => {
                result?;
                present[i] = true;
            }
        }
    }
    let path = folder.join(FILES[0]);
    if !present[0] {
        require(!present[1..].contains(&true))?;
        if !create {
            return Err(ErrorKind::NotFound.into());
        }
        let mut options = OpenOptions::new();
        options.create_new(true).write(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            options.mode(0o600);
        }
        match options.open(&path) {
            Err(e) if e.kind() == ErrorKind::AlreadyExists => (),
            result => drop(result?),
        }
        check_node(&path, false, false)?;
    }
    Ok(path)
}

#[cfg(test)]
#[test]
fn sqlite_release_floor() {
    println!("SQLite {}", rusqlite::version());
    assert!(rusqlite::version_number() >= 3_054_000);
}
