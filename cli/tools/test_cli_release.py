"""Regression checks for isolated packages and version-tag routing."""

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import cli_release as release
from check_cli_advisories import affected, audit


def check_workflows(root):
    """Check the development workflows or the one lab workflow used by this snapshot."""
    folder = root / ".github/workflows"
    public = root.name == "cli" and not folder.is_dir()
    if public:
        workflows = [root.parent / ".github/workflows/cli-release.yml"]
    else:
        release.require((folder / "publish-cli.yml").is_file(), "missing development workflow")
        workflows = [p for p in folder.iterdir() if p.suffix in {".yml", ".yaml"}]
    for path in workflows:
        release.require(path.is_file(), f"missing workflow {path.name}")
        text = path.read_text("utf8")
        # The lab signs build provenance. Neither workflow may publish to a registry.
        if re.search(r"id-token:\s*write\b", text, re.I):
            release.require(
                public and re.search(r"uses:\s*actions/attest(?:-build-provenance)?@", text),
                f"unexpected identity token permission in {path.name}",
            )
        forbidden = (
            r"\bcargo\s+(?:\+\S+\s+)?publish\b|\btwine\s+upload\b|pypi-publish@|"
            r"crates-io-auth-action@|CARGO_REGISTRY_TOKEN|CARGO_REGISTRIES_\w+_TOKEN|"
            r"\b(?:npm|pnpm)\s+(?:[^\n]*?\s+)?publish\b|\b(?:NPM_TOKEN|NODE_AUTH_TOKEN)\b|"
            r"\b(?:PYPI|CRATES_IO|TWINE)_\w*(?:TOKEN|PASSWORD)\b"
        )
        release.require(not re.search(forbidden, text, re.I), f"registry publishing in {path.name}")


class AliasTests(unittest.TestCase):
    def check_aliases(self, shell, args, script, probe):
        program = shutil.which(shell)
        if not program:
            self.skipTest(f"{shell} is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copyfile(release.ROOT / "tools" / script, root / script)
            # Provide two command names only. No test should call an installed CLI.
            for name in (release.SYMBOL, release.ORDER):
                stub = root / (name + (".exe" if os.name == "nt" else ""))
                stub.touch()
                stub.chmod(0o755)
            subprocess.run(
                [program, *args, probe],
                cwd=root,
                check=True,
                timeout=15,
                env={**os.environ, "BASH_ENV": "", "ZDOTDIR": tmp},
            )

    @unittest.skipIf(os.name == "nt", "native POSIX shells")
    def test_bash_and_zsh_aliases(self):
        for shell, args in (("bash", ["--norc", "-c"]), ("zsh", ["-f", "-c"])):
            with self.subTest(shell=shell):
                self.check_aliases(
                    shell,
                    args,
                    "cli-aliases.sh",
                    """
                    set -eu
                    if [ -n "${BASH_VERSION:-}" ]; then shopt -s expand_aliases; fi
                    PATH="$PWD"
                    alias t-check=reserved hana-symbol=original
                    . ./cli-aliases.sh
                    . ./cli-aliases.sh
                    case "$(alias t-symbol)" in *trading-openapi-symbol*) ;; *) exit 1 ;; esac
                    case "$(alias t-check)" in *reserved*) ;; *) exit 1 ;; esac
                    case "$(alias hana-symbol)" in *original*) ;; *) exit 1 ;; esac
                    if command -v t-secure >/dev/null 2>&1; then exit 1; fi
                    """,
                )

    def test_powershell_aliases(self):
        self.check_aliases(
            "pwsh",
            ["-NoProfile", "-NonInteractive", "-Command"],
            "cli-aliases.ps1",
            """
            $ErrorActionPreference = 'Stop'
            $env:PATH = $PWD.Path
            Set-Alias -Name t-check -Value Get-Date
            Set-Alias -Name hana-symbol -Value Get-Location
            . ./cli-aliases.ps1
            . ./cli-aliases.ps1
            if ((Get-Alias t-symbol).Definition -ne 'trading-openapi-symbol') { exit 1 }
            if ((Get-Alias t-check).Definition -ne 'Get-Date') { exit 1 }
            if ((Get-Alias hana-symbol).Definition -ne 'Get-Location') { exit 1 }
            if (Get-Alias t-secure -ErrorAction SilentlyContinue) { exit 1 }
            """,
        )


class ReleaseTests(unittest.TestCase):
    def fixture(self, name):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = release.TOOLS[name]
        path = Path(tmp.name) / folder
        path.mkdir()
        for file in (
            "Cargo.toml",
            "Cargo.lock",
            "pyproject.toml",
            "python/requirements.txt",
            "LICENSE",
            "LICENSE-MIT",
            release.NOTICES,
        ):
            source = release.ROOT / folder / file
            if source.exists():
                (path / file).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, path / file)
        return path

    def test_no_tag_checks_all(self):
        packages = release.plan()
        self.assertEqual([p["name"] for p in packages], list(release.TOOLS))
        for item in packages:
            tag = f"{item['name']}-v{item['version']}"
            self.assertEqual(release.plan(tag), [item])

    def test_private_package_policy(self):
        for name in release.TOOLS:
            for filename, old, new in (
                ("Cargo.toml", "publish = false", 'publish = ["crates-io"]'),
                ("Cargo.toml", "publish = false", ""),
                ("pyproject.toml", 'classifiers = ["Private :: Do Not Upload"]', ""),
            ):
                with self.subTest(name=name, file=filename):
                    target = self.fixture(name)
                    path = target / filename
                    raw = path.read_text("utf8")
                    self.assertIn(old, raw)
                    path.write_text(raw.replace(old, new), encoding="utf8")
                    with self.assertRaisesRegex(ValueError, "publishing|upload guard"):
                        release.package(name, target.parent)

    def test_repository_metadata(self):
        lab = "https://github.com/uizuKim/hana-openapi-mcp-lab"
        for name in release.TOOLS:
            self.assertEqual(release.project_urls(name), {
                "Repository": lab,
                "Homepage": f"{lab}/tree/main/cli/{release.TOOLS[name]}",
                "Issues": f"{lab}/issues",
            })
            target = self.fixture(name)
            release.package(name, target.parent)
            for filename, keys in [
                ("Cargo.toml", ("homepage", "repository")),
                ("pyproject.toml", ("Homepage", "Repository", "Issues")),
            ]:
                file = target / filename
                original = file.read_text("utf8")
                for key in keys:
                    with self.subTest(name=name, filename=filename, key=key):
                        wrong = original.replace(
                            f'{key} = "{release.REPOSITORY}', f'{key} = "https://example.invalid'
                        )
                        self.assertNotEqual(original, wrong)
                        file.write_text(wrong, "utf8")
                        with self.assertRaisesRegex(ValueError, "repository mismatch"):
                            release.package(name, target.parent)
                        file.write_text(original, "utf8")

    def test_no_registry_publish_job(self):
        check_workflows(release.ROOT)

    def test_release_workflow_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            lab = Path(tmp)
            public = lab / "cli"
            public.mkdir()
            folder = lab / ".github/workflows"
            folder.mkdir(parents=True)
            path = folder / "cli-release.yml"
            other = folder / "publish-cli.yml"
            other.write_text("run: cargo publish\n", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "missing workflow"):
                check_workflows(public)
            path.write_text("id-token: write\nuses: actions/attest@fixture\n", encoding="utf8")
            check_workflows(public)
            other.write_text("permissions: read-all\n", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "unexpected identity token"):
                check_workflows(lab)
            for action in ("npm publish", "pnpm publish", "NPM_TOKEN", "NODE_AUTH_TOKEN",
                           "cargo publish", "twine upload", "pypa/gh-action-pypi-publish@v1",
                           "rust-lang/crates-io-auth-action@v1", "CARGO_REGISTRY_TOKEN",
                           "PYPI_API_TOKEN", "TWINE_PASSWORD"):
                with self.subTest(action=action):
                    path.write_text(action, encoding="utf8")
                    with self.assertRaisesRegex(ValueError, "registry publishing"):
                        check_workflows(public)

    def test_tool_names(self):
        self.assertEqual(set(release.TOOLS), {
            "trading-openapi-symbol", "trading-openapi-order-check", "trading-openapi-secure",
        })

    def test_invalid_tags(self):
        item = release.package(release.SYMBOL)
        tag = "trading-openapi-symbol-v" + item["version"]
        for value in (
            "",
            "v1.2.3",
            "trading-openapi-symbol-v",
            "trading-openapi-symbol-v00.1.2",
            "hana-symbol-v0.2.0",
            "hana-order-check-v0.2.0",
            "hana-symbol-v0.3.0",
            "hana-order-check-v0.3.0",
            "trading-openapi-symbol-v0.2.0",
            "trading-openapi-order-check-v0.2.0",
            "hana-unknown-v1.0.0",
            "hana-secure-v0.4.0",
            "hana-secure-v0.5.0",
            "trading-openapi-secure-v0.4.0",
            tag + ".1",
            tag + "-rc1",
            tag + "\n",
            tag + "/other",
        ):
            with self.subTest(tag=value), self.assertRaises(ValueError):
                release.plan(value)

    def test_mismatched_sources(self):
        name = release.SYMBOL
        target = self.fixture(name)
        version = release.package(name, target.parent)["version"]
        for filename in ("Cargo.toml", "Cargo.lock", "pyproject.toml"):
            file = target / filename
            data = file.read_bytes()
            with self.subTest(file=filename):
                file.write_bytes(
                    data.replace(version.encode(), (version + ".1").encode())
                )
                with self.assertRaises(ValueError):
                    release.plan(f"{name}-v{version}", target.parent)
                file.write_bytes(data)

    def test_cannot_relabel_previous_versions(self):
        for name in release.TOOLS:
            target = self.fixture(name)
            current = release.package(name, target.parent)["version"]
            prior = "0.4.0" if name == release.SECURE else "0.2.0"
            for filename in ("Cargo.toml", "Cargo.lock", "pyproject.toml"):
                file = target / filename
                data = file.read_bytes()
                file.write_bytes(data.replace(current.encode(), prior.encode()))
            with (
                self.subTest(name=name),
                self.assertRaisesRegex(ValueError, "predates"),
            ):
                release.package(name, target.parent)

    def test_license_and_command_drift(self):
        for name in release.TOOLS:
            target = self.fixture(name)
            legacy = release.legacy_name(name)
            module = name.replace("-", "_")
            for filename, old, new in [
                ("pyproject.toml", release.CLI_LICENSE, "MIT"),
                ("pyproject.toml", release.CLI_LICENSE,
                 "LicenseRef-Trading-OpenAPI-CLI-No-Resale-1.0"),
                ("pyproject.toml", ', "LICENSE-MIT"', ""),
                ("pyproject.toml", ', "THIRD-PARTY-NOTICES.txt"', ""),
                ("pyproject.toml", name + " =", legacy + " ="),
                ("pyproject.toml", module + ".__main__", "previous.__main__"),
                ("Cargo.toml", 'license-file = "LICENSE"', 'license = "MIT"'),
                ("Cargo.toml", "license-file =", 'license = "MIT"\nlicense-file ='),
                ("Cargo.toml", '"/LICENSE-MIT",', ""),
                ("Cargo.toml", '"/THIRD-PARTY-NOTICES.txt",', ""),
                (
                    "Cargo.toml",
                    '[[bin]]\nname = "' + name,
                    '[[bin]]\nname = "' + legacy,
                ),
                ("Cargo.lock", name, legacy),
            ]:
                with self.subTest(name=name, filename=filename, change=new):
                    file = target / filename
                    data = file.read_bytes()
                    self.assertIn(old.encode(), data)
                    file.write_bytes(data.replace(old.encode(), new.encode()))
                    with self.assertRaises(ValueError):
                        release.package(name, target.parent)
                    file.write_bytes(data)

    def test_advisory_snapshot(self):
        # Use synthetic local records only, including a withdrawn notice.
        version = next(
            item["version"]
            for item in release.manifest(release.ROOT / "symbol-search/Cargo.lock")["package"]
            if item["name"] == "zip"
        )
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            packages = ("apsw", "setuptools", "build", "twine", "keyring", "websockets")
            keys = [name + "==1.0.0" for name in packages]
            index = folder / "versions.json"
            index.write_text(json.dumps(keys), encoding="utf8")
            for name, pair in zip(packages, keys):
                info = {"name": name, "version": "1.0.0"}
                document = {"info": info, "vulnerabilities": []}
                (folder / (pair + ".json")).write_text(json.dumps(document), encoding="utf8")
            record = {
                "id": "TEST-OSV",
                "affected": [{
                    "package": {"name": "zip", "ecosystem": "crates.io"},
                    "versions": [version],
                }],
            }
            with zipfile.ZipFile(folder / "osv-crates.zip", "w") as db:
                db.writestr("active.json", json.dumps(record))
                db.writestr("old.json", json.dumps(dict(record, id="OLD", withdrawn="2026-01-01")))
            target = folder / "websockets==1.0.0.json"
            document = json.loads(target.read_bytes())
            document["vulnerabilities"] = [{"id": "TEST-PYPI"}]
            target.write_text(json.dumps(document), encoding="utf8")
            result = audit(folder)
            self.assertEqual(result["active_records"], 1)
            self.assertEqual(
                result["matches"],
                [("websockets", "1.0.0", "TEST-PYPI"), ("zip", version, "TEST-OSV")],
            )
            document["info"]["version"] = "2.0.0"
            target.write_text(json.dumps(document), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "snapshot mismatch"):
                audit(folder)
            target.unlink()
            with self.assertRaises(FileNotFoundError):
                audit(folder)
            index.write_text(json.dumps(keys[:-1]), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "Incomplete advisory snapshot"):
                audit(folder)

    def test_advisory_ranges(self):
        def match(version, events):
            return affected(version, {"ranges": [{"type": "SEMVER", "events": events}]})

        events = [{"introduced": "0"}, {"fixed": "0.39.0"}]
        self.assertTrue(match("0.38.1", events))
        self.assertTrue(match("0.39.0-rc.2", events))
        self.assertFalse(match("0.39.0", events))
        self.assertFalse(match("0.39.1+build", events))
        events += [{"introduced": "1.1.0"}, {"last_affected": "1.2.0"}]
        self.assertTrue(match("1.2.0", events))
        self.assertFalse(match("1.2.1", events))
        self.assertTrue(affected("1.2.1", {"versions": ["1.2.1"]}))
        with self.assertRaises(ValueError):
            match("0.39.0", [{"unknown": "1.0.0"}])

    def test_reject_insecure_dependencies(self):
        for name in release.TOOLS:
            target = self.fixture(name)
            release.package(name, target.parent)
            for package, version in [
                ("chrono", "0.4.43"), ("time", "0.3.40"),
                *([("libsqlite3-sys", "0.38.1")] if name != release.SECURE else []),
                *([("zip", "9.0.4")] if name == release.SYMBOL else []),
            ]:
                with self.subTest(name=name, package=package):
                    lock = target / "Cargo.lock"
                    original = lock.read_bytes()
                    lock.write_bytes(original + f'\n[[package]]\nname="{package}"\nversion="{version}"\n'.encode())
                    with self.assertRaisesRegex(ValueError, package):
                        release.package(name, target.parent)
                    lock.write_bytes(original)
            for file, before, after in [
                ("pyproject.toml", release.BUILD_REQUIREMENT, "setuptools>=82"),
                ("python/requirements.txt", "websockets>=16", "websockets>=10")
                if name == release.SECURE else ("pyproject.toml", release.SQLITE_REQUIREMENT, "apsw>=3.51"),
            ]:
                source = target / file
                original = source.read_bytes()
                source.write_bytes(original.replace(before.encode(), after.encode()))
                with self.assertRaisesRegex(ValueError, "dependency"):
                    release.package(name, target.parent)
                source.write_bytes(original)

    def test_third_party_notices_cover_every_dependency(self):
        document = (release.ROOT / release.NOTICES).read_bytes()
        index, body = document.decode().split("\n4. License texts and attributions\n", 1)
        sections = re.split(r"^\[(N[0-9]+)\]\n", body, flags=re.M)
        texts = dict(zip(sections[1::2], sections[2::2]))
        self.assertEqual(len(texts), len(sections) // 2)
        self.assertTrue(all(text.strip() for text in texts.values()))
        self.assertEqual(set(re.findall(r"^  \[(N[0-9]+)\]", index, re.M)), set(texts))
        entries = re.split(r"\n\n(?=Cargo: |Python: )", index)
        self.assertEqual(len(entries) - 1, len(release.covered_crates(document)) + 3)
        for entry in entries[1:]:
            self.assertRegex(entry.split("\n\n")[0], r"\n  \[N[0-9]+\] ")
        for key in ("apsw", "websockets", "keyring"):
            self.assertIn("Python: " + key + " ", index)
        self.assertIn("COPYRIGHT-library.html", index)
        self.assertIn("LICENSE-BoringSSL", index)
        self.assertIn("SQLite ", index)
        tokio = next(x for x in entries if x.startswith("Cargo: tokio "))
        refs = re.findall(r"\[(N[0-9]+)\]", tokio)
        self.assertIn("Copyright (c) Tokio Contributors", "\n".join(texts[i] for i in refs))
        # These ISC notices are in individual source headers, outside LICENSE files.
        for name, holders in (("rustls-webpki", ("Daniel McCarney", "Rafael Fernández López")),
                              ("ring", ("Intel Corporation",))):
            entry = next(x for x in entries if x.startswith(f"Cargo: {name} "))
            notices = [texts[i] for i in re.findall(r"\[(N[0-9]+)\]", entry)]
            for holder in holders:
                self.assertTrue(any(holder in t and "Permission to use" in t for t in notices),
                                f"Missing {name} source notice for {holder}")

    def test_dependency_change_requires_notice_review(self):
        for name in release.TOOLS:
            folder = self.fixture(name)
            lock = folder / "Cargo.lock"
            data = lock.read_text("utf8")
            checksum = re.search(r'checksum = "([0-9a-f]{64})"', data)[1]
            added = ('\n[[package]]\nname="unreviewed"\nversion="1.0.0"\n'
                     'source="registry+https://github.com/rust-lang/crates.io-index"\n'
                     f'checksum="{checksum}"\n')
            for altered in (data + added, data.replace(checksum, "0" * 64)):
                lock.write_text(altered, encoding="utf8")
                with self.assertRaisesRegex(ValueError, "missing third-party notice"):
                    release.package(name, folder.parent)

    def test_notices_are_required(self):
        for name in release.TOOLS:
            target = self.fixture(name)
            for filename in release.LICENSE_HASHES:
                with self.subTest(name=name, file=filename):
                    file = target / filename
                    data = file.read_bytes()
                    file.unlink()
                    with self.assertRaisesRegex(ValueError, "missing or changed"):
                        release.package(name, target.parent)
                    file.write_bytes(data + b"extra terms")
                    with self.assertRaisesRegex(ValueError, "missing or changed"):
                        release.package(name, target.parent)
                    file.write_bytes(data)

    def test_build_info_is_shared_by_the_three_tools(self):
        # All modules remain independently buildable as a wheel, sdist or crate.
        for rel in ("build.rs", "rust/src/build_info.rs", "setup.py", "python/build_info.py"):
            with self.subTest(path=rel):
                copies = {(release.ROOT / folder / rel).read_bytes()
                          for folder in release.TOOLS.values()}
                self.assertEqual(len(copies), 1)
        for name, folder in release.TOOLS.items():
            source = release.ROOT / folder
            self.assertIn("/build.rs", release.manifest(source / "Cargo.toml")["package"]["include"])
            # Test Python source mode without installing any API dependencies.
            script = "import build_info; assert build_info.show_version(['--version', '--json'])"
            result = subprocess.check_output(
                [sys.executable, "-B", "-c", script], cwd=source / "python",
                env={**os.environ, "SOURCE_DATE_EPOCH": "1234567890"},
            )
            self.assertEqual(json.loads(result), {
                "name": name, "version": release.package(name)["version"],
                "implementation": "Python", "build_date": None, "timezone": "Asia/Seoul",
            })

    def test_build_information_matches_commit_date_in_korea(self):
        for info in release.plan():
            for lang in ("Python", "Rust"):
                data = {"name": info["name"], "version": info["version"],
                        "implementation": lang, "timezone": "Asia/Seoul"}
                for epoch, day in (("1798729199", "2026-12-31"), ("1798729200", "2027-01-01")):
                    with self.subTest(tool=info["name"], language=lang, epoch=epoch), \
                            patch.dict(os.environ, SOURCE_DATE_EPOCH=epoch):
                        data["build_date"] = day
                        self.assertEqual(release.verify_build_info(data, info, lang), day)
                        for field, wrong in (("build_date", None), ("build_date", "2027-02-30"),
                                             ("build_date", "2026-12-30"), ("build_date", "20270101"),
                                             ("implementation", "other"), ("name", "wrong-tool"),
                                             ("version", "0.0.0"), ("timezone", "UTC")):
                            with self.assertRaises(ValueError):
                                release.verify_build_info({**data, field: wrong}, info, lang)
                for invalid in ("", "-1", "+42", "invalid", "9" * 30):
                    with patch.dict(os.environ, SOURCE_DATE_EPOCH=invalid), self.assertRaises(ValueError):
                        release.verify_build_info(data, info, lang)

    def test_release_uses_commit_time_for_build_and_install_checks(self):
        root = release.ROOT
        paths = [root / ".github/workflows/publish-cli.yml", root / "release/cli-release.yml"]
        if root.name == "cli" and not (root / ".github/workflows").is_dir():
            paths = [root.parent / ".github/workflows/cli-release.yml"]
        for path in paths:
            text = path.read_text(encoding="utf8")
            for marker in ("python -m build", 'tools/cli_bundle.py "$PLATFORM"', "tools/check_installers.py"):
                with self.subTest(workflow=path.name, command=marker):
                    self.assertIn(marker, text)
                    step = text.split(marker, 1)[0].rsplit("run: |", 1)[-1]
                    self.assertIn('SOURCE_DATE_EPOCH="$(git log -1 --format=%ct)"', step)
                    self.assertIn("export SOURCE_DATE_EPOCH", step)

    def test_shared_license_policy(self):
        root = release.ROOT
        restriction = "상업적 이용과 유·무상 재배포를 금지합니다."
        terms = (root / "LICENSE").read_text("utf8")
        self.assertIn("SPDX-License-Identifier: " + release.CLI_LICENSE, terms)
        for phrase in (restriction, "본인 명의의 계좌", "비상업적 연구", "기업의 내부 업무",
                       "무상 공유", "원본이나 수정본", "이전 조건으로 이미 제공된 사본", "LICENSE-MIT"):
            self.assertIn(phrase, terms)
        for name, folder in release.TOOLS.items():
            path = root / folder
            version = ".".join(map(str, release.FIRST_VERSION[name]))
            self.assertIn(f"{name} {version}", terms)
            for notice in release.LICENSE_HASHES:
                self.assertEqual((path / notice).read_bytes(), (root / notice).read_bytes())
            for file in ("PACKAGE.md", "README.md"):
                self.assertIn(restriction, (path / file).read_text("utf8"))
        for file in ("README.md", "docs/cli.md", "docs/install.md", "docs/binary-usage.txt"):
            self.assertIn(restriction, (root / file).read_text("utf8"))

    def test_generated_python_metadata(self):
        for name in release.TOOLS:
            self.assert_metadata(release.package(name))

    def assert_metadata(self, info):
        header = (
            f"Name: {info['name']}\nVersion: {info['version']}\n"
            f"License-Expression: {release.CLI_LICENSE}\n"
            "License-File: LICENSE\nLicense-File: LICENSE-MIT\n"
            f"License-File: {release.NOTICES}\n"
            f"Classifier: {release.PRIVATE_CLASSIFIER}\n"
        )
        header += "".join(
            f"Project-URL: {label}, {url}\n"
            for label, url in release.project_urls(info["name"]).items()
        )
        base = header
        header += "".join(f"Requires-Dist: {r}\n" for r in release.dependencies(info["name"]))
        for key in ("METADATA", "PKG-INFO"):
            release.check_metadata({key: header.encode()}, key, info)
            for bad in (
                base,
                header.replace(f"Classifier: {release.PRIVATE_CLASSIFIER}\n", ""),
                header + "Requires-Dist: extra-package\n",
                header.replace(release.REPOSITORY, "https://example.invalid"),
                header + f"Project-URL: Repository, {release.REPOSITORY}\n",
                header.replace(info["name"], release.legacy_name(info["name"])),
                header.replace(info["version"], "0.0.0"),
                header.replace(release.CLI_LICENSE, "MIT"),
                header.replace("License-File: LICENSE-MIT\n", ""),
                header.replace(f"License-File: {release.NOTICES}\n", ""),
                header + "License: MIT\n",
                header + "License-Expression: MIT\n",
                header + "License-File: LICENSE\n",
                header + "Classifier: License :: OSI Approved :: MIT License\n",
            ):
                with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                    release.check_metadata({key: bad.encode()}, key, info)

    def test_generated_commands(self):
        for name in release.TOOLS:
            self.assert_commands(name)

    def assert_commands(self, name):
        module = name.replace("-", "_")
        legacy = release.legacy_name(name)
        entry = f"[console_scripts]\n{name} = {module}.__main__:main\n"
        key = "entry_points.txt"
        for text in (
            entry.replace(name, legacy),
            entry + f"{legacy} = other:main\n",
        ):
            with self.assertRaises(ValueError):
                release.check_scripts({key: text.encode()}, key, name, module)
        cargo = release.manifest(release.ROOT / release.TOOLS[name] / "Cargo.toml")
        version = cargo["package"]["version"]
        cargo["bin"].append({"name": "hana-engine", "path": "rust/src/main.rs"})
        with self.assertRaisesRegex(ValueError, "command"):
            release.check_cargo(cargo, name, version)

    def test_reject_missing_changed_and_unexpected_files(self):
        expected = {"LICENSE": b"license"}
        for actual in ({}, {"LICENSE": b"changed"}, {**expected, "tool.exe": b""}):
            with self.assertRaises(ValueError):
                release.compare(actual, expected, set())

    def test_archive_paths(self):
        for path in ["wrong/name", "package/../name", "/absolute", "package/a\\b"]:
            with self.subTest(path=path):
                buf = io.BytesIO()
                with tarfile.open(fileobj=buf, mode="w") as tar:
                    tar.addfile(tarfile.TarInfo(path))
                buf.seek(0)
                with tarfile.open(fileobj=buf) as tar, self.assertRaises(ValueError):
                    release.archive_files(tar, "package")


if __name__ == "__main__":
    unittest.main()
