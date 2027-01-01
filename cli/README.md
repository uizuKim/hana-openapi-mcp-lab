# Trading OpenAPI CLI · cli-v1.0.0

하나증권 트레이딩 Open API용 비공식 도구입니다. [이 태그의 소스](https://github.com/uizuKim/hana-openapi-mcp-lab/tree/cli-v1.0.0/cli)와 [공개 빌드 절차](https://github.com/uizuKim/hana-openapi-mcp-lab/blob/cli-v1.0.0/.github/workflows/cli-release.yml)를 확인할 수 있습니다. 정식 배포 버전만 이 폴더에 보관합니다.

## npm·pnpm·pip로 한 번에 설치

[설치 안내](docs/install.md)에 따라 패키지 하나로 세 명령과 상주 주문 엔진을 설치할 수 있습니다. 묶음 버전은 `1.0.0`입니다. 아래 파일과 SHA256SUMS를 받고 출처를 확인하세요. 설치 후 엔진은 직접 시작합니다.

- npm·pnpm 공용 [tgz](https://github.com/uizuKim/hana-openapi-mcp-lab/releases/download/cli-v1.0.0/trading-openapi-cli-1.0.0.tgz)
- pip용 wheel [Windows x64](https://github.com/uizuKim/hana-openapi-mcp-lab/releases/download/cli-v1.0.0/trading_openapi_cli-1.0.0-py3-none-win_amd64.whl) · [Linux x64](https://github.com/uizuKim/hana-openapi-mcp-lab/releases/download/cli-v1.0.0/trading_openapi_cli-1.0.0-py3-none-manylinux_2_39_x86_64.whl) · [Mac Apple Silicon](https://github.com/uizuKim/hana-openapi-mcp-lab/releases/download/cli-v1.0.0/trading_openapi_cli-1.0.0-py3-none-macosx_15_0_arm64.whl) · [Mac Intel](https://github.com/uizuKim/hana-openapi-mcp-lab/releases/download/cli-v1.0.0/trading_openapi_cli-1.0.0-py3-none-macosx_15_0_x86_64.whl)

## 실행 파일 다운로드

[이 버전의 Releases](https://github.com/uizuKim/hana-openapi-mcp-lab/releases/tag/cli-v1.0.0)에서 운영체제에 맞는 파일 하나와 `SHA256SUMS`를 받으세요. 각 압축 파일에 실행 명령 3개가 들어 있습니다. 빌드와 검토가 끝나기 전에는 다운로드가 열리지 않습니다.

| 운영체제 | 다운로드 |
| --- | --- |
| Windows x64 | [ZIP](https://github.com/uizuKim/hana-openapi-mcp-lab/releases/download/cli-v1.0.0/trading-openapi-cli-windows-x86_64.zip) |
| Linux x64 | [tar.gz](https://github.com/uizuKim/hana-openapi-mcp-lab/releases/download/cli-v1.0.0/trading-openapi-cli-linux-x86_64.tar.gz) |
| Mac Apple Silicon | [tar.gz](https://github.com/uizuKim/hana-openapi-mcp-lab/releases/download/cli-v1.0.0/trading-openapi-cli-macos-arm64.tar.gz) |
| Mac Intel | [tar.gz](https://github.com/uizuKim/hana-openapi-mcp-lab/releases/download/cli-v1.0.0/trading-openapi-cli-macos-x86_64.tar.gz) |

| 명령 | 버전 | 용도 |
| --- | --- | --- |
| [trading-openapi-symbol](symbol-search/) | 0.3.0 | 종목 검색 |
| [trading-openapi-order-check](order-check/) | 0.3.0 | 주문 입력 검사 |
| [trading-openapi-secure](secure-request/) | 0.5.0 | 인증·시세·주문·상주 엔진 |

### 실행 전에 확인하기

1. Windows는 `Get-FileHash -Algorithm SHA256 파일명`, Linux는 `sha256sum 파일명`, Mac은 `shasum -a 256 파일명`으로 계산한 값을 [SHA256SUMS](https://github.com/uizuKim/hana-openapi-mcp-lab/releases/download/cli-v1.0.0/SHA256SUMS)와 대조합니다.
2. [GitHub CLI](https://cli.github.com/)에서 아래 명령의 `파일명`을 다운로드한 압축 파일 경로로 바꿔 빌드 출처를 확인합니다. 저장소·워크플로·태그가 일치해야 합니다. [출처 증명 안내](https://docs.github.com/en/actions/concepts/security/artifact-attestations)
3. 실패하면 실행하지 마세요. 패키지는 [설치 안내](docs/install.md)를 따르세요. ZIP·tar.gz는 새 폴더에 압축을 풀고 `bin` 아래의 세 파일을 함께 보관하세요. [실행 방법](docs/binary-usage.txt)

~~~sh
gh attestation verify 파일명 --repo uizuKim/hana-openapi-mcp-lab --signer-workflow uizuKim/hana-openapi-mcp-lab/.github/workflows/cli-release.yml --source-ref refs/tags/cli-v1.0.0
~~~

이 검사는 파일의 출처와 무결성을 확인합니다. 코드의 안전성을 보증하지 않습니다. Windows 코드 서명과 Apple 개발자 서명·공증은 제공하지 않습니다.

### 설치한 버전 확인

세 명령 모두 `--version` 또는 `-V`로 위 표의 도구별 버전, 구현 언어와 [빌드 기준일(KST)](docs/cli.md#버전과-빌드-기준일)을 표시합니다. `--version --json`으로도 확인할 수 있습니다. 묶음 버전은 `1.0.0`이며, 함께 제공하는 실행 파일은 모두 Rust입니다.

~~~sh
trading-openapi-symbol --version
trading-openapi-order-check -V
trading-openapi-secure --version --json
~~~

## 소스로 직접 확인하기

Python 3.11 이상, Rust 1.91.1과 C 컴파일러가 필요합니다. 깨끗한 체크아웃에서 아래 순서로 실행합니다. 이미 해당 태그를 받았다면 `cli` 폴더부터 시작하세요.

~~~sh
git clone --branch cli-v1.0.0 --depth 1 https://github.com/uizuKim/hana-openapi-mcp-lab.git
cd hana-openapi-mcp-lab/cli
python -B tools/check_public_release.py cli-v1.0.0
cargo build --locked --release --manifest-path secure-request/Cargo.toml
~~~

[설치와 설정](docs/cli.md) · [오프라인 검사](secure-request/checks/CLI_CASES.md) · [사용 사례](secure-request/checks/USE_CASES.md) · [테스트 목록](secure-request/checks/TEST_CASES.md)

- 처음에는 앱 키 없이 `--help`와 미리보기로 동작을 확인하세요. Rust 명령 `trading-openapi-secure engine start`로 [상주 엔진](secure-request/ENGINE.md)을 실행할 수 있습니다. 기본 상태에서는 주문 전송이 차단됩니다. 내 주문 체결은 수신 요청이 있는 동안에만 구독합니다.
- 앱 키는 운영체제의 자격 증명 저장소를 사용합니다. [인증과 외부 통신](secure-request/README.md), [요청 경로](secure-request/routes.json), [종목 원본](symbol-search/sources.json)을 확인하세요. 이슈에 계좌번호·인증값·주문 원문을 올리지 마세요.

## 이용 조건

[Trading OpenAPI CLI Source-Available License 2.0](LICENSE)은 이 `cli/` 폴더의 소프트웨어에 적용됩니다. 상위 저장소의 분석 예제와 적용 범위가 다릅니다.

**상업적 이용과 유·무상 재배포를 금지합니다.** 개인은 본인 명의 계좌에서 자기 자산을 직접 투자·관리해 수익을 얻을 수 있습니다. 그 밖에는 비상업적 연구에 필요한 범위에서만 사용할 수 있습니다. 원본과 수정본의 소스 코드, 실행 파일, 패키지, 문서에 적용됩니다. 기업 내부 업무, 타인 계좌 운용, 분석 결과 판매와 제3자 대상 서비스·API 제공도 금지합니다. 기존 MIT 또는 1.0 라이선스로 제공된 사본에는 당시 허락된 권리가 유지됩니다. [기존 MIT 고지](LICENSE-MIT)

[외부 라이브러리 저작권 및 라이선스](THIRD-PARTY-NOTICES.txt)에서 각 구성 요소의 출처와 원문을 확인할 수 있습니다. 외부 라이브러리에는 각 권리자가 정한 조건이 적용됩니다.

[GitHub 약관 D.4](https://docs.github.com/en/site-policy/github-terms/github-terms-of-service#4-license-grant-to-us)에 따라 GitHub에는 서비스 운영에 필요한 복제·표시 권한이 있으며, GitHub와 계열사는 AI 모델 학습·개선에도 콘텐츠를 사용할 수 있습니다. [D.5](https://docs.github.com/en/site-policy/github-terms/github-terms-of-service#5-license-grant-to-other-users)에 따라 이용자는 GitHub 안에서 공개 저장소를 열람하고 포크할 수 있습니다. 이 권한만으로 외부 재배포가 허용되지는 않습니다.
