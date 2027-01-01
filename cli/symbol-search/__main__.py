"""Run the same trading-openapi-symbol CLI from a source directory or an isolated uv tool."""

import runpy
import sys
from pathlib import Path


def main():
    # @rule 설치한 패키지와 소스 폴더 모두 같은 CLI를 사용한다. 실행 경로는 사용자 입력과 무관하다.
    source = Path(__file__).resolve().parent / "python"
    sys.path.insert(0, str(source))
    try:
        runpy.run_path(str(source / "trading_openapi_symbol.py"), run_name="__main__")
    finally:
        sys.path.pop(0)


if __name__ == "__main__":
    main()
