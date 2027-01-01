"""End-to-end release assembly using synthetic native images. Never invokes a registry."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import check_installers
import cli_bundle as bundle
import cli_installers as installers
import cli_npm
import cli_wheel
from test_cli_bundle import image

TAG = "cli-v1.2.3"
VERSION = "1.2.3"


class InstallerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.native = self.root / "native"
        self.ready = self.root / "sealed"
        for target in bundle.TARGETS:
            source = self.root / target
            source.mkdir()
            for command in bundle.binaries(target):
                (source / command).write_bytes(image(target) + command.encode())
            bundle.create(target, source, self.native)
        self.rehash(self.native)

    @staticmethod
    def rehash(folder):
        files = {p.name: p.read_bytes() for p in folder.iterdir() if p.name != "SHA256SUMS"}
        (folder / "SHA256SUMS").write_bytes(bundle.checksums(files))

    def test_installed_notices(self):
        files = bundle.notices()
        installed = self.root / "licenses"
        installed.mkdir()
        for name in bundle.release.LICENSE_HASHES:
            (installed / name).write_bytes(files[name])
        check_installers.verify_notices(installed, files)
        notice = installed / "THIRD-PARTY-NOTICES.txt"
        modified = bytearray(files[notice.name])
        modified[0] ^= 1
        notice.write_bytes(modified)
        with self.assertRaisesRegex(ValueError, "installed notice differs"):
            check_installers.verify_notices(installed, files)
        notice.unlink()
        with self.assertRaisesRegex(ValueError, "missing"):
            check_installers.verify_notices(installed, files)

    def test_one_release_and_no_rebuild(self):
        sums = installers.build(self.native, self.ready, TAG)
        self.assertEqual(installers.verify(self.ready, TAG), sums)
        names = {p.name for p in self.ready.iterdir()}
        self.assertEqual(len(names), 10)
        self.assertEqual(names, installers.asset_names(TAG))
        self.assertIn("trading-openapi-cli-1.2.3.tgz", names)
        self.assertEqual(sum(name.endswith(".whl") for name in names), 4)
        self.assertEqual((self.ready / "SHA256SUMS").read_bytes(), sums.encode())
        for path in self.native.iterdir():
            if path.name != "SHA256SUMS":
                self.assertEqual((self.ready / path.name).read_bytes(), path.read_bytes())
        with self.assertRaises(ValueError):
            installers.build(self.native, self.ready, TAG)
        with self.assertRaises(ValueError):
            installers.verify(self.ready, "cli-v1.2.4")
        with self.assertRaises(ValueError):
            installers.asset_names("cli-v1.2.3-beta.1")

    def test_changed_or_missing_installer_notice_even_after_rehash(self):
        # Rebuild the negative fixtures with valid inner hashes (including wheel
        # RECORD) and outer SHA256SUMS. Verification must use the approved files.
        installers.build(self.native, self.ready, TAG)
        _, targets = installers.verified_files(self.native)
        target = "linux-x86_64"
        notice = "THIRD-PARTY-NOTICES.txt"
        for content in (None, b"modified notice"):
            docs = bundle.notices()
            for files in [docs, *targets.values()]:
                files.pop(notice, None)
                if content is not None:
                    files[notice] = content
            for files in targets.values():
                del files["SHA256SUMS"]
                files["SHA256SUMS"] = bundle.checksums(files)
            with patch.object(bundle, "notices", side_effect=docs.copy):
                changed = {
                    cli_npm.filename(VERSION): cli_npm.build(VERSION, targets),
                    cli_wheel.filename(target, VERSION): cli_wheel.build(target, VERSION, targets[target]),
                }
            for name, data in changed.items():
                path = self.ready / name
                original = path.read_bytes()
                path.write_bytes(data)
                self.rehash(self.ready)
                with self.subTest(name=name, missing=content is None), self.assertRaises(ValueError):
                    installers.verify(self.ready, TAG)
                path.write_bytes(original)

    def test_tampering_even_after_rehash(self):
        installers.build(self.native, self.ready, TAG)
        for name in [cli_npm.filename(VERSION), cli_wheel.filename("linux-x86_64", VERSION)]:
            path = self.ready / name
            original = path.read_bytes()
            path.write_bytes(original + b"unexpected")
            self.rehash(self.ready)
            with self.subTest(name=name), self.assertRaises(ValueError):
                installers.verify(self.ready, TAG)
            path.write_bytes(original)
        self.rehash(self.ready)
        (self.ready / "debug.log").touch()
        with self.assertRaises(ValueError):
            installers.verify(self.ready, TAG)
        (self.ready / "debug.log").unlink()
        (self.ready / cli_npm.filename(VERSION)).unlink()
        with self.assertRaises(ValueError):
            installers.verify(self.ready, TAG)

    def test_bad_inputs_and_failed_build_leave_no_partial_release(self):
        with patch.object(cli_wheel, "build", side_effect=ValueError("testing failure")):
            with self.assertRaises(ValueError):
                installers.build(self.native, self.ready, TAG)
        self.assertFalse(self.ready.exists())
        (self.native / "SHA256SUMS").write_bytes(b"tampered\n")
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            installers.build(self.native, self.ready, TAG)
        self.assertFalse(self.ready.exists())


if __name__ == "__main__":
    unittest.main()
