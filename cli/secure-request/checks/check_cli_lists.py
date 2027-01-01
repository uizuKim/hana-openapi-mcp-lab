"""Validate the two editable CLI checklists, optionally against a cli_cases.py report."""

import argparse
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
USE = re.compile(
    r"- \[([ xX])\] \*\*\[(UC-\d{2,}) ([^\]]+)\]\(TEST_CASES\.md#([^)]+)\)\*\* \S.*"
)
GROUP = re.compile(r"## (UC-\d{2,}) (.+)")
TEST = re.compile(r"- \[([ xX])\] \*\*([A-Z]\d{2,})\*\* (\S.* → \S.*)")


def put(items, key, value):
    if key in items:
        raise ValueError(f"중복 ID {key}")
    items[key] = value


def check_lists(folder=HERE):
    uses, tests, sections = {}, {}, set()
    for line in (folder / "USE_CASES.md").read_text(encoding="utf-8").splitlines():
        if not line.startswith("- ["):
            continue
        match = USE.fullmatch(line)
        if not match:
            raise ValueError(f"유즈케이스 형식 오류 {line}")
        mark, key, title, anchor = match.groups()
        if anchor != f"{key} {title}".lower().replace(" ", "-"):
            raise ValueError(f"{key}의 테스트케이스 링크를 확인하세요.")
        put(uses, key, (mark != " ", title))
    if not uses:
        raise ValueError("유즈케이스가 없습니다.")

    current = None
    for line in (folder / "TEST_CASES.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            heading = GROUP.fullmatch(line)
            if not heading:
                raise ValueError(f"테스트 그룹 형식 오류 {line}")
            current, title = heading.groups()
            if current in sections or current not in uses or uses[current][1] != title:
                raise ValueError(f"{current}의 중복 여부와 유즈케이스 제목을 확인하세요.")
            sections.add(current)
        elif line.startswith("- ["):
            match = TEST.fullmatch(line)
            if not current or not match:
                raise ValueError(f"테스트케이스 형식 오류 {line}")
            mark, key, detail = match.groups()
            if mark == " " and uses[current][0]:
                raise ValueError(f"{key}가 미확인입니다. {current}의 완료 표시를 해제하세요.")
            put(tests, key, (current, mark != " ", detail))
    missing = uses.keys() - {item[0] for item in tests.values()}
    if missing:
        raise ValueError(f"연결된 테스트가 없는 유즈케이스 {sorted(missing)}")
    return uses, tests


def compare(tests, report):
    # X cases require separate evidence. A CLI run must not mark them complete.
    cli_ids = {key for key in tests if not key.startswith("X")}
    rows = {}
    for row in report["rows"]:
        put(rows, row["id"], row)
    if cli_ids != rows.keys():
        raise ValueError(
            f"체크리스트 누락 {sorted(rows.keys() - cli_ids)}, 실행 누락 {sorted(cli_ids - rows.keys())}"
        )
    for key, row in rows.items():
        _, checked, detail = tests[key]
        if checked and not row["passed"]:
            raise ValueError(f"{key}가 실패했지만 완료로 표시됐습니다.")
        if row["negative"]:
            expected = json.loads(row["expected"])
            error = (expected[0] if isinstance(expected, list) else expected)["error"]
            if f"`{error}`" not in detail.split(" → ", 1)[1]:
                raise ValueError(f"{key}의 예상 오류 코드 불일치 {error}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, nargs="?")
    args = parser.parse_args()
    try:
        uses, tests = check_lists()
        if args.report:
            compare(tests, json.loads(args.report.read_bytes()))
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        parser.error(str(exc))
    extra = sum(key.startswith("X") for key in tests)
    print(f"유즈케이스 {len(uses)}건, CLI {len(tests) - extra}건, 통합 {extra}건 연결 확인")
    if args.report:
        print("CLI 실행 ID와 예상 거부 코드 일치")


if __name__ == "__main__":
    main()
