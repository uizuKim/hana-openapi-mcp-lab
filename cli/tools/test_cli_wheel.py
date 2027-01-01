"""Offline wheel tests. The synthetic executable images are never run."""

import base64
import csv
import hashlib
import io
import stat
import unittest
import zipfile
from email.parser import BytesParser

import cli_bundle as bundle
import cli_wheel as wheel
from test_cli_bundle import image

VERSION = "1.2.3"
STEM = "trading_openapi_cli-1.2.3"
INFO = STEM + ".dist-info/"
SCRIPTS = STEM + ".data/scripts/"
LICENSES = ["LICENSE", "LICENSE-MIT", "THIRD-PARTY-NOTICES.txt"]


def fixture(target):
    files = bundle.notices()
    for name in bundle.binaries(target):
        files["bin/" + name] = image(target) + name.encode()
    files["SHA256SUMS"] = bundle.checksums(files)
    return files


class WheelTests(unittest.TestCase):
    def test_platform_wheels_and_records(self):
        tags = {
            "windows-x86_64": "win_amd64",
            "linux-x86_64": "manylinux_2_39_x86_64",
            "macos-arm64": "macosx_15_0_arm64",
            "macos-x86_64": "macosx_15_0_x86_64",
        }
        self.assertEqual(tags.keys(), bundle.TARGETS.keys())
        for target, platform in tags.items():
            with self.subTest(target=target):
                tag = "py3-none-" + platform
                self.assertEqual(wheel.filename(target, VERSION), f"{STEM}-{tag}.whl")
                files = fixture(target)
                data = wheel.build(target, VERSION, files)
                wheel.verify(data, target, VERSION, dict(reversed(files.items())))
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    entries = archive.namelist()
                    scripts = {SCRIPTS + name for name in bundle.binaries(target)}
                    expected = scripts | {INFO + path for path in [
                        *("licenses/" + name for name in LICENSES), "VERSIONS.json",
                        "README.txt", "METADATA", "WHEEL", "RECORD",
                    ]}
                    self.assertCountEqual(entries, expected)
                    self.assertEqual(len(scripts), 3)
                    for entry in archive.infolist():
                        name = entry.filename
                        mode = entry.external_attr >> 16
                        self.assertTrue(stat.S_ISREG(mode))
                        self.assertEqual(stat.S_IMODE(mode), 0o755 if name in scripts else 0o644)
                        if name in scripts:
                            original = files["bin/" + name.removeprefix(SCRIPTS)]
                            self.assertEqual(archive.read(name), original)
                    for name in [*LICENSES, "VERSIONS.json", "README.txt"]:
                        prefix = "licenses/" if name in LICENSES else ""
                        self.assertEqual(archive.read(INFO + prefix + name), files[name])
                    metadata = BytesParser().parsebytes(archive.read(INFO + "METADATA"))
                    self.assertEqual(metadata["Metadata-Version"], "2.4")
                    self.assertEqual(metadata["Name"], "trading-openapi-cli")
                    self.assertEqual(metadata["Version"], VERSION)
                    self.assertIsNone(metadata["Requires-Dist"])
                    self.assertEqual(metadata["License-Expression"], wheel.CLI_LICENSE)
                    self.assertEqual(metadata.get_all("Classifier"), ["Private :: Do Not Upload"])
                    self.assertIn("Commercial use and redistribution, whether free or paid, are prohibited.",
                                  metadata.get_payload())
                    self.assertEqual(metadata.get_all("License-File"), LICENSES)
                    self.assertIn("/tree/cli-v1.2.3/cli", metadata["Project-URL"])
                    marker = BytesParser().parsebytes(archive.read(INFO + "WHEEL"))
                    self.assertEqual(marker["Tag"], tag)
                    self.assertEqual(marker["Root-Is-Purelib"], "false")
                    rows = list(csv.reader(archive.read(INFO + "RECORD").decode().splitlines()))
                    self.assertCountEqual([r[0] for r in rows], expected)
                    self.assertEqual(rows[-1], [INFO + "RECORD", "", ""])
                    for name, digest, size in rows[:-1]:
                        raw = archive.read(name)
                        h = base64.urlsafe_b64encode(hashlib.sha256(raw).digest())
                        self.assertEqual(digest, "sha256=" + h.decode().rstrip("="))
                        self.assertEqual(int(size), len(raw))

    def test_reject_untrusted_target_and_version(self):
        for target in ("linux-aarch64", "any", "linux-x86_64/../other"):
            with self.subTest(target=target), self.assertRaises(ValueError):
                wheel.filename(target, VERSION)
        for version in ("", "../1.2.3", "1.2.03", "1.2.3rc1", "1.2.3\nName: other"):
            with self.subTest(version=version), self.assertRaises(ValueError):
                wheel.filename("linux-x86_64", version)

    def test_reject_changed_inputs(self):
        target = "linux-x86_64"
        for change in ("extra", "missing", "notice", "third-party", "missing-third-party",
                       "architecture", "checksum"):
            files = fixture(target)
            files.pop("SHA256SUMS")
            first = "bin/" + bundle.binaries(target)[0]
            if change == "extra":
                files["../unexpected"] = b"extra"
            elif change == "missing":
                del files[first]
            elif change == "notice":
                files["LICENSE"] += b"modified"
            elif change == "third-party":
                files["THIRD-PARTY-NOTICES.txt"] += b"modified"
            elif change == "missing-third-party":
                del files["THIRD-PARTY-NOTICES.txt"]
            elif change == "architecture":
                files[first] = image("macos-x86_64")
            files["SHA256SUMS"] = bundle.checksums(files)
            if change == "checksum":
                files[first] += b"modified"
            with self.subTest(change=change), self.assertRaises(ValueError):
                wheel.build(target, VERSION, files)

    def test_reject_tampered_artifact(self):
        target = "linux-x86_64"
        files = fixture(target)
        data = wheel.build(target, VERSION, files)
        first = files["bin/" + bundle.binaries(target)[0]]
        for modified in (data + b"trailing", data[:-1], data.replace(first, first[::-1]),
                         data.replace(b"License-Expression", b"Modified-Statement"),
                         data.replace(b"Private :: Do Not Upload", b"Public :: Do Not Upload!"),
                         data.replace(b"sha256=", b"sha256?")):
            with self.assertRaises(ValueError):
                wheel.verify(modified, target, VERSION, files)
        with self.assertRaises(ValueError):
            wheel.verify(data, target, "1.2.4", files)


if __name__ == "__main__":
    unittest.main()
