"""Offline packaging tests. The synthetic byte fixtures are never executed."""

import copy
import gzip
import io
import json
import stat
import tarfile
import tempfile
import unittest
import warnings
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import cli_bundle as bundle


def image(target):
    content = bytearray(512)
    if target == "windows-x86_64":
        content[:2] = b"MZ"
        content[60] = 128
        content[128:134] = b"PE\0\0\x64\x86"
        content[150] = 2
        content[152:154] = b"\x0b\x02"
    elif target == "linux-x86_64":
        content[:6] = b"\x7fELF\x02\x01"
        content[16] = 3
        content[18] = 62
    else:
        content[:4] = b"\xcf\xfa\xed\xfe"
        content[4] = 12 if target == "macos-arm64" else 7
        content[7] = 1
        content[12] = 2
    return bytes(content)


def modified(files, *, windows=False, link="", mode="", extra=None):
    """Construct a malformed fixture without extracting any archive."""
    buf = io.BytesIO()
    items = [*files.items()]
    if extra:
        items.append(extra)
    if windows:
        with zipfile.ZipFile(buf, "w") as archive:
            for key, data in items:
                item = zipfile.ZipInfo(key)
                attrs = stat.S_IFLNK if link == key else stat.S_IFREG
                attrs |= 0o755 if key.startswith("bin/") and key != mode else 0o644
                item.external_attr = attrs << 16
                archive.writestr(item, data, compress_type=zipfile.ZIP_DEFLATED)
    else:
        with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.USTAR_FORMAT) as archive:
            for key, data in items:
                item = tarfile.TarInfo(key)
                item.size = len(data)
                item.mode = 0o755 if key.startswith("bin/") and key != mode else 0o644
                if key == link:
                    item.type = tarfile.SYMTYPE
                    item.linkname = "LICENSE"
                archive.addfile(item, io.BytesIO(data))
    return buf.getvalue()


class BundleTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.base = Path(root.name)
        self.incoming = self.base / "incoming"
        self.handoff = self.base / "handoff"

    def archive(self, target):
        source = self.base / target
        source.mkdir()
        for name in bundle.binaries(target):
            (source / name).write_bytes(image(target) + name.encode())
        for filename in (".env", "main.rs", "extra.exe", "private.log", "cli-cases.json"):
            (source / filename).write_text("excluded", encoding="utf8")
        return bundle.create(target, source, self.incoming / ("native-" + target))

    def test_exact_contents_and_reproducible_archives(self):
        self.assertEqual(bundle.asset_names(), {
            "trading-openapi-cli-windows-x86_64.zip", "trading-openapi-cli-linux-x86_64.tar.gz",
            "trading-openapi-cli-macos-arm64.tar.gz", "trading-openapi-cli-macos-x86_64.tar.gz",
            "SHA256SUMS",
        })
        for target in bundle.TARGETS:
            with self.subTest(target=target):
                path = self.archive(target)
                files = bundle.verify(path, target)
                names = {"bin/" + n for n in bundle.binaries(target)}
                self.assertEqual(set(files), names | {
                    "LICENSE", "LICENSE-MIT", "THIRD-PARTY-NOTICES.txt",
                    "SHA256SUMS", "README.txt", "VERSIONS.json",
                })
                self.assertEqual(len(names), 3)
                self.assertEqual(set(json.loads(files["VERSIONS.json"])), set(bundle.TOOLS))
                copy_path = bundle.create(target, self.base / target, self.base / "repeat")
                self.assertEqual(path.read_bytes(), copy_path.read_bytes())

    def test_third_party_notice_survives_repackaging(self):
        notice = "THIRD-PARTY-NOTICES.txt"
        expected = (bundle.ROOT / notice).read_bytes()
        for target in bundle.TARGETS:
            files = bundle.verify(self.archive(target), target)
            self.assertEqual(files[notice], expected)
            for content in (None, expected + b"changed"):
                changed = dict(files)
                del changed["SHA256SUMS"], changed[notice]
                if content is not None:
                    changed[notice] = content
                changed["SHA256SUMS"] = bundle.checksums(changed)
                raw = modified(changed, windows=target.startswith("windows"))
                with self.subTest(target=target, missing=content is None), self.assertRaises(ValueError):
                    bundle.verify_bytes(raw, target)

    def test_wrong_architecture_and_object_type(self):
        for target in bundle.TARGETS:
            for other in bundle.TARGETS:
                if target != other:
                    with self.assertRaises(ValueError):
                        bundle.verify_image(target, image(other))
            obj = bytearray(image(target))
            obj[150 if target.startswith("windows") else 16 if target.startswith("linux") else 12] = 1
            for wrong in (obj, obj[:50], b"plain text" * 60):
                with self.assertRaises(ValueError):
                    bundle.verify_image(target, wrong)

    def test_malformed_members_and_tampering(self):
        for target in ("windows-x86_64", "linux-x86_64"):
            path = self.archive(target)
            files = bundle.verify(path, target)
            first = "bin/" + bundle.binaries(target)[0]
            for options in ({"link": first}, {"mode": first},
                            {"extra": ("../other", b"x")}, {"extra": ("private.log", b"x")},
                            {"extra": ("LICENSE", files["LICENSE"])}):
                with self.subTest(target=target, change=options.keys()), warnings.catch_warnings():
                    warnings.filterwarnings("ignore", message="Duplicate name")
                    raw = modified(files, windows=target.startswith("windows"), **options)
                    with self.assertRaises(ValueError):
                        bundle.verify_bytes(raw, target)
            for key in ("LICENSE", "LICENSE-MIT", "VERSIONS.json", "README.txt", first):
                changed = dict(files)
                changed[key] += b"changed"
                if key != first:
                    changed.pop("SHA256SUMS")
                    changed["SHA256SUMS"] = bundle.checksums(changed)
                with self.subTest(key=key), self.assertRaises(ValueError):
                    bundle.verify_bytes(modified(changed, windows=target.startswith("windows")), target)
            del files[first]
            with self.assertRaises(ValueError):
                bundle.verify_bytes(modified(files, windows=target.startswith("windows")), target)
            with self.assertRaises(ValueError):
                bundle.verify_bytes(path.read_bytes() + gzip.compress(b"unexpected"), target)

    def inputs(self):
        reports = {}
        for target, (system, arch) in {
            "windows-x86_64": ("Windows", "AMD64"), "linux-x86_64": ("Linux", "x86_64"),
            "macos-x86_64": ("Darwin", "x86_64"), "macos-arm64": ("Darwin", "arm64"),
        }.items():
            path = self.archive(target)
            rows = [dict(id="sample", passed=True, negative=True, exit_code=2)]
            encoded = json.dumps(rows, separators=(",", ":")).encode()
            name = bundle.release.SECURE + (".exe" if system == "Windows" else "")
            result = dict(os=system, arch=arch, bundle_target=target, bundle_sha256=bundle.sha(path.read_bytes()),
                          sha256=bundle.sha(image(target) + name.encode()), cases_sha256=bundle.sha(encoded),
                          rows=rows, cases=1, passed=1, negative=1)
            report = path.with_name("cli-cases.json")
            report.write_text(json.dumps(result), encoding="utf8")
            reports[target] = report
        return reports

    @patch.object(bundle.subprocess, "run")
    def test_assemble_only_public_files(self, check_lists):
        self.inputs()
        with redirect_stdout(io.StringIO()):
            bundle.assemble(self.incoming, self.handoff)
        self.assertEqual(check_lists.call_count, 4)
        self.assertTrue(all(call.kwargs["check"] for call in check_lists.call_args_list))
        self.assertEqual(set(bundle.verify_set(self.handoff)), bundle.asset_names())
        with self.assertRaises(ValueError):
            bundle.assemble(self.incoming, self.handoff)
        sums = self.handoff / "SHA256SUMS"
        sums.write_bytes(sums.read_bytes() + b"extra")
        with self.assertRaisesRegex(ValueError, "outer checksums"):
            bundle.verify_set(self.handoff)

    @patch.object(bundle.subprocess, "run")
    def test_incomplete_or_inconsistent_jobs_leave_no_handoff(self, check_lists):
        reports = self.inputs()
        target = "macos-x86_64"
        last = reports[target]
        result = json.loads(last.read_bytes())
        for key, value in [("os", "Linux"), ("arch", "arm64"), ("cases", 0),
                           ("bundle_target", "macos-arm64"), ("sha256", "bad"),
                           ("bundle_sha256", "bad"), ("cases_sha256", "bad")]:
            with self.subTest(key=key), redirect_stdout(io.StringIO()), self.assertRaises(ValueError):
                last.write_text(json.dumps({**result, key: value}), encoding="utf8")
                bundle.assemble(self.incoming, self.handoff)
            self.assertFalse(self.handoff.exists())
        changed = copy.deepcopy(result)
        changed["rows"][0]["exit_code"] = None
        changed["cases_sha256"] = bundle.sha(json.dumps(changed["rows"], separators=(",", ":")).encode())
        last.write_text(json.dumps(changed), encoding="utf8")
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(ValueError, "different CLI outcomes"):
            bundle.assemble(self.incoming, self.handoff)
        self.assertFalse(self.handoff.exists())
        last.parent.rename(self.base / "missing")
        with self.assertRaisesRegex(ValueError, "all four"):
            bundle.assemble(self.incoming, self.handoff)
        self.assertFalse(self.handoff.exists())


if __name__ == "__main__":
    unittest.main()
