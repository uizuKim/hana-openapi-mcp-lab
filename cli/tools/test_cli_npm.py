"""Offline tests. The synthetic native images are never run."""

import gzip
import io
import json
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

import cli_bundle as bundle
import cli_npm as npm
from test_cli_bundle import image


def fixture(target):
    items = bundle.notices()
    for name in bundle.binaries(target):
        items["bin/" + name] = image(target) + name.encode()
    items["SHA256SUMS"] = bundle.checksums(items)
    return items


class NpmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.version = "1.2.3"
        cls.targets = {t: fixture(t) for t in bundle.TARGETS}
        cls.data = npm.build(cls.version, cls.targets)

    def test_universal_package(self):
        self.assertEqual(npm.filename(self.version), "trading-openapi-cli-1.2.3.tgz")
        reverse = dict(reversed(self.targets.items()))
        self.assertEqual(self.data, npm.build(self.version, reverse))
        npm.verify(self.data, self.version, self.targets)
        with tarfile.open(fileobj=io.BytesIO(self.data), mode="r:gz") as tgz:
            files = {}
            for item in tgz:
                self.assertTrue(item.isfile() and item.name.startswith("package/"))
                path = item.name.removeprefix("package/")
                self.assertNotIn(path, files)
                mode = 0o755 if path.startswith(("bin/", "native/")) else 0o644
                self.assertEqual(item.mode, mode)
                files[path] = tgz.extractfile(item).read()
        manifest = json.loads(files.pop("package.json"))
        self.assertEqual(manifest["name"], "trading-openapi-cli")
        self.assertEqual(manifest["version"], self.version)
        self.assertEqual(manifest["license"], "SEE LICENSE IN LICENSE")
        self.assertIn("Commercial use and redistribution, whether free or paid, are prohibited.",
                      manifest["description"])
        self.assertIn("상업적 이용과 유·무상 재배포를 금지합니다.", files["LICENSE"].decode())
        self.assertTrue({"scripts", "dependencies", "optionalDependencies"}.isdisjoint(manifest))
        self.assertEqual(set(manifest["bin"]), set(bundle.TOOLS))
        launcher = files.pop("launch.js")
        for name, script in manifest["bin"].items():
            stub = files.pop(script)
            self.assertTrue(stub.startswith(b"#!/usr/bin/env node\n"))
            self.assertIn(name.encode(), stub)
        for target, payload in self.targets.items():
            for name in bundle.binaries(target):
                exe = files.pop(f"native/{target}/{name}")
                self.assertEqual(exe, payload["bin/" + name])
                self.assertIn(bundle.sha(exe).encode(), launcher)
        notice = "THIRD-PARTY-NOTICES.txt"
        self.assertEqual(files[notice], (bundle.ROOT / notice).read_bytes())
        self.assertEqual(files, bundle.notices())

    def test_reject_invalid_inputs(self):
        for bad in ("01.0.1", "1.0.0-rc", "cli-v1.0.0", "../../outside"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                npm.build(bad, self.targets)
        with self.assertRaises(ValueError):
            npm.build(self.version, {"linux-x86_64": self.targets["linux-x86_64"]})
        target = "linux-x86_64"
        for content in (None, b"changed"):
            changed = dict(self.targets[target])
            del changed["SHA256SUMS"], changed["THIRD-PARTY-NOTICES.txt"]
            if content is not None:
                changed["THIRD-PARTY-NOTICES.txt"] = content
            changed["SHA256SUMS"] = bundle.checksums(changed)
            with self.subTest(missing=content is None), self.assertRaises(ValueError):
                npm.build(self.version, self.targets | {target: changed})
        for name in ("LICENSE", "SHA256SUMS", "bin/trading-openapi-secure", "../unexpected"):
            changed = self.targets[target] | {name: b"changed"}
            with self.subTest(name=name), self.assertRaises(ValueError):
                npm.build(self.version, self.targets | {target: changed})
        with self.assertRaises(ValueError):
            npm.build(self.version, self.targets | {target: self.targets["macos-x86_64"]})

    def test_reject_tampering(self):
        raw = gzip.decompress(self.data)
        for needle in (b'"license"', b"launch.js", b"package/LICENSE-MIT", b"package/native/",
                       image("macos-arm64"), b"0000755"):
            self.assertIn(needle, raw)
            changed = raw.replace(needle, b"X" * len(needle), 1)
            with self.subTest(needle=needle[:24]), self.assertRaises(ValueError):
                npm.verify(gzip.compress(changed), self.version, self.targets)
        for bad in (b"broken", self.data[:-1], self.data + gzip.compress(b"")):
            with self.assertRaises(ValueError):
                npm.verify(bad, self.version, self.targets)
        with self.assertRaises(ValueError):
            npm.verify(self.data, "1.2.4", self.targets)

    @unittest.skipUnless(shutil.which("node"), "requires Node.js")
    def test_tampered_executable_fails_before_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with tarfile.open(fileobj=io.BytesIO(self.data), mode="r:gz") as tgz:
                for item in tgz:
                    path = root / item.name
                    self.assertTrue(path.resolve().is_relative_to(root.resolve()))
                    path.parent.mkdir(exist_ok=True, parents=True)
                    data = tgz.extractfile(item).read()
                    if "native" in path.parts:
                        data = b"X" * len(data)
                    path.write_bytes(data)
            shim = root / "package/bin/trading-openapi-secure.js"
            result = subprocess.run([shutil.which("node"), shim, "--help"],
                                    capture_output=True, timeout=10, cwd=root)
            self.assertEqual(result.returncode, 1)
            self.assertFalse(result.stdout)
            self.assertTrue(result.stderr.startswith(b"trading-openapi-cli: native executable missing")
                            or result.stderr.startswith(b"trading-openapi-cli: unsupported platform"))


if __name__ == "__main__":
    unittest.main()
