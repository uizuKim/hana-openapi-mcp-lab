"""Verify versions, private Python/Rust packages and isolated installations."""

import argparse
import configparser
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from datetime import date, timedelta
from email.parser import BytesHeaderParser
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "https://github.com/uizuKim/hana-openapi-mcp-lab"
SYMBOL = "trading-openapi-symbol"
ORDER = "trading-openapi-order-check"
SECURE = "trading-openapi-secure"
TOOLS = {SYMBOL: "symbol-search", ORDER: "order-check", SECURE: "secure-request"}
FIRST_VERSION = {SYMBOL: (0, 3, 0), ORDER: (0, 3, 0), SECURE: (0, 5, 0)}
PRIVATE_CLASSIFIER = "Private :: Do Not Upload"
CLI_LICENSE = "LicenseRef-Trading-OpenAPI-CLI-NonCommercial-NoRedistribution-2.0"
USAGE_SUMMARY = (
    "Only personal investing in one's own account and noncommercial research are permitted. "
    "Commercial use and redistribution, whether free or paid, are prohibited."
)
# Reviewed license texts. Keep the MIT notice for previously distributed code.
NOTICES = "THIRD-PARTY-NOTICES.txt"
LICENSE_HASHES = {
    "LICENSE": "f54b461ae39606477390f74ad79da4a72b6a2cd04c61f4c43fe14596da235793",
    "LICENSE-MIT": "a75435d459cd6c9da40d0a67201af72bbb1cdc8f6f76090749c169690e777cbb",
    NOTICES: "21902d617a8e6f006eecbdd2452f3a5ff7f8b202ce86fa2888ec644ed3e81616",
}


def require(valid, message):
    if not valid:
        raise ValueError(message)


def manifest(path):
    with path.open("rb") as file:
        return tomllib.load(file)


def legacy_name(name):
    return name.replace("trading-openapi-", "hana-", 1)


def project_urls(name):
    return {
        "Homepage": f"{REPOSITORY}/tree/main/cli/{TOOLS[name]}",
        "Repository": REPOSITORY,
        "Issues": f"{REPOSITORY}/issues",
    }


def check_cargo(doc, name, version):
    rs = doc["package"]
    require(
        rs["name"] == name and rs["version"] == version,
        f"{name}: Cargo identity mismatch",
    )
    require(
        rs.get("publish") is False,
        f"{name}: registry publishing must be disabled",
    )
    require(
        rs.get("repository") == REPOSITORY
        and rs.get("homepage") == project_urls(name)["Homepage"],
        f"{name}: Cargo repository mismatch",
    )
    require(
        [(b["name"], b["path"]) for b in doc.get("bin", [])]
        == [(name, "rust/src/main.rs")],
        f"{name}: Rust command mismatch",
    )
    require(
        rs.get("license-file") == "LICENSE" and "license" not in rs,
        f"{name}: Cargo license mismatch",
    )


BUILD_REQUIREMENT = "setuptools>=84.1.0,<85"
SQLITE_REQUIREMENT = "apsw>=3.54.0.0,<4"
SECURE_REQUIREMENTS = ["keyring>=25.7,<26; sys_platform == 'darwin'", "websockets>=16,<17"]


def dependencies(name):
    return SECURE_REQUIREMENTS if name == SECURE else [SQLITE_REQUIREMENT]


def normalized_requirements(items):
    # Wheel generators sort version clauses and normalize marker quotes.
    values = []
    for item in items:
        spec, _, marker = item.replace(" ", "").replace("'", '"').partition(";")
        match = re.fullmatch(r"([a-zA-Z0-9_.-]+)(.+)", spec)
        require(match is not None, "invalid dependency")
        values.append((match[1].lower(), sorted(match[2].split(",")), marker))
    return sorted(values)


def check_dependencies(name, path, project, cargo, locked):
    require(project["build-system"]["requires"] == [BUILD_REQUIREMENT],
            f"{name}: unreviewed build dependency")
    py = project["project"]
    if name == SECURE:
        require(py.get("dynamic") == ["dependencies"] and "dependencies" not in py
                and project["tool"]["setuptools"]["dynamic"]["dependencies"] == {"file": ["python/requirements.txt"]},
                f"{name}: unexpected dependency source")
        requires = (path / "python/requirements.txt").read_text(encoding="utf8").splitlines()
    else:
        requires = py.get("dependencies", [])
    require(requires == dependencies(name), f"{name}: unreviewed runtime dependency")
    versions = {}
    for package in locked:
        versions.setdefault(package["name"], []).append(package["version"])
    require("chrono" not in versions and "chrono" not in cargo["dependencies"],
            f"{name}: unsupported chrono dependency")
    floors = {"time": (0, 3, 55)}
    if name != SECURE:
        require("bundled" in cargo["dependencies"].get("rusqlite", {}).get("features", []),
                f"{name}: expected bundled SQLite")
        floors.update({"libsqlite3-sys": (0, 39, 0), "rusqlite": (0, 41, 0)})
    if name == SYMBOL:
        floors["zip"] = (9, 0, 5)
    for package, minimum in floors.items():
        def current(version):
            return (re.fullmatch(r"\d+\.\d+\.\d+", version) is not None
                    and tuple(map(int, version.split("."))) >= minimum)
        versions_found = versions.get(package)
        require(versions_found and all(map(current, versions_found)),
                f"{name}: missing or obsolete {package}")
        if package != "libsqlite3-sys":
            version = cargo["dependencies"].get(package, {})
            require(current(version if isinstance(version, str) else version.get("version", "")),
                    f"{name}: unsafe {package} requirement")


def covered_crates(document):
    # Include platform-specific packages even when checking a single host.
    return set(re.findall(rb"^Cargo: ([^ ]+) ([^ ]+) ([0-9a-f]{64})$", document, re.M))


def locked_crates(packages):
    return {(p["name"].encode(), p["version"].encode(), p["checksum"].encode())
            for p in packages if "source" in p}


def package(name, root=ROOT):
    folder = TOOLS[name]
    path = root / folder
    project = manifest(path / "pyproject.toml")
    py = project["project"]
    cargo = manifest(path / "Cargo.toml")
    locked = manifest(path / "Cargo.lock")["package"]
    version = py["version"]
    require(py["name"] == name, f"{name}: package name mismatch")
    require(py.get("classifiers") == [PRIVATE_CLASSIFIER],
            f"{name}: missing PyPI upload guard")
    require(py.get("urls") == project_urls(name), f"{name}: Python repository mismatch")
    [module] = project["tool"]["setuptools"]["package-data"]
    require(
        py["scripts"] == {name: f"{module}.__main__:main"},
        f"{name}: Python command mismatch",
    )
    check_cargo(cargo, name, version)
    check_dependencies(name, path, project, cargo, locked)
    require(
        re.fullmatch(
            r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", version
        ),
        f"{name}: expected a stable x.y.z version",
    )
    require(
        [p["version"] for p in locked if p["name"] == name and "source" not in p]
        == [version],
        f"{name}: update Cargo.lock",
    )
    require(
        tuple(map(int, version.split("."))) >= FIRST_VERSION[name],
        "version predates license change",
    )
    require(module == name.replace("-", "_"), f"{name}: unexpected Python module")
    require(py.get("license") == CLI_LICENSE, f"{name}: Python license mismatch")
    require(
        py.get("license-files") == list(LICENSE_HASHES),
        f"{name}: Python license files mismatch",
    )
    for filename, digest in LICENSE_HASHES.items():
        file = path / filename
        require(
            "/" + filename in cargo["package"]["include"],
            f"{name}: excluded {filename}",
        )
        contents = file.read_bytes() if file.is_file() and not file.is_symlink() else b""
        require(hashlib.sha256(contents).hexdigest() == digest, f"{name}: missing or changed {filename}")
        if filename == NOTICES:
            require(locked_crates(locked) <= covered_crates(contents), f"{name}: missing third-party notice")
    return {"name": name, "folder": folder, "version": version}


def plan(tag=None, root=ROOT):
    # @rule 태그 하나는 한 CLI의 Python과 Rust 버전 하나에만 대응한다.
    if tag is None:
        packages = [package(name, root) for name in TOOLS]
        path = root / NOTICES
        document = path.read_bytes() if path.is_file() and not path.is_symlink() else b""
        require(hashlib.sha256(document).hexdigest() == LICENSE_HASHES[NOTICES],
                "unreviewed third-party notices")
        expected = set()
        for folder in TOOLS.values():
            expected.update(locked_crates(manifest(root / folder / "Cargo.lock")["package"]))
        require(covered_crates(document) == expected, "stale third-party notices")
        return packages
    for name in TOOLS:
        if tag.startswith(name + "-v"):
            result = package(name, root)
            require(
                tag == f"{name}-v{result['version']}", "tag and package version differ"
            )
            return [result]
    raise ValueError("unknown CLI tag")


def archive_files(archive, prefix):
    # @edge 파일을 풀기 전에 패키지 경로와 형식을 점검한다.
    files = {}
    for member in archive:
        path = PurePosixPath(member.name)
        require(
            path.parts
            and path.parts[0] == prefix
            and ".." not in path.parts
            and "\\" not in member.name
            and (member.isfile() or member.isdir()),
            f"unexpected archive entry: {member.name}",
        )
        if member.isfile():
            name = str(path.relative_to(prefix))
            require(name not in files, f"duplicate file: {name}")
            files[name] = archive.extractfile(member).read()
    return files


def compare(files, expected, generated):
    missing = set(expected) - set(files)
    extra = set(files) - set(expected) - generated
    require(
        not missing and not extra, f"missing={sorted(missing)} extra={sorted(extra)}"
    )
    for name, data in expected.items():
        require(files[name] == data, f"content mismatch: {name}")


def source_files(path, patterns):
    return {
        file.relative_to(path).as_posix(): file.read_bytes()
        for pattern in patterns
        for file in path.glob(pattern)
        if file.is_file()
    }


def check_metadata(contents, key, info):
    name = info["name"]
    require(key in contents, f"missing {key}")
    headers = BytesHeaderParser().parsebytes(contents[key])
    require(
        not headers.defects
        and headers.get_all("Name") == [name]
        and sorted(headers.get_all("Project-URL", []))
        == sorted(f"{label}, {url}" for label, url in project_urls(name).items())
        and headers.get_all("Version") == [info["version"]]
        and normalized_requirements(headers.get_all("Requires-Dist", []))
        == normalized_requirements(dependencies(name))
        and headers.get_all("License-Expression") == [CLI_LICENSE]
        and "License" not in headers
        and headers.get_all("Classifier") == [PRIVATE_CLASSIFIER]
        and sorted(headers.get_all("License-File", [])) == sorted(LICENSE_HASHES),
        f"{name}: inconsistent metadata in {key}",
    )


def check_scripts(contents, key, name, module):
    require(key in contents, f"missing {key}")
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str
    parser.read_string(contents[key].decode("utf8"))
    require(
        parser.sections() == ["console_scripts"]
        and dict(parser["console_scripts"]) == {name: f"{module}.__main__:main"},
        f"{name}: unexpected entry points in {key}",
    )


def verify_build_info(data, info, implementation):
    """Validate installed output independently from the package's build scripts."""
    day = data.get("build_date") if isinstance(data, dict) else None
    require(isinstance(day, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day),
            "missing or invalid build date")
    actual = date.fromisoformat(day)
    require(data == {
        "name": info["name"], "version": info["version"], "implementation": implementation,
        "build_date": day, "timezone": "Asia/Seoul",
    }, "build information mismatch")
    # CI supplies the timestamp of its checked-out commit. Local packages can be
    # inspected on a different day without comparing with the installation date.
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    if epoch is not None:
        require(re.fullmatch("[0-9]+", epoch), "invalid SOURCE_DATE_EPOCH")
        try:
            expected = date(1970, 1, 1) + timedelta(days=(int(epoch) + 9 * 3600) // 86400)
        except (ValueError, OverflowError):
            raise ValueError("invalid SOURCE_DATE_EPOCH") from None
        require(actual == expected, f"{info['name']}: build date mismatch")
    return day


def check_version(name, exe, home, env, implementation):
    # Changing the runtime environment must not change a compiled date.
    def output(*args):
        return subprocess.check_output(
            [str(exe), *args], env={**env, "SOURCE_DATE_EPOCH": "0"}, cwd=home,
            stdin=subprocess.DEVNULL, timeout=30, text=True, encoding="utf8",
        )

    info = package(name)
    day = verify_build_info(json.loads(output("--version", "--json")), info, implementation)
    expected = f"{name} {info['version']} ({implementation}, build-date: {day} KST)\n"
    for option in ("--version", "-V"):
        require(output(option) == expected, f"{name}: invalid {option} output")


def check_files(info, dist, crate):
    name, version = info["name"], info["version"]
    root = ROOT / info["folder"]
    licenses = LICENSE_HASHES.keys()
    project = manifest(root / "pyproject.toml")["tool"]["setuptools"]
    [(module, assets)] = project["package-data"].items()
    py_base = name.replace("-", "_")
    prefix = f"{py_base}-{version}"
    wheel = dist / f"{prefix}-py3-none-any.whl"
    sdist = dist / f"{prefix}.tar.gz"
    require(set(dist.iterdir()) == {wheel, sdist}, "expected one wheel and one sdist")
    shared = source_files(root, ["__main__.py", "python/*.py", *assets])
    with zipfile.ZipFile(wheel) as whl:
        contents = {n: whl.read(n) for n in whl.namelist()}
        require(len(contents) == len(whl.namelist()), "duplicate wheel entry")
    metadata = f"{prefix}.dist-info/"
    py_files = {f"{module}/{n}": data for n, data in shared.items()}
    stamp = f"{module}/build_info.json"
    require(stamp in contents, f"{name}: missing wheel build information")
    build = json.loads(contents[stamp])
    verify_build_info(build, info, "Python")
    py_files[stamp] = (json.dumps(build, separators=(",", ":")) + "\n").encode()
    for filename in licenses:
        py_files[metadata + "licenses/" + filename] = (root / filename).read_bytes()
    check_metadata(contents, metadata + "METADATA", info)
    check_scripts(contents, metadata + "entry_points.txt", name, module)
    compare(
        contents,
        py_files,
        {
            metadata + n
            for n in (
                "METADATA",
                "WHEEL",
                "entry_points.txt",
                "top_level.txt",
                "RECORD",
            )
        },
    )

    with tarfile.open(sdist) as tar:
        contents = archive_files(tar, prefix)
    py_src = shared | source_files(
        root,
        [
            *licenses,
            "PACKAGE.md",
            "README.md",
            "pyproject.toml",
            "setup.py",
            "python/requirements.txt",
        ],
    )
    egg = {
        f"{py_base}.egg-info/{n}"
        for n in (
            "PKG-INFO",
            "SOURCES.txt",
            "requires.txt",
            "entry_points.txt",
            "dependency_links.txt",
            "top_level.txt",
        )
    }
    compare(contents, py_src, egg | {"PKG-INFO", "setup.cfg"})
    check_metadata(contents, "PKG-INFO", info)
    check_metadata(contents, f"{py_base}.egg-info/PKG-INFO", info)
    check_scripts(contents, f"{py_base}.egg-info/entry_points.txt", name, module)

    rust = source_files(
        root, ["Cargo.lock", "build.rs", *licenses, "PACKAGE.md", "rust/src/*.rs", *assets]
    )
    if name == SECURE:
        rust.update(
            source_files(
                root,
                [
                    "rust/src/engine/*.rs",
                    "ENGINE.md",
                    "checks/signature.json",
                    "example.json",
                    "mixed.example.json",
                ],
            )
        )
    rust["Cargo.toml.orig"] = (root / "Cargo.toml").read_bytes()
    require(crate.name == f"{name}-{version}.crate", "unexpected crate filename")
    with tarfile.open(crate) as tar:
        contents = archive_files(tar, f"{name}-{version}")
    compare(contents, rust, {"Cargo.toml", ".cargo_vcs_info.json"})
    require("Cargo.toml" in contents, "missing normalized Cargo.toml")
    check_cargo(tomllib.loads(contents["Cargo.toml"].decode("utf8")), name, version)
    return wheel, sdist, contents


def check_install(name, exe, home, env, implementation="Rust"):
    check_version(name, exe, home, env, implementation)

    def run(*args):
        return subprocess.check_output([str(exe), *args], env=env, cwd=home, timeout=30)

    help_text = run("--help").decode("utf8")
    require(
        any(line.startswith(name + " ") for line in help_text.splitlines()),
        "wrong CLI help",
    )
    legacy = legacy_name(name)
    require(
        not exe.with_name(legacy + exe.suffix).exists(), "unexpected legacy command"
    )
    # 기존 사용자 설정으로 설치를 검사한다. 임시 홈 외부에는 접근하지 않는다.
    profile = (
        home / ".hana-cli" / (legacy + (".upgrade" if name == SECURE else "") + ".json")
    )
    args = ["config", "show", "--json"]
    if name == SECURE:
        args = ["--profile", "upgrade", *args]
    field, value = {
        SYMBOL: ("limit", "1"),
        ORDER: ("strict", "on"),
        SECURE: ("jobs", "2"),
    }[name]
    if not profile.exists():
        settings = json.loads(run(*args))
        require(not settings["saved"], "expected an empty test profile")
        settings["values"][field] = value
        record = {"tool": legacy, "version": 1, "values": settings["values"]}
        profile.parent.mkdir(mode=0o700, exist_ok=True)
        profile.write_bytes(json.dumps(record).encode())
    original = profile.read_bytes()
    result = json.loads(run(*args))
    require(
        result["tool"] == name
        and (name != SECURE or result["profile"] == "upgrade")
        and result["saved"]
        and result["values"][field] == value
        and profile.read_bytes() == original,
        "legacy profile unavailable or changed",
    )


def check_installed_rules(name, exe, home, env):
    """Exercise changed contracts in the installed binary, without an account."""
    if name == SECURE:
        url = "/v1/domestic/derivatives/night-balance"
        args = ["request", "--url", url, "--body", "-", "--dry-run", "--sign", "required"]
        body = b"{}"
    elif name == ORDER:
        args = ["check", "--batch", "-", "--json"]
        body = json.dumps([
            {"url": "/v1/domestic/stocks/orders/list", "body": {"start_date": start, "end_date": end}}
            for start, end in [("20260201", "20260302"), ("20261001", "20261031")]
        ]).encode()
    else:
        return
    proc = subprocess.run(
        [str(exe), "--no-config", *args], input=body, capture_output=True,
        cwd=home, env=env, timeout=30,
    )
    require(not proc.stderr, f"unexpected error output from {name}")
    data = json.loads(proc.stdout)
    if name == SECURE:
        require(
            proc.returncode == 0 and data["ok"] and data["dry_run"] and data["path"] == url
            and data["product"] == "210" and not data["order"] and not data["signed"],
            "night balance is missing or routed incorrectly",
        )
    else:
        require(
            proc.returncode == 1 and data["sent"] is False
            and [r["status"] for r in data["results"]] == ["pass", "invalid"]
            and [e["code"] for e in data["results"][1]["errors"]] == ["month"],
            "incorrect inclusive 30-day limit",
        )


def install_and_check(name, wheel, sdist, crate_files):
    # @rule 배포 파일만으로 새 환경에 설치한다. 계좌 접근 없이 설정과 주문·시세 요청 형식을 확인한다.
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp).resolve()
        unpacked = path / "crate"
        for rel, data in crate_files.items():
            file = unpacked / rel
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)
        subprocess.run(
            [
                "cargo",
                "install",
                "--locked",
                "--offline",
                "--root",
                str(path),
                "--path",
                str(unpacked),
            ],
            check=True,
        )
        windows = os.name == "nt"
        installed = []
        for kind, archive in (("wheel", wheel), ("sdist", sdist)):
            venv = path / kind
            subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
            scripts = venv / ("Scripts" if windows else "bin")
            python = str(scripts / ("python.exe" if windows else "python"))
            subprocess.run(
                [python, "-m", "pip", "install", "--disable-pip-version-check",
                 "--no-cache-dir", str(archive)],
                check=True, cwd=path,
            )
            subprocess.run([python, "-m", "pip", "check"], check=True, cwd=path)
            installed.append(scripts)
        installed.append(path / "bin")
        cmds = {
            SYMBOL: ["config", "show", "--json"],
            ORDER: [
                "check",
                "--url",
                "/v1/domestic/stocks/orders/create",
                "--body",
                "-",
                "--strict",
                "--json",
            ],
            SECURE: [
                "stream",
                "--channel",
                "domestic.stocks.trades.krx",
                "--symbols",
                "005930",
                "--dry-run",
            ],
        }
        body = (
            (ROOT / "order-check/example.json").read_bytes() if name == ORDER else b""
        )
        env = {
            k: v for k, v in os.environ.items()
            if not k.upper().startswith(("HANA_", "TRADING_OPENAPI_", "GH_", "GITHUB_"))
        }
        env.update(HOME=tmp, USERPROFILE=tmp, PYTHONUTF8="1")
        for binary in installed:
            exe = binary / (name + ".exe" if windows else name)
            data = json.loads(
                subprocess.check_output(
                    [str(exe), *cmds[name]], input=body, env=env, cwd=path, timeout=30
                )
            )
            if name == SYMBOL:
                require(
                    data["tool"] == name and data["values"]["limit"] == "4",
                    "wrong settings",
                )
            elif name == ORDER:
                require(data["ok"] and data["sent"] is False, "order check failed")
            else:
                require(data["ok"] and data["count"] == 1, "subscription check failed")
        cli = path / "bin" / (name + ".exe" if windows else name)
        require(
            set(cli.parent.iterdir()) == {cli},
            f"expected only the {name} executable",
        )
        for binary in installed:
            implementation = "Rust" if binary == cli.parent else "Python"
            check_install(name, binary / cli.name, path, env, implementation)
            check_installed_rules(name, binary / cli.name, path, env)
        if name == SECURE:
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(ROOT / "secure-request/checks/engine.py"),
                    str(cli),
                ],
                check=True,
                env=env,
                cwd=path,
                timeout=60,
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    select = sub.add_parser("plan")
    select.add_argument("--tag")
    check = sub.add_parser("check")
    check.add_argument("name", choices=TOOLS)
    check.add_argument("--dist", required=True, type=Path)
    check.add_argument("--crate", required=True, type=Path)
    args = parser.parse_args()
    if args.command == "plan":
        print(json.dumps({"include": plan(args.tag)}, separators=(",", ":")))
    else:
        wheel, sdist, files = check_files(package(args.name), args.dist.resolve(), args.crate)
        install_and_check(args.name, wheel, sdist, files)
        print(args.name, "wheel, sdist and crate OK")


if __name__ == "__main__":
    main()
