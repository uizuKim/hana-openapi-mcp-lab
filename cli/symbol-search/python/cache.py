"""One SQLite transaction serializes refreshes across both CLIs on this machine."""

import hashlib
import http.client
import json
import ssl
import struct
import time

from cache_guard import open_cache, prepare_cache
from instruments import FILES, MAX_ZIP, PRIORITY, ROOT, Problem, merge, records
from search import terms

DAY = 86400
HOST = "developers.hanaw.com"
SCHEMA = (ROOT / "schema.sql").read_text("utf8")


def connect(directory, readonly=False):
    try:
        path = prepare_cache(directory, create=not readonly)
    except FileNotFoundError:
        raise Problem("cache_missing") from None
    except OSError:
        raise Problem("unsafe_cache") from None
    try:
        db = open_cache(path, readonly=readonly, timeout=240000)
    except ImportError:
        raise Problem("apsw_required") from None
    except PermissionError:
        raise Problem("unsafe_cache") from None
    if not readonly:
        db.execute(SCHEMA)
    return db


class Remote:
    def __init__(self):
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.context.load_default_certs()
        self.context.minimum_version = ssl.TLSVersion.TLSv1_2

    def request(self, source, method):
        # @source https://developers.hanaw.com/apis/symbol-master
        # @rule 공식 목록의 URL만 요청한다. 응답을 파일 경로로 사용하지 않는다.
        if source not in FILES or method not in ("HEAD", "GET", "RANGE"):
            raise Problem("invalid_source")
        conn = http.client.HTTPSConnection(HOST, timeout=10, context=self.context)
        try:
            headers = {"Accept-Encoding": "identity"}
            probe = method == "RANGE"
            if probe:
                headers["Range"] = "bytes=0-29"
            conn.request(
                "GET" if probe else method, f"/master/{source}.cod.zip", headers=headers
            )
            response = conn.getresponse()
            if response.status != (206 if probe else 200):
                raise Problem("master_unavailable", source)
            size = int(response.getheader("Content-Length", "0"))
            if probe:
                span = response.getheader("Content-Range", "")
                if size != 30 or not span.startswith("bytes 0-29/"):
                    raise Problem("metadata_unavailable", source)
                size = int(span.split("/")[1])
            tag = response.getheader("ETag", "").strip()
            modified = response.getheader("Last-Modified", "").strip()
            if not 0 < size <= MAX_ZIP or not (tag or modified):
                raise Problem("metadata_unavailable", source)
            body = None
            if method != "HEAD":
                expected = 30 if probe else size
                body = response.read(expected + 1)
                if len(body) != expected:
                    raise Problem("incomplete_download", source)
            return (tag, modified, size), body
        except (OSError, http.client.HTTPException, ValueError):
            raise Problem("master_unavailable", source) from None
        finally:
            conn.close()


def identical(old, new):
    # @rule 강한 ETag가 있으면 우선한다. 없으면 수정 일시와 파일 크기로 비교한다.
    if old[2] != new[2]:
        return False
    if old[0] and new[0]:
        return old[0] == new[0]
    return bool(old[1] and new[1] and old[1] == new[1])


def fingerprint(raw, source):
    """@edge 서버마다 ETag가 다를 수 있어 ZIP의 첫 30바이트에서 CRC32와 원본 크기를 읽는다."""
    if len(raw) < 30 or raw[:4] != b"PK\x03\x04" or raw[6] & 9:
        raise Problem("metadata_unavailable", source)
    crc = struct.unpack_from("<I", raw, 14)[0]
    size = struct.unpack_from("<I", raw, 22)[0]
    if not 0 < size <= 40 * 1024 * 1024:
        raise Problem("metadata_unavailable", source)
    return crc, size


def sync_file(db, source, remote, clock):
    probes = 0
    old = db.execute(
        "SELECT etag,modified,size,checked FROM archives WHERE source=?", (source,)
    ).fetchone()
    if old:
        if old[3] > clock():
            raise Problem("clock_changed", source)
        if clock() - old[3] < DAY:
            return 0, 0, 0
        current, _ = remote.request(source, "HEAD")
        if identical(old, current):
            db.execute(
                "UPDATE archives SET checked=? WHERE source=?", (clock(), source)
            )
            return 1, 0, 0
        probes = 1
        current, header = remote.request(source, "RANGE")
        previous = db.execute(
            "SELECT substr(body,1,30) FROM archives WHERE source=?", (source,)
        ).fetchone()[0]
        if fingerprint(previous, source) == fingerprint(header, source):
            db.execute(
                "UPDATE archives SET etag=?,modified=?,size=?,checked=? WHERE source=?",
                (*current, clock(), source),
            )
            return 1, 1, 0
    metadata, body = remote.request(source, "GET")
    if old and fingerprint(header, source) != fingerprint(body, source):
        raise Problem("source_changed_during_update", source)
    # @edge 무결성과 레코드 형식을 검증한 파일만 저장한다. 인덱스는 전체 검증 후 교체한다.
    for _ in records(source, body):
        pass
    db.execute(
        "INSERT OR REPLACE INTO archives VALUES(?,?,?,?,?,?)",
        (source, *metadata, body, clock()),
    )
    return int(bool(old)), probes, 1


def revision(files):
    sha = hashlib.sha256(b"hana-symbol-v1.2\n")
    for name in ("aliases.json", "sources.json"):
        sha.update((ROOT / name).read_bytes().replace(b"\r\n", b"\n"))
    for source, body in files:
        sha.update(source.encode("ascii"))
        sha.update(hashlib.sha256(body).digest())
    return sha.hexdigest()


def rebuild(db, files):
    db.execute("DELETE FROM terms")
    db.execute("DELETE FROM instrument")
    count = 0
    term_rows = []
    for count, row in enumerate(merge(files), 1):
        data = json.dumps(row, ensure_ascii=False, separators=(",", ":"))
        venues = "," + ",".join(row["venues"]) + ","
        db.execute(
            "INSERT INTO instrument VALUES(?,?,?,?)",
            (count, row["asset"], venues, data),
        )
        term_rows.extend(
            (t, count, k, PRIORITY[row["asset"]], len(t)) for t, k in terms(row).items()
        )
    if not count:
        raise Problem("empty_index")
    db.executemany("INSERT INTO terms VALUES(?,?,?,?,?)", sorted(term_rows))
    # @rule FTS5가 없는 환경도 같은 순위를 반환하도록 기본 색인을 유지한다.
    db.execute("PRAGMA user_version=0")
    if db.execute("SELECT 1 FROM pragma_module_list WHERE name='fts5'").fetchone():
        for stmt in (ROOT / "fragments.sql").read_text("utf8").splitlines():
            if stmt:
                db.execute(stmt)
    return count


def status(db, now):
    row = db.execute("SELECT checked,indexed,total FROM stamp WHERE id=1").fetchone()
    if not row:
        return None
    checked, indexed, total = row
    return {
        "checked_at": checked,
        "indexed_at": indexed,
        "next_check_at": checked + DAY,
        "total": total,
        "stale": not 0 <= now - checked < DAY,
        "files": len(FILES),
    }


def refresh(db, offline=False, remote=None, clock=lambda: int(time.time())):
    # @rule 마지막 확인 후 86,400초가 지나야 파일별 HEAD를 보낸다. 수동 갱신도 같은 기준이다.
    # @edge 실패하면 성공한 파일의 확인 시각은 보존하고 직전 완성본을 계속 제공한다.
    headers = downloads = probes = 0
    info = status(db, clock())
    if offline or (info and not info["stale"]):
        if not info:
            raise Problem("cache_missing")
        return dict(info, head_requests=0, header_probes=0, downloads=0)
    db.execute("BEGIN IMMEDIATE")
    try:
        info = status(db, clock())
        if info and not info["stale"]:
            db.execute("COMMIT")
            return dict(info, head_requests=0, header_probes=0, downloads=0)
        try:
            remote = remote or Remote()
            for source in sorted(FILES):
                h, p, d = sync_file(db, source, remote, clock)
                headers += h
                probes += p
                downloads += d
        except Problem as exc:
            db.execute("COMMIT")
            if not info:
                raise
            return dict(
                info,
                head_requests=headers,
                header_probes=probes,
                downloads=downloads,
                warning=exc.code,
                source=exc.source,
            )
        files = [
            (s, body)
            for s, body in db.execute(
                "SELECT source,body FROM archives ORDER BY source"
            )
            if s in FILES
        ]
        digest = revision(files)
        prev = db.execute(
            "SELECT indexed,total,revision FROM stamp WHERE id=1"
        ).fetchone()
        if prev and prev[2] == digest:
            indexed, count = prev[:2]
        else:
            count = rebuild(db, files)
            indexed = clock()
        checked = clock()
        db.execute(
            "INSERT OR REPLACE INTO stamp VALUES(1,?,?,?,?)",
            (checked, indexed, count, digest),
        )
        db.execute("COMMIT")
        return dict(
            status(db, clock()),
            head_requests=headers,
            header_probes=probes,
            downloads=downloads,
        )
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
