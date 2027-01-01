"""Freeze this wheel's build date in KST, independent of the install host."""

import json
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py


def build_date():
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    if epoch is None:
        return datetime.now(timezone(timedelta(hours=9))).date().isoformat()
    if not epoch.isascii() or not epoch.isdecimal():
        raise SystemExit("SOURCE_DATE_EPOCH must be a nonnegative integer")
    try:
        seconds = int(epoch.lstrip("0") or "0")
        day = date(1970, 1, 1) + timedelta(days=(seconds + 9 * 3600) // 86400)
    except (ValueError, OverflowError):
        raise SystemExit("SOURCE_DATE_EPOCH is out of range for KST") from None
    # Keep archive timestamps within gzip/ZIP limits, preserving the actual day below.
    if seconds > 0xFFFFFFFF:
        os.environ["SOURCE_DATE_EPOCH"] = str(0xFFFFFFFF)
    return day.isoformat()


BUILD_DATE = build_date()


class BuildPy(build_py):
    def run(self):
        super().run()
        if self.editable_mode:
            return
        name = self.distribution.get_name()
        info = {
            "name": name,
            "version": self.distribution.get_version(),
            "implementation": "Python",
            "build_date": BUILD_DATE,
            "timezone": "Asia/Seoul",
        }
        target = Path(self.build_lib) / name.replace("-", "_") / "build_info.json"
        target.write_bytes((json.dumps(info, separators=(",", ":")) + "\n").encode())


# The project root doubles as the import package. Exclude this script from the wheel.
setup(script_name="setup.py", cmdclass={"build_py": BuildPy})
