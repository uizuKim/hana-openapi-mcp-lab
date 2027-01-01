"""Shared validation for the local instrument index (kept identical in both CLIs)."""

import os
import stat
import sys
from pathlib import Path

MIN_SQLITE = (3, 54, 0)
FILES = ("v1.sqlite3", "v1.sqlite3-journal", "v1.sqlite3-wal", "v1.sqlite3-shm")


def windows_acl(path):
    # Only the current user, LocalSystem and Administrators may modify this object.
    import ctypes as c

    ptr, u32 = c.c_void_p, c.c_uint32
    api = c.WinDLL("advapi32")
    kernel = c.WinDLL("kernel32")
    owner, acl, descriptor = ptr(), ptr(), ptr()
    query = api.GetNamedSecurityInfoW
    query.argtypes = [c.c_wchar_p, u32, u32, ptr, ptr, ptr, ptr, ptr]
    if query(str(path), 1, 5, c.byref(owner), None, c.byref(acl), None, c.byref(descriptor)):
        return False
    try:
        token, required = c.create_string_buffer(256), u32()
        # GetCurrentProcessToken() is a Windows SDK pseudo handle.
        if not (owner and acl and api.GetTokenInformation(
            ptr(-4), 1, token, c.sizeof(token), c.byref(required)
        )):
            return False
        user = ptr.from_buffer(token)

        def trusted(sid):
            return (
                api.EqualSid(sid, user)
                or api.IsWellKnownSid(sid, 22)  # LocalSystem
                or api.IsWellKnownSid(sid, 26)  # Administrators
            )

        if not trusted(owner):
            return False
        # No null ACL, unknown ACE types or untrusted write/delete/ownership grants.
        for index in range(c.c_uint16.from_address(acl.value + 4).value):
            entry = ptr()
            if not api.GetAce(acl, index, c.byref(entry)) or not entry:
                return False
            kind, flags = (c.c_ubyte * 2).from_address(entry.value)
            if flags & 8 or kind == 1:  # INHERIT_ONLY or ACCESS_DENIED
                continue
            if kind != 0:
                return False
            if u32.from_address(entry.value + 4).value & 0x500D0156:
                # OWNER RIGHTS (S-1-3-4) represents the owner checked above.
                sid = ptr(entry.value + 8)
                if not (trusted(sid) or api.IsWellKnownSid(sid, 71)):
                    return False
        return True
    finally:
        kernel.LocalFree(descriptor)


def check_node(path, *, directory, system=False):
    meta = path.lstat()
    valid_type = stat.S_ISDIR if directory else stat.S_ISREG
    if (not valid_type(meta.st_mode) or (not directory and meta.st_nlink != 1)
            or getattr(meta, "st_file_attributes", 0) & 1024):
        raise PermissionError
    if os.name == "nt":
        if not windows_acl(path):
            raise PermissionError
    elif (meta.st_uid != os.geteuid() and not (system and meta.st_uid == 0)) or meta.st_mode & 0o022:
        raise PermissionError
    return meta


def trusted_dir(directory, *, create=False, system=False):
    # Do not silently resolve user symlinks or a ".." component.
    path = Path(directory).absolute()
    if ".." in path.parts:
        raise PermissionError
    if sys.platform == "darwin" and path.parts[1:2] in (("tmp",), ("var",)):
        path = Path("/private").joinpath(*path.parts[1:])
    for parent in reversed(path.parents):
        if parent == parent.parent:
            continue
        try:
            meta = parent.lstat()
        except FileNotFoundError:
            if not create:
                raise
            parent.mkdir(mode=0o700, exist_ok=True)
            meta = parent.lstat()
        if not stat.S_ISDIR(meta.st_mode) or getattr(meta, "st_file_attributes", 0) & 1024:
            raise PermissionError
        if os.name != "nt" and (
            meta.st_uid not in (0, os.geteuid())
            or (meta.st_mode & 0o022 and not meta.st_mode & stat.S_ISVTX)
        ):
            raise PermissionError
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    check_node(path, directory=True, system=system)
    return path


def prepare_cache(directory, *, create=False):
    folder = trusted_dir(directory, create=create)
    present = set()
    for name in FILES:
        try:
            check_node(folder / name, directory=False)
            present.add(name)
        except FileNotFoundError:
            pass
    path = folder / FILES[0]
    if FILES[0] not in present:
        if present:
            raise PermissionError
        if not create:
            raise FileNotFoundError
        try:
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        except FileExistsError:
            pass
        check_node(path, directory=False)
    return path


def open_cache(path, *, readonly, timeout):
    import apsw

    if tuple(map(int, apsw.sqlitelibversion().split("."))) < MIN_SQLITE:
        raise PermissionError
    flags = apsw.SQLITE_OPEN_READONLY if readonly else apsw.SQLITE_OPEN_READWRITE
    db = apsw.Connection(str(path), flags=flags | apsw.SQLITE_OPEN_NOFOLLOW)
    db.set_busy_timeout(timeout)
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA temp_store=MEMORY")
    return db
