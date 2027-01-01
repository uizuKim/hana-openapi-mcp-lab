"""Compare Cargo locks and selected Python distributions to a dated OSV/PyPI snapshot."""

import argparse
import hashlib
import json
import re
import tomllib
import urllib.request
import zipfile
from pathlib import Path

from cli_release import ROOT, TOOLS, plan

OSV = "https://osv-vulnerabilities.storage.googleapis.com/crates.io/all.zip"


def semver(version):
    # All CLI locks use stable releases. OSV boundaries can include pre-releases.
    if version == "0":
        version = "0.0.0"
    main, sep, pre = version.split("+", 1)[0].partition("-")
    if not re.fullmatch(r"\d+\.\d+\.\d+", main):
        raise ValueError(f"Unsupported SemVer {version}")
    suffix = tuple((0, int(x)) if x.isdigit() else (1, x) for x in pre.split("."))
    return (*map(int, main.split(".")), not sep, suffix if sep else ())


def affected(version, item):
    if version in item.get("versions", ()):
        return True
    v = semver(version)
    for interval in item.get("ranges", ()):
        if interval["type"] != "SEMVER":
            raise ValueError("Unrecognized advisory range")
        active = False
        for event in interval["events"]:
            [(kind, bound)] = event.items()
            if kind == "introduced":
                active = v >= semver(bound)
            elif kind in ("fixed", "last_affected", "limit"):
                if active and (bound == "*" or v < semver(bound)
                               or (kind == "last_affected" and v == semver(bound))):
                    return True
                active = False
            else:
                raise ValueError("Unknown advisory boundary")
        if active:
            return True
    return False


def fetch(url, target):
    with urllib.request.urlopen(url, timeout=35) as response:
        if not response.geturl().startswith("https://"):
            raise ValueError("Unexpected advisory URL")
        target.write_bytes(response.read())


def download(folder, report):
    packages = set()
    for item in json.loads(report.read_bytes())["install"]:
        info = item["metadata"]
        name = re.sub("[-_.]+", "-", info["name"]).lower()
        version = info["version"]
        if not re.fullmatch("[a-z0-9-]+", name) or not re.fullmatch(r"[\w.+-]+", version):
            raise ValueError("Unexpected release identity")
        packages.add(name + "==" + version)
    folder.mkdir(parents=True, exist_ok=True)
    fetch(OSV, folder / "osv-crates.zip")
    for pair in sorted(packages):
        fetch("https://pypi.org/pypi/" + pair.replace("==", "/") + "/json", folder / (pair + ".json"))
    (folder / "versions.json").write_text(json.dumps(sorted(packages)), encoding="utf8")


def audit(folder):
    plan()
    locked = set()
    for tool in TOOLS.values():
        packages = tomllib.loads((ROOT / tool / "Cargo.lock").read_text(encoding="utf8"))
        locked.update((p["name"], p["version"]) for p in packages["package"] if "source" in p)
    by_name = {}
    for name, version in locked:
        by_name.setdefault(name, set()).add(version)
    matches = set()
    count = 0
    database = folder / "osv-crates.zip"
    with zipfile.ZipFile(database) as records:
        for filename in records.namelist():
            if not filename.endswith(".json"):
                continue
            record = json.loads(records.read(filename))
            if record.get("withdrawn"):
                continue
            count += 1
            for item in record.get("affected", []):
                package = item.get("package", {})
                if package.get("ecosystem") != "crates.io":
                    continue
                name = package["name"]
                for version in by_name.get(name, ()):
                    if affected(version, item):
                        matches.add((name, version, record["id"]))
    python = json.loads((folder / "versions.json").read_bytes())
    if (not count or not locked or not {"apsw", "setuptools", "keyring", "websockets", "build", "twine"}
            <= {pair.split("==")[0] for pair in python}):
        raise ValueError("Incomplete advisory snapshot")
    for pair in python:
        if not re.fullmatch(r"[a-z0-9-]+==[\w.+-]+", pair):
            raise ValueError("Invalid snapshot key")
        name, version = pair.split("==")
        data = json.loads((folder / (pair + ".json")).read_bytes())
        info = data["info"]
        if re.sub("[-_.]+", "-", info["name"]).lower() != name or info["version"] != version:
            raise ValueError("PyPI snapshot mismatch")
        for advisory in data["vulnerabilities"]:
            if not advisory.get("withdrawn"):
                matches.add((name, version, advisory["id"]))
    return dict(osv_sha256=hashlib.sha256(database.read_bytes()).hexdigest(),
                active_records=count, rust_versions=len(locked), python_versions=python,
                matches=sorted(matches))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--fetch", type=Path, metavar="PIP_REPORT",
                        help="Download public advisories first. Without this option the check is offline.")
    args = parser.parse_args()
    if args.fetch:
        download(args.folder, args.fetch)
    result = audit(args.folder)
    print(json.dumps(result, sort_keys=True))
    if result["matches"]:
        raise SystemExit("Review the listed dependency advisories before release.")
