"""Build one offline npm/pnpm package from the four checked Rust archives."""

import gzip
import io
import json
import tarfile
import zlib

import cli_bundle as bundle
from check_public_release import version as parse_version
from cli_release import ROOT, REPOSITORY, TOOLS, USAGE_SUMMARY, require

NAME = "trading-openapi-cli"
LAUNCHER = ROOT / "tools/npm/launch.js"


def filename(version):
    parse_version("cli-v" + version)
    return f"{NAME}-{version}.tgz"


def _json(value):
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


def _members(version, targets):
    filename(version)
    require(set(targets) == set(bundle.TARGETS), "npm requires all four native builds")
    result = bundle.notices()
    notices = set(result)
    expected = {}
    for target, files in targets.items():
        payload = {n: data for n, data in files.items() if n != "SHA256SUMS"}
        names = {"bin/" + n for n in bundle.binaries(target)}
        require(set(payload) == names | notices
                and all(payload[n] == result[n] for n in notices)
                and files.get("SHA256SUMS") == bundle.checksums(payload),
                f"npm source or checksum mismatch: {target}")
        for name in names:
            data = payload[name]
            bundle.verify_image(target, data)
            path = f"native/{target}/{name[4:]}"
            result[path] = data
            expected[path] = [len(data), bundle.sha(data)]

    # Each bin shim fixes the command even when the package manager uses symlinks.
    bins = {cmd: f"bin/{cmd}.js" for cmd in TOOLS}
    for cmd, path in bins.items():
        result[path] = f"#!/usr/bin/env node\nrequire('../launch.js')('{cmd}');\n".encode()
    template = LAUNCHER.read_bytes()
    marker = b"/* NATIVE_IMAGES */ {}"
    require(template.count(marker) == 1, "bad npm launcher template")
    result["launch.js"] = template.replace(marker, _json(expected).rstrip())
    result["package.json"] = _json({
        "name": NAME, "version": version, "bin": bins,
        "description": "Trading OpenAPI CLI: symbol search, order checks and secure requests. " + USAGE_SUMMARY,
        "license": "SEE LICENSE IN LICENSE", "type": "commonjs",
        "repository": {"type": "git", "url": f"git+{REPOSITORY}.git", "directory": "cli"},
        "homepage": f"{REPOSITORY}/tree/cli-v{version}/cli",
        "engines": {"node": ">=22.15.0"},
        "os": ["darwin", "linux", "win32"], "cpu": ["arm64", "x64"],
    })
    return result


def _tar(version, targets):
    # Canonical ustar metadata also lets us verify paths, permissions and file
    # types byte-for-byte without ever extracting user-provided tar members.
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:", format=tarfile.USTAR_FORMAT) as archive:
        for key, data in sorted(_members(version, targets).items()):
            item = tarfile.TarInfo("package/" + key)
            item.size = len(data)
            item.mode = 0o755 if key.startswith(("native/", "bin/")) else 0o644
            archive.addfile(item, io.BytesIO(data))
    return raw.getvalue()


def build(version, targets):
    output = io.BytesIO()
    with gzip.GzipFile(fileobj=output, filename="", mode="wb", compresslevel=6, mtime=0) as gz:
        gz.write(_tar(version, targets))
    return output.getvalue()


def verify(data, version, targets):
    expected = _tar(version, targets)
    require(0 < len(data) <= bundle.MAX_BYTES, "invalid npm package size")
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        raw = decoder.decompress(data, len(expected) + 1)
    except zlib.error as exc:
        raise ValueError("invalid npm gzip stream") from exc
    require(decoder.eof and not decoder.unused_data and raw == expected,
            "npm package differs from approved inputs")
