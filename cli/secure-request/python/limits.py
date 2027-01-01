"""Cooperating Python and Rust processes use the same file names, locks and clock."""

import ctypes
import errno
import os
import stat
import time
from contextlib import contextmanager
from pathlib import Path

from protocol import Failure

if os.name == "nt":
    import msvcrt

    _ticks = ctypes.WinDLL("kernel32").GetTickCount64
    _ticks.restype = ctypes.c_ulonglong
else:
    import fcntl

SLOTS = 10
COOLDOWN_MS = 1020
TIMEOUT = 75


def ticks():
    if os.name == "nt":
        return _ticks()
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC) // 1_000_000


def _safe(info, directory):
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(info.st_mode) or (not directory and info.st_nlink != 1):
        raise Failure("unsafe_state")
    if os.name == "nt":
        if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise Failure("unsafe_state")
    elif info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise Failure("unsafe_state")


def _open(path):
    if path.is_symlink():
        raise Failure("unsafe_state")
    flags = (
        os.O_RDWR
        | os.O_CREAT
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    fd = os.open(path, flags, 0o600)
    stream = os.fdopen(fd, "r+b", buffering=0)
    try:
        _safe(os.fstat(fd), False)
        _safe(path.lstat(), False)
        return stream
    except BaseException:
        stream.close()
        raise


def _try_lock(stream, shared=False):
    stream.seek(0)
    try:
        if os.name == "nt":
            mode = msvcrt.LK_NBRLCK if shared else msvcrt.LK_NBLCK
            msvcrt.locking(stream.fileno(), mode, 1)
        else:
            mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
            fcntl.flock(stream.fileno(), mode | fcntl.LOCK_NB)
        return True
    except OSError as exc:
        if exc.errno in (errno.EAGAIN, errno.EACCES, errno.EDEADLK):
            return False
        raise


def _mark(stream, value):
    stream.seek(0)
    raw = str(value).encode("ascii")
    if stream.write(raw) != len(raw):
        raise Failure("state_unavailable")
    stream.truncate(len(raw))
    stream.flush()
    os.fsync(stream.fileno())


def _ready(stream):
    raw = stream.read(32)
    if not raw:
        return True
    now = ticks()
    if not raw.isdigit() or len(raw) > 19 or int(raw) > now:
        # @edge 이전 프로세스가 요청 중 종료되었거나 시계가 초기화되면 한 구간을 다시 기다린다.
        _mark(stream, now)
        return False
    return now - int(raw) >= COOLDOWN_MS


class Limits:
    def __init__(self, root=None):
        try:
            self.root = root or Path.home() / ".hana-secure-v1"
            self.root.mkdir(mode=0o700, exist_ok=True)
            _safe(self.root.lstat(), True)
        except OSError:
            raise Failure("state_unavailable") from None

    def streams(self, key, count):
        """@rule 앱 키로 슬롯을 잠근다. 같은 프로필을 쓰는 REST 요청은 별도로 처리한다."""
        slots = []
        try:
            for i in range(2):
                stream = _open(self.root / f"w-{key}-{i}")
                try:
                    if _try_lock(stream):
                        slots.append(stream)
                        if len(slots) == count:
                            return slots
                    else:
                        stream.close()
                except BaseException:
                    stream.close()
                    raise
            raise Failure("connection_limit")
        except OSError:
            raise Failure("state_unavailable") from None
        finally:
            if len(slots) != count:
                for slot in slots:
                    slot.close()

    @contextmanager
    def lock(self, name, *, shared=False):
        try:
            with _open(self.root / name) as stream:
                end = time.monotonic() + TIMEOUT
                while not _try_lock(stream, shared):
                    if time.monotonic() >= end:
                        raise Failure("lock_timeout")
                    time.sleep(0.012)
                yield stream
        except OSError:
            raise Failure("state_unavailable") from None

    @contextmanager
    def registration(self, name, *, change=False):
        # Rust와 공유하는 상품별 등록 번호다. 키와 계좌 정보는 저장하지 않는다.
        with self.lock("r-" + name, shared=not change) as stream:
            raw = stream.read(21)
            if raw and (len(raw) > 20 or not raw.isdigit()):
                raise Failure("state_unavailable")
            revision = int(raw or b"0")
            if revision >= 1 << 64:
                raise Failure("state_unavailable")
            if change:
                if revision == (1 << 64) - 1:
                    raise Failure("state_unavailable")
                revision += 1
                _mark(stream, revision)
            yield revision

    @contextmanager
    def slot(self, key):
        """@source https://developers.hanaw.com/apis/rate-limit
        @rule 같은 App Key를 쓰는 모든 프로세스가 10개 슬롯을 공유한다.
        @edge 발급·조회·재시도도 각각 슬롯 하나를 차지한다. 응답을 받은 뒤부터 시간을 잰다.
        """
        end = time.monotonic() + TIMEOUT
        try:
            while time.monotonic() < end:
                for i in range(SLOTS):
                    with _open(self.root / f"q-{key}-{i}") as stream:
                        if not _try_lock(stream) or not _ready(stream):
                            continue
                        _mark(stream, "X")
                        try:
                            yield
                        finally:
                            _mark(stream, ticks())
                        return
                time.sleep(0.025)
        except OSError:
            raise Failure("state_unavailable") from None
        raise Failure("quota_timeout")
