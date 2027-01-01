"""Read only the wheel's build information or the source tree's project metadata."""

import json
import re
from pathlib import Path


def info():
    root = Path(__file__).resolve().parents[1]
    try:
        return json.loads((root / "build_info.json").read_bytes())
    except FileNotFoundError:
        # A source checkout has no build date. Never select another installed version.
        text = (root / "pyproject.toml").read_text(encoding="utf8")
        project = text.split("[project]", 1)[1].split("\n[", 1)[0]
        fields = dict(re.findall(r'^(name|version)\s*=\s*"([^"]+)"', project, re.M))
        return {
            "name": fields["name"],
            "version": fields["version"],
            "implementation": "Python",
            "build_date": None,
            "timezone": "Asia/Seoul",
        }


def show_version(args):
    if not args or args[0] not in ("--version", "-V") or args[1:] not in ([], ["--json"]):
        return False
    data = info()
    if len(args) == 2:
        print(json.dumps(data, separators=(",", ":")))
    else:
        date = data["build_date"] or "unknown"
        print(f"{data['name']} {data['version']} (Python, build-date: {date} KST)")
    return True
