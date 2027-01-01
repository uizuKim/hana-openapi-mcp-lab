"""Check the exact public cli/ source set before any build; also usable offline."""

import argparse
import hashlib
import json
import re
from pathlib import Path

from cli_release import ROOT, plan, require

WORKFLOW = ".github/workflows/cli-release.yml"
MANIFEST = "cli/RELEASE.json"
TAG_PATTERN = r"cli-v(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}"


def version(tag):
    require(re.fullmatch(TAG_PATTERN, tag), "expected cli-vX.Y.Z, without suffixes or leading zeros")
    return tuple(map(int, tag[5:].split(".")))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def inventory(root):
    """Only cli/ and its one root workflow belong to the CLI distribution."""
    files = {}
    for directory in (root / "cli", root / ".github", root / ".github/workflows"):
        require(directory.is_dir() and directory.resolve() == directory,
                "invalid directory or symlink")
    for path in [root / WORKFLOW, *(root / "cli").rglob("*")]:
        require(not path.is_symlink() and path.resolve() == path, "links are not allowed")
        if path.is_dir():
            continue
        name = path.relative_to(root).as_posix()
        require(path.is_file() and path.stat().st_size <= 8 * 1024 * 1024, "invalid source file")
        if name != MANIFEST:
            files[name] = digest(path.read_bytes())
    require(WORKFLOW in files, "missing public build workflow")
    return files


def verify(root, tag):
    version(tag)
    manifest = json.loads((root / MANIFEST).read_bytes())
    require(manifest == {
        "schema": 1, "tag": tag,
        "packages": {p["name"]: p["version"] for p in plan(root=root / "cli")},
        "sha256": inventory(root),
    }, "tag, version, source file or workflow mismatch")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    args = parser.parse_args()
    result = verify(ROOT.parent, args.tag)
    print(args.tag, len(result["sha256"]), "files verified")
