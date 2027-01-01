"""Native key stores only. Public profile names and token references are not secrets."""

import ctypes as ct
import os
import subprocess
import sys

from protocol import Failure, decode, encode

SERVICE = "io.github.uizukim.hana-secure.v1"
MAX_ENTRY = 2560


def _windows(action, name, raw):
    from ctypes import wintypes as w

    class Credential(ct.Structure):
        _fields_ = [
            ("Flags", w.DWORD),
            ("Type", w.DWORD),
            ("TargetName", w.LPWSTR),
            ("Comment", w.LPWSTR),
            ("LastWritten", w.FILETIME),
            ("CredentialBlobSize", w.DWORD),
            ("CredentialBlob", ct.POINTER(w.BYTE)),
            ("Persist", w.DWORD),
            ("AttributeCount", w.DWORD),
            ("Attributes", w.LPVOID),
            ("TargetAlias", w.LPWSTR),
            ("UserName", w.LPWSTR),
        ]

    dll = ct.WinDLL("Advapi32.dll", use_last_error=True)
    ptr = ct.POINTER(Credential)
    dll.CredReadW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ct.POINTER(ptr)]
    dll.CredWriteW.argtypes = [ptr, w.DWORD]
    dll.CredDeleteW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD]
    dll.CredFree.argtypes = [ct.c_void_p]
    dll.CredFree.restype = None
    target = SERVICE + "/" + name
    if action == "read":
        entry = ptr()
        if dll.CredReadW(target, 1, 0, ct.byref(entry)):
            try:
                size = entry.contents.CredentialBlobSize
                if not 0 < size <= MAX_ENTRY or not entry.contents.CredentialBlob:
                    raise Failure("vault_corrupt")
                return ct.string_at(entry.contents.CredentialBlob, size)
            finally:
                dll.CredFree(entry)
    elif action == "delete":
        if dll.CredDeleteW(target, 1, 0):
            return None
    else:
        buf = (w.BYTE * len(raw)).from_buffer_copy(raw)
        # CRED_TYPE_GENERIC, CRED_PERSIST_LOCAL_MACHINE. Windows 사용자별로 저장한다.
        entry = Credential(
            Type=1,
            TargetName=target,
            CredentialBlobSize=len(raw),
            CredentialBlob=buf,
            Persist=2,
            UserName=name,
        )
        try:
            if dll.CredWriteW(ct.byref(entry), 0):
                return None
        finally:
            ct.memset(buf, 0, len(raw))
    if action != "write" and ct.get_last_error() == 1168:
        return None
    raise Failure("vault_unavailable")


def _linux(action, name, raw):
    args = {
        "read": ["lookup"],
        "write": ["store", "--label=Hana Secure CLI"],
        "delete": ["clear"],
    }[action]
    # @rule secret-tool에 비밀값을 넘길 때는 표준 입력만 사용한다.
    result = subprocess.run(
        ["/usr/bin/secret-tool", *args, "application", SERVICE, "profile", name],
        input=raw,
        capture_output=True,
        timeout=20,
        check=False,
    )
    if (
        result.returncode == 1
        and action != "write"
        and not result.stderr
        and not result.stdout
    ):
        return None
    if result.returncode != 0:
        raise Failure("vault_unavailable")
    return result.stdout.rstrip(b"\n") if action == "read" else None


def _mac_write(name, raw):
    """Update the value in place so an existing item's access list survives rotation."""
    security = ct.CDLL("/System/Library/Frameworks/Security.framework/Security")
    core = ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    ref = ct.c_void_p

    def function(lib, symbol, result, *args):
        fn = getattr(lib, symbol)
        fn.argtypes = args
        fn.restype = result
        return fn

    make_text = function(core, "CFStringCreateWithCString", ref, ref, ct.c_char_p, ct.c_uint32)
    make_data = function(core, "CFDataCreate", ref, ref, ct.c_char_p, ct.c_long)
    make_dict = function(core, "CFDictionaryCreate", ref, ref, ct.POINTER(ref),
                         ct.POINTER(ref), ct.c_long, ref, ref)
    key_callbacks = ct.addressof(ct.c_byte.in_dll(core, "kCFTypeDictionaryKeyCallBacks"))
    value_callbacks = ct.addressof(ct.c_byte.in_dll(core, "kCFTypeDictionaryValueCallBacks"))
    release = function(core, "CFRelease", None, ref)
    update = function(security, "SecItemUpdate", ct.c_int32, ref, ref)
    add = function(security, "SecItemAdd", ct.c_int32, ref, ref)
    owned = []

    def keep(value):
        if not value:
            raise Failure("vault_unavailable")
        owned.append(value)
        return value

    def key(symbol):
        return ref.in_dll(security, symbol).value

    def mapping(items):
        array = ref * len(items)
        return keep(make_dict(None, array(*map(key, items)), array(*items.values()),
                              len(items), key_callbacks, value_callbacks))

    try:
        query = dict(
            kSecClass=key("kSecClassGenericPassword"),
            kSecAttrService=keep(make_text(None, SERVICE.encode(), 0x08000100)),
            kSecAttrAccount=keep(make_text(None, name.encode(), 0x08000100)),
        )
        value = dict(kSecValueData=keep(make_data(None, raw, len(raw))))
        status = update(mapping(query), mapping(value))
        if status == -25300:  # errSecItemNotFound
            status = add(mapping(query | value), None)
        if status:
            raise Failure("vault_unavailable")
    finally:
        for item in reversed(owned):
            release(item)


def _mac(action, name, raw):
    from keyring.backends.macOS import Keyring

    vault = Keyring()
    if action == "write":
        _mac_write(name, raw)
    else:
        value = vault.get_password(SERVICE, name)
        if value is not None:
            if action == "read":
                return value.encode("utf-8")
            vault.delete_password(SERVICE, name)
    return None


def _native(action, name, raw=b""):
    try:
        if os.name == "nt":
            return _windows(action, name, raw)
        if sys.platform.startswith("linux"):
            return _linux(action, name, raw)
        if sys.platform == "darwin":
            return _mac(action, name, raw)
    except Failure:
        raise
    except Exception:
        raise Failure("vault_unavailable") from None
    raise Failure("vault_unavailable")


class Vault:
    def read(self, name):
        raw = _native("read", name)
        if raw is None:
            return None
        if not 0 < len(raw) <= MAX_ENTRY:
            raise Failure("vault_corrupt")
        try:
            value = decode(raw)
        except Failure:
            raise Failure("vault_corrupt") from None
        if not isinstance(value, dict):
            raise Failure("vault_corrupt")
        return value

    def write(self, name, value):
        raw = encode(value)
        if len(raw) > MAX_ENTRY:
            raise Failure("vault_entry_too_large")
        _native("write", name, raw)
        if self.read(name) != value:
            raise Failure("vault_verify_failed")

    def delete(self, name):
        _native("delete", name)
        if self.read(name) is not None:
            raise Failure("vault_verify_failed")
