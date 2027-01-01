"""Build one npm/pnpm archive and four pip wheels from the verified native set.

Offline only. No registry credentials, network fetch, install hooks, or publication.
"""

import argparse
import json
import tempfile
from pathlib import Path

import cli_bundle as bundle
import cli_npm
import cli_wheel
from check_public_release import version as parse_tag
from cli_release import ROOT, require

SUMS = "SHA256SUMS"


def bundle_version(tag):
    parse_tag(tag)
    return tag.removeprefix("cli-v")


def asset_names(tag):
    version = bundle_version(tag)
    return (bundle.asset_names() | {cli_npm.filename(version)}
            | {cli_wheel.filename(t, version) for t in bundle.TARGETS})


def verified_files(folder, tag=None):
    """Validate all bytes before use. Reject extra files and tags from other releases."""
    names = bundle.asset_names() if tag is None else asset_names(tag)
    require(folder.is_dir() and not folder.is_symlink()
            and {p.name for p in folder.iterdir()} == names, "wrong release file set")
    assets = {n: bundle.read_regular(folder / n, bundle.MAX_BYTES) for n in names if n != SUMS}
    require(bundle.read_regular(folder / SUMS, 4096) == bundle.checksums(assets),
            "release checksum mismatch")
    targets = {t: bundle.verify_bytes(assets[bundle.filename(t)], t) for t in bundle.TARGETS}
    if tag is not None:
        version = bundle_version(tag)
        cli_npm.verify(assets[cli_npm.filename(version)], version, targets)
        for t, files in targets.items():
            cli_wheel.verify(assets[cli_wheel.filename(t, version)], t, version, files)
    return assets, targets


def verify(folder, tag):
    assets, _ = verified_files(folder, tag)
    return bundle.checksums(assets).decode("ascii")


def build(native, output, tag):
    """Seal the original archives and the installers in one atomic directory."""
    version = bundle_version(tag)
    require(not output.exists() and not output.is_symlink(), "release folder already exists")
    assets, targets = verified_files(native)
    assets[cli_npm.filename(version)] = cli_npm.build(version, targets)
    for t, files in targets.items():
        assets[cli_wheel.filename(t, version)] = cli_wheel.build(t, version, files)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        ready = Path(tmp) / "release"
        ready.mkdir()
        for name, data in assets.items():
            (ready / name).write_bytes(data)
        (ready / SUMS).write_bytes(bundle.checksums(assets))
        report = verify(ready, tag)
        ready.rename(output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "verify"))
    parser.add_argument("tag", help="cli-vX.Y.Z")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    manifest = ROOT / "RELEASE.json"
    if manifest.exists():
        require(json.loads(manifest.read_bytes())["tag"] == args.tag, "release tag mismatch")
    if args.command == "build":
        if not args.output:
            parser.error("build requires --output")
        print(build(args.input, args.output, args.tag), end="")
    else:
        if args.output:
            parser.error("verify is read-only")
        print(verify(args.input, args.tag), end="")


if __name__ == "__main__":
    main()
