"""Compare the two MCP implementations on missing, null, empty and mistyped inputs."""

import importlib.util
import json
import os
from argparse import ArgumentParser
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MISSING = object()


def fields(value, path=()):
    # @rule 배열은 첫 행을 대표로 사용하고 동일한 필드를 여러 번 바꾸지 않는다.
    if isinstance(value, dict):
        for key, child in value.items():
            yield (*path, key)
            yield from fields(child, (*path, key))
    elif isinstance(value, list) and value:
        yield from fields(value[0], (*path, 0))


def cases(sample, tool):
    for field in fields(sample):
        for replacement, kind in [(None, "null"), (MISSING, "missing"), ("", "empty")]:
            changed = deepcopy(sample)
            target = changed
            for key in field[:-1]:
                target = target[key]
            if replacement is MISSING:
                del target[field[-1]]
            else:
                target[field[-1]] = replacement
            yield ".".join(map(str, field)) + " " + kind, {"data": changed}
    for name in tool["inputSchema"]["properties"]:
        for value in [None, -1, False, 0, [], {}]:
            yield f"{name}={value!r}", {name: value}


def check(folder):
    spec = importlib.util.spec_from_file_location(
        "harness", folder / "bench/compare.py"
    )
    harness = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(harness)
    sample = json.loads((folder / "sample.json").read_text("utf-8"))
    count = 0
    failures = []
    with ExitStack() as stack:
        python, rust = (
            stack.enter_context(harness.client(lang)) for lang in ("python", "rust")
        )
        for label, args in cases(sample, harness.SPEC):
            count += 1
            if python.call(args) != rust.call(args):
                failures.append((folder.name, label))
    print(folder.name, count, "inputs,", len(failures), "differences", flush=True)
    return count, failures


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("numbers", type=int, nargs="*")
    opts = parser.parse_args()
    if not __debug__:
        parser.error("Run without -O.")
    for key in list(os.environ):
        if key.upper().startswith("HANA_"):
            del os.environ[key]
    os.environ["CARGO_TARGET_DIR"] = str(
        Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target")).resolve()
    )
    folders = {int(p.name[:2]): p for p in ROOT.glob("[0-9][0-9]-*")}
    selection = sorted(set(opts.numbers or range(1, 21)))
    if not set(selection) <= folders.keys():
        parser.error("Missing module")
    total = 0
    errors = []
    for n in selection:
        count, failures = check(folders[n])
        total += count
        errors.extend(failures)
    print(total, "input comparisons,", len(errors), "differences")
    for folder, label in errors:
        print(folder, label)
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
