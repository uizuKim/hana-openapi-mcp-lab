# 정식 배포본 검사

이 문서의 명령은 태그를 받은 직후 `cli/`에서 실행합니다. 검사에는 실계좌나 앱 키가 필요하지 않습니다.

~~~sh
python -B tools/check_public_release.py cli-v1.0.0
python -B tools/test_cli_release.py
python -B tools/test_cli_bundle.py
python -B tools/test_cli_npm.py
python -B tools/test_cli_wheel.py
python -B tools/test_cli_installers.py
python -B secure-request/checks/check_cli_lists.py
~~~

운영체제에 맞춰 아래 인자를 `windows-x86_64`, `linux-x86_64`, `macos-arm64`, `macos-x86_64` 중 하나로 선택하세요. Rust 1.91.1과 C 컴파일러가 필요합니다. 이 검사는 세 도구를 빌드하고 압축을 다시 풀어 실제 실행 파일을 검사합니다. 기존 결과가 있으면 새로운 출력 폴더를 지정하세요.

~~~sh
python -B tools/cli_bundle.py linux-x86_64
~~~

릴리스 원본 10개를 한 폴더에 받고 출처를 확인한 후 다음 명령을 실행하세요. 설치 검사는 Node.js 24, npm, pnpm과 Python의 venv를 사용합니다. 임시 폴더에서 각 관리자로 설치·실행·제거합니다.

~~~sh
python -B tools/cli_installers.py verify cli-v1.0.0 --input 다운로드폴더
python -B tools/check_installers.py cli-v1.0.0 --input 다운로드폴더
~~~

[유즈케이스](USE_CASES.md)와 [테스트케이스](TEST_CASES.md)는 누적 검증 목록입니다. 표시된 모든 항목을 이 태그에서 다시 실행했다는 의미는 아닙니다.

## 검증 기록

[이 버전의 공개 빌드](https://github.com/uizuKim/hana-openapi-mcp-lab/actions/workflows/cli-release.yml?query=branch%3Acli-v1.0.0)에서 태그·커밋, 각 플랫폼의 통과 건수 및 예상 거부 건수와 해시를 확인하세요. 실주문·실체결은 시험하지 않습니다. [배포본 검증 방법](../../README.md#실행-전에-확인하기)
