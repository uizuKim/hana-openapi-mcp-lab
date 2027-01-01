# Trading OpenAPI CLI 한 번에 설치하기

[공식 Releases](https://github.com/uizuKim/hana-openapi-mcp-lab/releases)에서 설치할 버전의 파일을 받으세요. 아래 명령은 `cli-v1.0.0` 기준입니다. 다른 버전을 설치할 때는 파일명의 `1.0.0`을 해당 버전으로 바꾸세요. 태그 `cli-vX.Y.Z`의 설치 버전은 `X.Y.Z`입니다.

npm·pnpm·pip 중 **한 가지**를 선택하세요. 세 방식 모두 종목 검색, 주문 검사, 보안 요청용 Rust 실행 파일을 함께 설치합니다. 상주 주문 엔진은 보안 요청 명령에 포함됩니다. 설치만으로 엔진이 시작되거나 주문이 전송되지는 않습니다.

[CLI 라이선스 2.0](../LICENSE)에 따라 **상업적 이용과 유·무상 재배포를 금지합니다.** 개인은 본인 명의 계좌에서 자기 자산을 직접 투자·관리해 수익을 얻을 수 있습니다. 그 밖에는 비상업적 연구에 필요한 범위에서만 사용할 수 있습니다. 원본과 수정본의 소스 코드, 실행 파일, 패키지, 문서 모두에 적용됩니다. 기존 MIT 또는 1.0 라이선스로 제공된 사본에는 당시 허락된 권리가 유지됩니다.

## 1. 환경과 파일 확인

- 기존 설치가 있다면 Windows에서 `Get-Command trading-openapi-* -All`, Linux·macOS에서 `type -a trading-openapi-{symbol,order-check,secure}`로 명령 위치를 확인하세요. 다른 패키지 관리자나 수동 설치본 위에 덮어쓰지 마세요.
- npm·pnpm은 Node.js 22.15 이상이 필요하며 24를 권장합니다. 검증 기준은 npm 12.2.3과 pnpm 11.25.0입니다. 두 관리자 모두 같은 `.tgz`에서 운영체제에 맞는 실행 파일을 선택합니다.
- pip는 Python 3 가상환경을 권장합니다. 운영체제와 CPU에 맞는 `.whl` 하나만 받으세요.

| 지원 환경 | npm·pnpm 공통 | pip |
| --- | --- | --- |
| Windows x64 | `trading-openapi-cli-1.0.0.tgz` | `trading_openapi_cli-1.0.0-py3-none-win_amd64.whl` |
| Linux x64, glibc 2.39 이상 | 동일 | `trading_openapi_cli-1.0.0-py3-none-manylinux_2_39_x86_64.whl` |
| macOS 15 이상, Apple Silicon | 동일 | `trading_openapi_cli-1.0.0-py3-none-macosx_15_0_arm64.whl` |
| macOS 15 이상, Intel | 동일 | `trading_openapi_cli-1.0.0-py3-none-macosx_15_0_x86_64.whl` |

같은 태그의 `SHA256SUMS`도 받으세요. [배포본 검증 안내](../README.md)에 따라 **설치할 파일**의 SHA-256과 빌드 출처를 확인하세요. 태그·파일명·해시가 다르거나 출처 확인에 실패하면 설치하지 마세요.

### 외부 라이브러리 고지 위치

모든 설치 파일에 [THIRD-PARTY-NOTICES.txt](../THIRD-PARTY-NOTICES.txt)가 들어 있습니다. 라이브러리 이름을 검색한 뒤 대괄호 안 번호로 원문을 찾으세요.

| 파일 | 고지 위치 |
| --- | --- |
| 운영체제별 ZIP·tar.gz | 압축 최상위 폴더 |
| npm·pnpm 공용 tgz | `package/` 아래. 설치 후에는 패키지의 `package.json` 옆 |
| pip wheel | `*.dist-info/licenses/` 아래. 설치 후에는 `python -m pip show -f trading-openapi-cli`로 위치 확인 |
| 개별 Python 소스 배포본·Rust crate | 압축을 푼 패키지 최상위 폴더 |

## 2. 내려받은 파일로 설치

파일을 압축 해제하지 말고 다운로드한 폴더에서 선택한 명령만 실행하세요.

### npm

~~~sh
npm install -g --ignore-scripts ./trading-openapi-cli-1.0.0.tgz
~~~

### pnpm

~~~sh
pnpm add -g --config.package-import-method=copy --ignore-scripts ./trading-openapi-cli-1.0.0.tgz
~~~

주문 검사기는 하드링크로 공유된 보조 실행 파일을 거부합니다. 설치와 업데이트 모두 `copy` 옵션을 유지하세요.

### pip

Windows PowerShell에서 가상환경을 만들고 활성화합니다.

~~~powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
~~~

Linux·macOS에서는 다음 명령을 사용합니다.

~~~sh
python3 -m venv .venv
. .venv/bin/activate
~~~

가상환경에서 아래 Windows 예시의 파일명을 위 표에서 고른 실제 파일명으로 바꿔 실행하세요. 새 터미널에서는 같은 환경을 다시 활성화하세요.

~~~sh
python -m pip install --no-index --no-deps ./trading_openapi_cli-1.0.0-py3-none-win_amd64.whl
~~~

## 3. 명령과 엔진 확인

앱 키 없이 세 명령의 버전과 [빌드 기준일(KST)](cli.md#버전과-빌드-기준일)을 확인하세요. 모두 `--version`, `-V`, `--version --json`을 지원합니다.

~~~sh
trading-openapi-symbol --version
trading-openapi-order-check -V
trading-openapi-secure --version --json
~~~

묶음 설치 시 구현 언어는 모두 `Rust`입니다. 버전은 도구별로 다를 수 있습니다. 같은 실행 파일의 빌드 기준일은 npm·pnpm·pip에서 모두 같습니다.

첫 번째 터미널에서 도움말을 확인하고 엔진을 시작합니다.

~~~sh
trading-openapi-symbol --help
trading-openapi-order-check --help
trading-openapi-secure --help
trading-openapi-secure --profile main engine start
~~~

두 번째 터미널에서도 pip 사용 시 가상환경을 활성화하고 같은 사용자와 프로필로 상태를 확인합니다.

~~~sh
trading-openapi-secure --profile main engine status
~~~

기본값은 주문 차단(`orders_enabled=false`), 체결 구독 0건입니다. 첫 번째 터미널에서 **Ctrl+C**로 종료합니다. [설정과 사용법](cli.md) · [상주 엔진과 체결 수신](../secure-request/ENGINE.md)

## 4. 레지스트리 등록 후 이름으로 설치

**공개 PyPI 업로드는 차단합니다.** 개별 Python 패키지와 묶음 wheel 4개에는 모두 `Private :: Do Not Upload` 분류자가 있습니다. pip는 저작권자가 제공한 [로컬 wheel](#pip) 또는 허가한 비공개 경로를 사용하세요.

npm과 pnpm은 같은 npm 패키지를 사용합니다. 아래 명령은 향후 npm 등록에 대비한 예시입니다. 약관과 라이선스의 양립 여부를 확인하고 별도 게시 승인을 받은 뒤, 공식 Releases에서 해당 이름과 버전의 등록을 확인한 경우에만 사용하세요.

~~~sh
npm install -g --ignore-scripts trading-openapi-cli@1.0.0
~~~

~~~sh
pnpm add -g --config.package-import-method=copy --ignore-scripts trading-openapi-cli@1.0.0
~~~

## 5. 업데이트와 제거

업데이트 전 엔진을 종료하고 새 버전의 설치 파일을 검증하세요. 기존 설치에 사용한 관리자로 새 버전을 설치한 뒤 세 명령과 엔진 상태를 다시 확인하세요. pip는 기존 가상환경에서 실행합니다.

관리자를 바꾸거나 삭제할 때도 엔진을 먼저 종료합니다. 기존 관리자에 해당하는 명령 한 개만 실행하세요.

| 관리자 | 제거 명령 |
| --- | --- |
| npm | `npm uninstall -g trading-openapi-cli` |
| pnpm | `pnpm remove -g trading-openapi-cli` |
| pip | `python -m pip uninstall trading-openapi-cli` |

제거 후 이전 설치 경로에 같은 명령이 남아 있는지 다시 확인하세요.
