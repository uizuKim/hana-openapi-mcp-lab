"""Offline install, run and uninstall the actual package files in fresh homes."""

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import venv
from pathlib import Path

import cli_bundle as bundle
import cli_installers as suite
import cli_npm
import cli_release as release
import cli_wheel
from cli_release import ROOT, TOOLS, require

WINDOWS = os.name == "nt"


def host_target():
    machine = {"amd64": "x86_64", "aarch64": "arm64"}.get(
        platform.machine().lower(), platform.machine().lower())
    system = {"win32": "windows", "darwin": "macos"}.get(sys.platform, sys.platform)
    name = system + "-" + machine
    require(name in bundle.TARGETS, "unsupported installation host")
    return name


def sandbox(home):
    keep = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP",
            "LD_LIBRARY_PATH", "LANG", "LC_ALL", "SYSTEMDRIVE"}
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    pnpm = home / "pnpm"
    env.update(HOME=str(home), USERPROFILE=str(home), APPDATA=str(home / "Roaming"),
               LOCALAPPDATA=str(home / "Local"), XDG_CACHE_HOME=str(home / "cache"),
               XDG_CONFIG_HOME=str(home / "config"), XDG_DATA_HOME=str(home / "data"),
               PNPM_HOME=str(pnpm), npm_config_cache=str(home / "npm-cache"),
               npm_config_userconfig=str(home / ".npmrc"), npm_config_offline="true",
               npm_config_update_notifier="false", NO_UPDATE_NOTIFIER="1", CI="true",
               PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    search = [str(pnpm / "bin"), str(pnpm)]
    if WINDOWS:
        search += [str(Path(shutil.which("node")).parent), os.path.join(env["SYSTEMROOT"], "System32"),
                   env["SYSTEMROOT"]]
    else:
        search.append(env["PATH"])
    env["PATH"] = os.pathsep.join(search)
    return env


def cli_path(bindir, manager, name):
    return bindir / (name + ((".exe" if manager == "pip" else ".cmd") if WINDOWS else ""))


def verify_notices(folder, files):
    for name in release.LICENSE_HASHES:
        expected = files[name]
        require(bundle.read_regular(folder / name, len(expected)) == expected,
                f"installed notice differs: {name}")


def exercise(manager, packages, version, target, files, program=None):
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        env = sandbox(home)
        prefix = home / manager

        def run(*args):
            subprocess.run(args, env=env, cwd=home, check=True, stdin=subprocess.DEVNULL,
                           timeout=180)

        if manager == "pip":
            venv.EnvBuilder(with_pip=True).create(prefix)
            bindir = prefix / ("Scripts" if WINDOWS else "bin")
            python = bindir / ("python.exe" if WINDOWS else "python")
            pip = [python, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check"]
            run(*pip, "install", "--no-index", "--no-deps", "--no-cache-dir",
                "--find-links", packages, "--only-binary=:all:", f"{cli_wheel.NAME}=={version}")
            remove = [*pip, "uninstall", "-y", cli_wheel.NAME]
            native = bindir
            info = f"{cli_wheel.DIST}-{version}.dist-info"
            roots = {p.resolve() for p in prefix.rglob(info) if p.parent.name == "site-packages"}
            require(len(roots) == 1, "unexpected pip package layout")
            notices = roots.pop() / "licenses"
        else:
            pm = ["node", program] if program else [shutil.which(manager) or manager]
            tgz = packages / cli_npm.filename(version)
            safe = ["--offline", "--ignore-scripts"]
            if manager == "npm":
                opts = ["--global", "--prefix", prefix, "--no-audit", "--no-fund", *safe]
                run(*pm, "install", *opts, tgz)
                remove = [*pm, "uninstall", *opts, cli_npm.NAME]
                bindir = prefix if WINDOWS else prefix / "bin"
            else:
                run(*pm, "add", "-g", "--config.package-import-method=copy", *safe, tgz)
                remove = [*pm, "remove", "-g", cli_npm.NAME]
                bindir = prefix / "bin"
                if not cli_path(bindir, manager, release.SECURE).is_file():
                    bindir = prefix
            candidates = [p.parent for p in prefix.rglob("launch.js")
                          if p.parent.name == cli_npm.NAME and p.parent.parent.name == "node_modules"]
            roots = {p.resolve() for p in candidates}
            require(len(roots) == 1, f"unexpected {manager} package layout")
            notices = roots.pop()
            native = notices / "native" / target
        require(native.resolve().is_relative_to(home) and notices.resolve().is_relative_to(home),
                "package outside test home")
        verify_notices(notices, files)
        for name in bundle.binaries(target):
            data = bundle.read_regular(native / name, bundle.MAX_BYTES)
            require((native / name).stat().st_nlink == 1, "shared hard link prevents helper use")
            require(data == files["bin/" + name], f"{manager} installed different bytes: {name}")
        for name in TOOLS:
            command = cli_path(bindir, manager, name)
            require(command.is_file() and command.resolve().is_relative_to(home),
                    f"{manager} did not link {name}")
            release.check_install(name, command, home, env)
            release.check_installed_rules(name, command, home, env)
        secure = cli_path(bindir, manager, release.SECURE)
        checks = ROOT / "secure-request/checks"
        run(sys.executable, "-B", checks / "engine.py", secure)
        run(*remove)
        require(all(not os.path.lexists(cli_path(bindir, manager, n)) for n in TOOLS),
                "command still installed after removal")
        print(f"{manager} {target}: three commands, native checksums, notices, local IPC and removal OK",
              flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--target", choices=bundle.TARGETS)
    parser.add_argument("--npm-cli", type=Path)
    parser.add_argument("--pnpm-cli", type=Path)
    args = parser.parse_args()
    target = host_target()
    require(not args.target or args.target == target, "runner platform mismatch")
    version = suite.bundle_version(args.tag)
    folder = args.input.resolve()
    _, targets = suite.verified_files(folder, args.tag)
    for manager, program in (("npm", args.npm_cli), ("pnpm", args.pnpm_cli), ("pip", None)):
        exercise(manager, folder, version, target, targets[target],
                 program.resolve() if program else None)


if __name__ == "__main__":
    main()
