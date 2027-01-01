"""Package the three verified native CLIs as one wheel, without install hooks."""

import base64
import hashlib
import io
import stat
import zipfile

import cli_bundle as bundle
from check_public_release import version as parse_tag
from cli_release import (
    CLI_LICENSE, LICENSE_HASHES, PRIVATE_CLASSIFIER, REPOSITORY, USAGE_SUMMARY, require,
)

NAME = "trading-openapi-cli"
DIST = NAME.replace("-", "_")
PLATFORMS = {
    "windows-x86_64": "win_amd64",
    "linux-x86_64": "manylinux_2_39_x86_64",
    "macos-arm64": "macosx_15_0_arm64",
    "macos-x86_64": "macosx_15_0_x86_64",
}


def _tag(target, version):
    parse_tag("cli-v" + version)
    require(target in PLATFORMS, "unsupported wheel target")
    return "py3-none-" + PLATFORMS[target]


def filename(target, version):
    return f"{DIST}-{version}-{_tag(target, version)}.whl"


def _metadata(version):
    licenses = "".join(f"License-File: {name}\n" for name in LICENSE_HASHES)
    return (
        "Metadata-Version: 2.4\n"
        f"Name: {NAME}\n"
        f"Version: {version}\n"
        "Summary: Native symbol search, order checks, secure requests and resident order engine\n"
        f"Classifier: {PRIVATE_CLASSIFIER}\n"
        f"License-Expression: {CLI_LICENSE}\n"
        f"{licenses}"
        f"Project-URL: Source, {REPOSITORY}/tree/cli-v{version}/cli\n"
        f"Project-URL: Issues, {REPOSITORY}/issues\n"
        "Description-Content-Type: text/plain\n\n"
        f"Unofficial Trading OpenAPI CLI tools for Hana Securities. {USAGE_SUMMARY}\n\n"
        "Run trading-openapi-symbol --help, trading-openapi-order-check --help or "
        "trading-openapi-secure --help. The engine is part of trading-openapi-secure. "
        "Installation does not start the engine or authorize orders.\n"
    ).encode()


def _record(name, content):
    digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).rstrip(b"=").decode()
    return f"{name},sha256={digest},{len(content)}\n"


def build(target, version, files):
    """Accept only the fixed inventory returned by cli_bundle.verify_bytes."""
    tag = _tag(target, version)
    stem = f"{DIST}-{version}"
    info = stem + ".dist-info/"
    scripts = stem + ".data/scripts/"
    binaries = bundle.binaries(target)
    notices = bundle.notices()
    require(set(files) == set(notices) | {"SHA256SUMS"} | {"bin/" + n for n in binaries},
            "unexpected wheel inputs")
    require(all(files[key] == data for key, data in notices.items()), "wheel notice mismatch")
    require(files["SHA256SUMS"] == bundle.checksums(
        {k: v for k, v in files.items() if k != "SHA256SUMS"}), "wheel input checksum mismatch")

    members = {}
    for name in binaries:
        image = files["bin/" + name]
        bundle.verify_image(target, image)
        members[scripts + name] = image
    for name, data in notices.items():
        members[info + ("licenses/" if name in LICENSE_HASHES else "") + name] = data
    members[info + "METADATA"] = _metadata(version)
    members[info + "WHEEL"] = (
        "Wheel-Version: 1.0\n"
        f"Generator: {NAME}\n"
        "Root-Is-Purelib: false\n"
        f"Tag: {tag}\n"
    ).encode()
    record = info + "RECORD"
    rows = "".join(_record(path, data) for path, data in members.items())
    members[record] = (rows + f"{record},,\n").encode()

    # A stored ZIP with fixed timestamps and POSIX modes is byte-identical across
    # packaging hosts and independent of their zlib version. pip places the
    # native files next to each other in the environment's scripts directory.
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w", compression=zipfile.ZIP_STORED) as archive:
        for path, data in members.items():
            item = zipfile.ZipInfo(path)
            item.create_system = 3
            mode = 0o755 if path.startswith(scripts) else 0o644
            item.external_attr = (stat.S_IFREG | mode) << 16
            archive.writestr(item, data)
    wheel = result.getvalue()
    require(len(wheel) <= 100_000_000, "wheel exceeds package size limit")
    return wheel


def verify(data, target, version, files):
    """Compare to the canonical artifact, including headers, permissions and RECORD."""
    require(data == build(target, version, files), "wheel does not match the verified native release")
