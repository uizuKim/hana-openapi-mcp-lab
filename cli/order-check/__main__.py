"""Entry point for Python source and uvx."""

import runpy
import sys
from pathlib import Path


def main():
    # @rule 프로젝트에 포함된 검사기만 불러온다. 입력 파일은 JSON 데이터로만 읽는다.
    source = Path(__file__).resolve().parent / "python"
    sys.path.insert(0, str(source))
    try:
        runpy.run_path(str(source / "trading_openapi_order_check.py"), run_name="__main__")
    finally:
        sys.path.pop(0)


if __name__ == "__main__":
    main()
