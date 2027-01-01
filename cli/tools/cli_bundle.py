"""Build and verify the native executable archives for a CLI source release."""

import argparse
import gzip
import hashlib
import io
import json
import os
import platform
import stat
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

import cli_release as release
from cli_release import ROOT, TOOLS, require

TARGETS = {
    "windows-x86_64": "x86_64-pc-windows-msvc",
    "linux-x86_64": "x86_64-unknown-linux-gnu",
    "macos-arm64": "aarch64-apple-darwin",
    "macos-x86_64": "x86_64-apple-darwin",
}
MAX_BYTES = 128 * 1024 * 1024
MAX_REPORT = 4 * 1024 * 1024


def sha(data):
    return hashlib.sha256(data).hexdigest()


def checksums(files):
    return "".join(f"{sha(files[n])}  {n}\n" for n in sorted(files)).encode()


def filename(target):
    require(target in TARGETS, "unknown platform")
    ext = "zip" if target.startswith("windows-") else "tar.gz"
    return f"trading-openapi-cli-{target}.{ext}"


def binaries(target):
    require(target in TARGETS, "unknown platform")
    suffix = ".exe" if target.startswith("windows-") else ""
    return [name + suffix for name in TOOLS]


def notices():
    info = {i["name"]: i["version"] for i in release.plan()}
    docs = {"README.txt": (ROOT / "docs/binary-usage.txt").read_bytes(),
            "VERSIONS.json": (json.dumps(info, indent=2, sort_keys=True) + "\n").encode()}
    for name, digest in release.LICENSE_HASHES.items():
        docs[name] = (ROOT / name).read_bytes()
        require(sha(docs[name]) == digest, f"{name} mismatch")
    return docs


def verify_image(target, data):
    require(target in TARGETS, "unknown platform")
    require(len(data) >= 512, "truncated executable")
    if target == "windows-x86_64":
        offset = int.from_bytes(data[60:64], "little")
        flags = int.from_bytes(data[offset+22:offset+24], "little")
        valid = (data[:2] == b"MZ" and 64 <= offset <= len(data) - 26
                 and data[offset:offset+6] == b"PE\0\0\x64\x86"
                 and data[offset+24:offset+26] == b"\x0b\x02"
                 and flags & 0x2002 == 0x0002)  # PE32+ executable, not a DLL.
    elif target == "linux-x86_64":
        valid = (data[:6] == b"\x7fELF\x02\x01" and data[18:20] == b"\x3e\0"
                 and int.from_bytes(data[16:18], "little") in (2, 3))  # ET_EXEC or PIE.
    else:
        cpu = {"macos-arm64": 0x0100000C, "macos-x86_64": 0x01000007}[target]
        valid = (data[:4] == b"\xcf\xfa\xed\xfe" and int.from_bytes(data[4:8], "little") == cpu
                 and int.from_bytes(data[12:16], "little") == 2)  # MH_EXECUTE.
    require(valid, f"wrong executable format for {target}")


def read_regular(path, limit):
    require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= limit,
            f"missing, linked or oversized file: {path.name}")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    require(0 < len(data) <= limit, "file size outside the allowed range")
    return data


def create(target, bin_dir, output):
    # Build an allowlist from names, never from a checkout glob.
    files = notices()
    for name in binaries(target):
        data = read_regular(bin_dir / name, MAX_BYTES)
        verify_image(target, data)
        files["bin/" + name] = data
    files["SHA256SUMS"] = checksums(files)
    output.mkdir(parents=True, exist_ok=True)
    path = output / filename(target)
    if target.startswith("windows-"):
        with zipfile.ZipFile(path, "x") as archive:
            for key, data in sorted(files.items()):
                item = zipfile.ZipInfo(key)
                item.create_system = 3
                item.external_attr = (stat.S_IFREG | (0o755 if key.startswith("bin/") else 0o644)) << 16
                archive.writestr(item, data, compress_type=zipfile.ZIP_DEFLATED)
    else:
        with path.open("xb") as out, gzip.GzipFile(fileobj=out, filename="", mode="wb", mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode="w", format=tarfile.USTAR_FORMAT) as archive:
                for key, data in sorted(files.items()):
                    item = tarfile.TarInfo(key)
                    item.size = len(data)
                    item.mode = 0o755 if key.startswith("bin/") else 0o644
                    archive.addfile(item, io.BytesIO(data))
    require(verify(path, target) == files, "archive differs from input")
    return path


def verify(path, target):
    require(path.name == filename(target), "unexpected archive name")
    return verify_bytes(read_regular(path, MAX_BYTES), target)


def verify_bytes(data, target):
    """Inspect the same bytes that the caller will checksum or publish."""
    require(0 < len(data) <= MAX_BYTES, "unexpected archive size")
    docs = notices()
    allowed = set(docs) | {"SHA256SUMS"} | {"bin/" + n for n in binaries(target)}
    files = {}
    total = 0

    def add(key, size, mode, stream):
        nonlocal total
        total += size
        require(key in allowed and key not in files and 0 < size and total <= MAX_BYTES,
                "unexpected, duplicate or oversized entry")
        require(mode == (0o755 if key.startswith("bin/") else 0o644), "unexpected permissions")
        with stream() as source:
            data = source.read(size + 1)
        require(len(data) == size, "truncated archive")
        if key.startswith("bin/"):
            verify_image(target, data)
        files[key] = data

    # No extractall. Only validated, fixed names are written by the native smoke test.
    if target.startswith("windows-"):
        require(data.startswith(b"PK\x03\x04") and data[-22:-18] == b"PK\x05\x06",
                "unexpected ZIP wrapper")
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            require(not archive.comment, "unexpected ZIP comment")
            for item in archive.infolist():
                attrs = item.external_attr >> 16
                require(stat.S_ISREG(attrs) and item.orig_filename == item.filename
                        and not item.comment and not item.extra and not item.flag_bits
                        and item.compress_type == zipfile.ZIP_DEFLATED,
                        "invalid ZIP member")
                add(item.filename, item.file_size, stat.S_IMODE(attrs), lambda: archive.open(item))
    else:
        # Bound the entire gzip payload, including padding, rather than just file data.
        limit = MAX_BYTES + 2 * tarfile.RECORDSIZE
        with gzip.GzipFile(fileobj=io.BytesIO(data), mode="rb") as stream:
            raw = stream.read(limit + 1)
        require(len(raw) <= limit and len(raw) % tarfile.RECORDSIZE == 0, "invalid tar size")
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
            for item in archive:
                require(item.isreg() and not item.issparse() and not item.pax_headers
                        and item.offset_data == item.offset + tarfile.BLOCKSIZE,
                        "invalid tar member")
                add(item.name, item.size, item.mode, lambda: archive.extractfile(item))
            require(not any(raw[archive.offset:]), "unexpected data after tar entries")
    require(set(files) == allowed, "incomplete archive")
    for key, value in docs.items():
        require(files[key] == value, f"unexpected {key}")
    require(files["SHA256SUMS"] == checksums({k: v for k, v in files.items() if k != "SHA256SUMS"}),
            "archive checksum mismatch")
    return files


def smoke(path, target, report):
    raw = read_regular(path, MAX_BYTES)
    files = verify_bytes(raw, target)
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        keep = {"PATH", "SYSTEMROOT", "WINDIR", "PATHEXT", "TEMP", "TMP", "TMPDIR",
                "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH", "LANG", "LC_ALL"}
        env = {k: v for k, v in os.environ.items() if k.upper() in keep}
        env.update(HOME=tmp, USERPROFILE=tmp, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        for name in binaries(target):
            exe = home / name
            exe.write_bytes(files["bin/" + name])
            exe.chmod(0o755)
            release.check_install(exe.stem, exe, home, env)
            release.check_installed_rules(exe.stem, exe, home, env)
        secure = home / (release.SECURE + (".exe" if os.name == "nt" else ""))
        report.parent.mkdir(parents=True, exist_ok=True)
        checks = ROOT / "secure-request/checks"
        for script, args in [
            ("cli_cases.py", [secure, "--report", report.resolve()]),
            ("check_cli_lists.py", [report.resolve()]),
        ]:
            subprocess.run([sys.executable, "-B", checks / script, *args], check=True,
                           env=env, cwd=home, timeout=300)
        result = json.loads(read_regular(report, MAX_REPORT))
        # Bind all three tested executables and notices to the report, not only secure.
        result.update(bundle_target=target, bundle_sha256=sha(raw))
        validate_report(result, target, raw, files)
        report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", "utf8")


def native_build(target, output, report):
    host = TARGETS[target]
    version = subprocess.check_output(["rustc", "-vV"], text=True)
    require(f"host: {host}" in version.splitlines(), f"wrong Rust host: {platform.machine()}")
    target_dir = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target")).resolve()
    env = dict(os.environ, CARGO_TARGET_DIR=str(target_dir), CARGO_PROFILE_RELEASE_STRIP="symbols")
    env["CARGO_ENCODED_RUSTFLAGS"] = "\x1f".join(
        f"--remap-path-prefix={base}={label}" for base, label in
        [(Path.home(), "/user"), (ROOT, "/src")]
    )
    for folder in TOOLS.values():
        for action in ("build", "test"):
            subprocess.run(["cargo", action, "--locked", "--release", "--manifest-path",
                            ROOT / folder / "Cargo.toml"], check=True, env=env)
    path = create(target, target_dir / "release", output)
    smoke(path, target, report)
    print(f"{sha(path.read_bytes())}  {path.name}")


def asset_names():
    return {filename(t) for t in TARGETS} | {"SHA256SUMS"}


def verify_set(folder):
    require(folder.is_dir() and not folder.is_symlink()
            and {p.name for p in folder.iterdir()} == asset_names(),
            "unexpected or missing release file")
    result = {}
    for target in TARGETS:
        path = folder / filename(target)
        result[path.name] = read_regular(path, MAX_BYTES)
        verify_bytes(result[path.name], target)
    sums = folder / "SHA256SUMS"
    data = read_regular(sums, 4096)
    require(data == checksums(result), "outer checksums differ")
    result[sums.name] = data
    return {name: sha(data) for name, data in result.items()}


def validate_report(result, target, raw, files):
    system, cpu = target.split("-")
    expected = {"windows": "Windows", "linux": "Linux", "macos": "Darwin"}[system]
    machine = result["arch"].lower()
    machine = {"amd64": "x86_64", "aarch64": "arm64"}.get(machine, machine)
    require(result["os"] == expected and machine == cpu and result["bundle_target"] == target,
            "wrong platform in CLI report")
    exe = release.SECURE + (".exe" if system == "windows" else "")
    require(result["bundle_sha256"] == sha(raw) and result["sha256"] == sha(files["bin/" + exe]),
            "CLI report does not match the tested archive")
    rows = result["rows"]
    encoded = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()
    require(result["cases_sha256"] == sha(encoded)
            and result["passed"] == result["cases"] == len(rows) > 0
            and result["negative"] == sum(r["negative"] for r in rows)
            and all(r["passed"] is True and isinstance(r["negative"], bool)
                    and r["exit_code"] in (None, 2 if r["negative"] else 0) for r in rows),
            "wrong or failed CLI report")
    return {r["id"]: (r["negative"], r["exit_code"]) for r in rows}


def assemble(incoming, output):
    require(incoming.is_dir() and not incoming.is_symlink()
            and {d.name for d in incoming.iterdir()} == {"native-" + t for t in TARGETS},
            "expected all four native jobs")
    require(not output.exists() and not output.is_symlink(), "output already exists")
    assets = {}
    reference = None
    for target in TARGETS:
        folder = incoming / ("native-" + target)
        path = folder / filename(target)
        report = folder / "cli-cases.json"
        require(folder.is_dir() and not folder.is_symlink() and set(folder.iterdir()) == {path, report},
                "unexpected native input")
        data = read_regular(path, MAX_BYTES)
        files = verify_bytes(data, target)
        result = json.loads(read_regular(report, MAX_REPORT))
        outcomes = validate_report(result, target, data, files)
        subprocess.run([sys.executable, "-B", ROOT / "secure-request/checks/check_cli_lists.py",
                        report], check=True)
        require(reference is None or reference == outcomes, "different CLI outcomes between platforms")
        reference = outcomes
        assets[path.name] = data
        print(f"{target}: {result['passed']} passed, {result['negative']} expected rejections")
    # No partial handoff directory if the final platform or a write fails.
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp) / "verified"
        stage.mkdir()
        for name, data in assets.items():
            (stage / name).write_bytes(data)
        (stage / "SHA256SUMS").write_bytes(checksums(assets))
        verify_set(stage)
        stage.rename(output)
    print(checksums(assets).decode(), end="")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=[*TARGETS, "assemble", "verify"])
    parser.add_argument("--input", type=Path, default=Path("dist/incoming"))
    parser.add_argument("--output", type=Path, default=Path("dist/native"))
    parser.add_argument("--report", type=Path, default=Path("dist/reports/cli-cases.json"))
    args = parser.parse_args()
    if args.target == "assemble":
        assemble(args.input, args.output)
    elif args.target == "verify":
        print(json.dumps(verify_set(args.input), indent=2))
    else:
        native_build(args.target, args.output, args.report)


if __name__ == "__main__":
    main()
