# 종목 검색, 주문 검사, 시세 요청 CLI 설치와 실행

[종목 검색](../symbol-search/)으로 시세용 코드와 주문용 코드를 확인하고 [매매 입력값 검사](../order-check/)로 주문 조건을 점검합니다. [보안 요청](../secure-request/)으로는 시세 구독 인수와 요청 본문을 확인합니다. 아래 예제는 앱 키 없이 실행할 수 있습니다. 주문은 전송하지 않습니다.

## 패키지 설치

공개 저장소에서 받은 정식 버전은 `cli/`가 CLI 소스 루트입니다.

CLI 소스 루트에서 필요한 도구만 설치하세요. Python 3.10 이상과 [uv](https://docs.astral.sh/uv/getting-started/installation/) 또는 Rust 1.91 이상과 [Cargo](https://www.rust-lang.org/tools/install), C 컴파일러가 필요합니다. 도구별로 Python과 Rust의 실행 명령이 같으므로 한 가지 구현을 선택하세요.

| 패키지와 실행 명령 | Python | Rust |
| --- | --- | --- |
| [`trading-openapi-symbol` 0.3.0](../symbol-search/) | `uv tool install ./symbol-search` | `cargo install --locked --path ./symbol-search` |
| [`trading-openapi-order-check` 0.3.0](../order-check/) | `uv tool install ./order-check` | `cargo install --locked --path ./order-check` |
| [`trading-openapi-secure` 0.5.0](../secure-request/) | `uv tool install ./secure-request` | `cargo install --locked --path ./secure-request` |

[PowerShell](#powershell)이나 [Bash](#bash)에서 `uvx --from`으로 소스를 실행할 수도 있습니다. [Rust](#rust)의 `trading-openapi-secure engine start`로 [상주 엔진](../secure-request/ENGINE.md)을 시작하세요. 기본 모드는 상태 조회와 미리보기 전용입니다. 실제 요청과 프로그램을 통한 종료에는 프로그램별 권한을 지정합니다.

정식 배포본은 [lab Releases](https://github.com/uizuKim/hana-openapi-mcp-lab/releases)에서 받으세요. [npm·pnpm·pip로 한 번에 설치](install.md)하면 세 Rust 명령과 상주 엔진을 함께 사용할 수 있습니다. 개별 Python·Rust 소스 패키지의 레지스트리 게시와 묶음 wheel의 공개 PyPI 업로드는 차단합니다. pip는 저작권자가 제공한 로컬 wheel 또는 허가한 비공개 경로를 사용하세요. 소스로 설치할 때는 받은 버전의 로컬 경로를 지정하세요.

## 버전과 빌드 기준일

세 명령 모두 `--version`과 `-V`로 도구 이름, 도구별 버전, 구현 언어, 한국 시간 기준 빌드 날짜를 표시합니다. `--version --json`은 같은 정보를 JSON으로 출력합니다.

~~~sh
trading-openapi-symbol --version
trading-openapi-order-check -V
trading-openapi-secure --version --json
~~~

마지막 명령의 출력 예시입니다.

~~~json
{"name":"trading-openapi-secure","version":"0.5.0","implementation":"Rust","build_date":"2027-01-01","timezone":"Asia/Seoul"}
~~~

- `version`은 각 도구의 버전입니다. 묶음 버전은 설치 파일명이나 `cli-vX.Y.Z` 태그에서 확인하세요.
- 자동 빌드는 체크아웃한 커밋 시각을 `SOURCE_DATE_EPOCH`에 지정합니다. Cargo 또는 wheel을 직접 빌드하면 이 값이 있을 때는 지정한 시각을, 없을 때는 빌드 시각을 사용합니다. 날짜는 KST로 계산하며 같은 파일을 다시 설치하거나 실행해도 유지됩니다.
- 빌드하지 않은 Python 소스를 직접 실행하면 기준일은 `unknown`, JSON의 `build_date`는 `null`입니다.

## 기존 버전에서 전환하기

| 이전 명령 | 새 명령 | 유지되는 데이터 |
| --- | --- | --- |
| `hana-symbol` | `trading-openapi-symbol` | 검색 조건과 종목 색인 `~/.hana-symbol/v1.sqlite3` |
| `hana-order-check` | `trading-openapi-order-check` | 엄격 검사, 상품 코드, 출력 형식 |
| `hana-secure` | `trading-openapi-secure` | 프로필, 앱 키, 토큰, 호출 한도, 엔진 통신 경로 |

이전 이름을 자동으로 등록하지 않습니다. 자동화 스크립트와 실행 경로를 새 명령으로 바꾸세요. Windows 실행 파일에는 `.exe`가 붙습니다. 주문 검사기는 보조 프로그램을 `PATH`에서 찾지 않습니다. Rust는 실행 파일이 있는 폴더, Python은 현재 인터프리터의 스크립트 설치 폴더를 사용합니다. 설치 위치가 다르면 `TRADING_OPENAPI_HELPER_DIR`에 두 정식 실행 파일이 들어 있는 신뢰할 수 있는 폴더의 절대 경로를 지정하세요. 현재 작업 폴더, 링크, 타인이 수정할 수 있는 경로는 거부합니다. 보조 프로그램마다 표준 출력을 2 MiB로 제한하고 45초 안에 응답을 마치지 않으면 종료합니다. 셸 별칭은 외부 프로세스에 전달되지 않습니다.

[CLI 라이선스 2.0](../LICENSE)에 따라 **상업적 이용과 유·무상 재배포를 금지합니다.** 개인은 본인 명의 계좌에서 자기 자산을 직접 투자·관리해 수익을 얻을 수 있습니다. 그 밖에는 비상업적 연구에 필요한 범위에서만 사용할 수 있습니다. 원본과 수정본의 소스 코드, 실행 파일, 패키지, 문서 모두에 적용됩니다. 기존 MIT 또는 1.0 라이선스로 제공된 사본에는 당시 허락된 권리가 유지됩니다. [기존 MIT 고지](../LICENSE-MIT)

설치 경로는 PowerShell에서 `Get-Command trading-openapi-symbol -All`, Bash와 Zsh에서 `type -a trading-openapi-symbol`로 확인합니다. 아래 명령은 계좌에 접속하지 않습니다.

~~~sh
trading-openapi-symbol config show --json
trading-openapi-order-check describe --url /v1/domestic/stocks/orders/create
trading-openapi-secure stream --channel domestic.stocks.trades.krx --symbols 005930 --dry-run
~~~

## 터미널 별칭

정식 명령을 설치한 뒤 CLI 소스 루트에서 사용하는 셸의 스크립트를 한 번 불러오세요. 현재 셸에만 적용되며 프로필 파일이나 기존 명령은 바꾸지 않습니다. 이미 사용 중인 별칭과 설치되지 않은 도구는 건너뜁니다.

| 용도 | 선택할 수 있는 별칭 | 정식 명령 |
| --- | --- | --- |
| 종목 검색 | `t-symbol` | `trading-openapi-symbol` |
| 주문 검사 | `t-check` | `trading-openapi-order-check` |
| 보안 요청과 상주 엔진 | `t-secure` | `trading-openapi-secure` |

[PowerShell](../tools/cli-aliases.ps1)에서는 앞의 점과 공백을 포함해 실행합니다.

~~~powershell
. ./tools/cli-aliases.ps1
~~~

[Bash와 Zsh](../tools/cli-aliases.sh)에서는 다음 명령을 사용합니다.

~~~sh
source ./tools/cli-aliases.sh
~~~

~~~sh
t-symbol config show --json
t-check describe --url /v1/domestic/stocks/orders/create
t-secure stream --list
~~~

## 터미널 환경설정

자주 쓰는 조건은 각 도구의 `config`에 저장하세요. `/config`로도 같은 화면을 열 수 있습니다. 예를 들어 해외주식을 주로 조회한다면 `trading-openapi-symbol config`에서 자산군을 ‘해외주식’, 시장을 ‘NS 나스닥’으로 고릅니다. 이후 `trading-openapi-symbol search 애플`은 그 조건으로 검색합니다.

| 작업 | 키 |
| --- | --- |
| 항목 이동, 값 변경 | `↑` `↓`로 이동하고 `←` `→`로 값을 바꿉니다. |
| 후보 목록 확인 | `Enter`를 누르고 위아래로 이동한 뒤 `Enter`로 적용합니다. |
| 탭 전환 | 탭이 여러 개일 때 `Tab`을 누릅니다. |
| 변경 전후 비교, 저장 | `S`를 누르면 바꾼 항목만 보입니다. `Enter`로 저장합니다. |
| 기본값 복원 | `R`을 누르고 바뀐 값을 확인한 뒤 `S`와 `Enter`로 저장합니다. |
| 취소 | 목록과 저장 확인 화면에서는 `Esc`로 돌아갑니다. 첫 화면에서는 저장하지 않고 닫습니다. |

명령에 직접 지정한 옵션이 저장한 값보다 우선합니다. 저장한 조건을 한 번만 모두 무시하려면 `trading-openapi-symbol --no-config search 애플`처럼 명령 앞에 `--no-config`를 붙이세요. `config show`는 현재 설정을 읽고, `config show --json`은 자동화에 쓸 JSON을 출력합니다. 터미널이 없는 환경에서 편집을 시도하면 `terminal_required`로 종료합니다.

| 도구 | 실행 예 | 설정 파일 |
| --- | --- | --- |
| 종목 검색 | `trading-openapi-symbol config` | `~/.hana-cli/hana-symbol.json` |
| 매매 입력값 검사 | `trading-openapi-order-check config` | `~/.hana-cli/hana-order-check.json` |
| 보안 요청 | `trading-openapi-secure --profile main config` | `~/.hana-cli/hana-secure.main.json` |

같은 사용자 계정에서 Python과 Rust가 파일을 함께 읽습니다. 보안 요청은 프로필을 생략하면 `default`를 씁니다. [앱 키 등록과 교체](../secure-request/README.md#터미널-환경설정)는 운영체제 보관함에서 따로 처리합니다. 일반 설정을 초기화해도 앱 키와 토큰은 유지됩니다.

다른 창에서 먼저 저장했다면 `settings_changed`가 나옵니다. 화면을 다시 열고 최신 값을 확인하세요. `invalid_settings`가 나오면 위 표의 파일을 다른 이름으로 옮긴 뒤 다시 설정할 수 있습니다.

Windows와 Linux 터미널에서 도구별 설정 저장과 취소, Python과 Rust 간 설정 공유를 확인했습니다. CLI 소스 루트에서 `python -B tools/check_settings.py --python-only`를 실행해 [설정 검증](../tools/check_settings.py)을 재현할 수 있습니다. 세 도구의 Rust 릴리스 빌드가 있으면 `--python-only`를 빼세요. 검증 코드는 임시 폴더를 사용하며 계좌에 접속하지 않습니다.

## PowerShell

CLI 소스 루트에서 PowerShell 7을 열고 `uvx --version`을 확인하세요. Windows에 uv가 없다면 `winget install --id=astral-sh.uv -e`로 설치한 뒤 터미널을 다시 여세요.

~~~powershell
$symbolSrc = './symbol-search'
$orderSrc = './order-check'
$secureSrc = './secure-request'

uvx --from $symbolSrc trading-openapi-symbol config show --json
uvx --from $symbolSrc trading-openapi-symbol search 삼성전쟈 --asset kr-stock
uvx --from $symbolSrc trading-openapi-symbol preview --asset kr-stock
~~~

입력할 때마다 종목이 최대 네 개까지 표시됩니다. Enter나 Esc로 미리보기를 닫고 `uvx --from $symbolSrc trading-openapi-symbol config`로 검색 조건을 바꿀 수 있습니다. `--body -`는 표준 입력으로 JSON을 받습니다.

~~~powershell
uvx --from $orderSrc trading-openapi-order-check config show --json
uvx --from $secureSrc trading-openapi-secure --profile main config show --json
uvx --from $orderSrc trading-openapi-order-check describe --url /v1/domestic/stocks/orders/create
'{"symbol":"KR7005930003","side":"BUY","order_type":"LIMIT","quantity":2,"price":70000,"exchange":"KRX"}' | uvx --from $orderSrc trading-openapi-order-check check --url /v1/domestic/stocks/orders/create --body - --strict --json
uvx --from $secureSrc trading-openapi-secure stream --channel domestic.stocks.trades.krx --symbols 005930 --dry-run
'{"symbol":"005930","exchange":"KRX"}' | uvx --from $secureSrc trading-openapi-secure request --url /v1/domestic/stocks/quotes/full --body - --dry-run
~~~

## Bash

CLI 소스 루트에서 `uvx --version`을 확인하고 같은 셸에서 실행하세요.

~~~bash
symbol_src='./symbol-search'
order_src='./order-check'
secure_src='./secure-request'

uvx --from "$symbol_src" trading-openapi-symbol config show --json
uvx --from "$symbol_src" trading-openapi-symbol search 삼성전쟈 --asset kr-stock
uvx --from "$symbol_src" trading-openapi-symbol preview --asset kr-stock
~~~

미리보기를 닫은 뒤 같은 셸에서 주문 조건과 시세 요청을 점검할 수 있습니다. 검색 조건은 `uvx --from "$symbol_src" trading-openapi-symbol config`로 바꿉니다.

~~~bash
uvx --from "$order_src" trading-openapi-order-check config show --json
uvx --from "$secure_src" trading-openapi-secure --profile main config show --json
uvx --from "$order_src" trading-openapi-order-check describe --url /v1/domestic/stocks/orders/create
printf '%s\n' '{"symbol":"KR7005930003","side":"BUY","order_type":"LIMIT","quantity":2,"price":70000,"exchange":"KRX"}' | uvx --from "$order_src" trading-openapi-order-check check --url /v1/domestic/stocks/orders/create --body - --strict --json
uvx --from "$secure_src" trading-openapi-secure stream --channel domestic.stocks.trades.krx --symbols 005930 --dry-run
printf '%s\n' '{"symbol":"005930","exchange":"KRX"}' | uvx --from "$secure_src" trading-openapi-secure request --url /v1/domestic/stocks/quotes/full --body - --dry-run
~~~

삼성전자 시세를 조회할 때는 종목 검색 결과의 단축코드(`quote_symbol`)를 쓰고, 국내주식 현금 주문에는 표준종목코드(`order_symbol`)를 씁니다. 두 셸 모두 주문 검사 결과에 `status="pass"`와 `sent=false`가 나옵니다. [일괄 검사 예제](../order-check/README.md#네-가지-주문을-한-번에-검사하기)에서는 원주문 잔량까지 대조합니다.

시세 구독은 `count=1`, REST 요청은 `product="010"`과 `signed=true`가 나옵니다. `--dry-run`의 `signed`는 실제 요청을 전송할 때 서명이 적용된다는 뜻입니다. 인증과 시세 수신은 [상품별 앱 키를 등록](../secure-request/README.md#계좌별-앱-키-선택)한 뒤 확인하세요.

## Rust

CLI 소스 루트에서 [Cargo](https://doc.rust-lang.org/cargo/commands/cargo-install.html)로 필요한 CLI를 설치하세요. PowerShell과 Bash에서 같은 명령을 사용합니다.

~~~sh
cargo install --locked --path ./symbol-search
cargo install --locked --path ./order-check
cargo install --locked --path ./secure-request
~~~

~~~sh
trading-openapi-symbol config show --json
trading-openapi-order-check config show --json
trading-openapi-secure --profile main config show --json
trading-openapi-symbol search 삼성전쟈 --asset kr-stock
trading-openapi-symbol preview --asset kr-stock
trading-openapi-symbol status
trading-openapi-order-check describe --url /v1/domestic/stocks/orders/create
trading-openapi-secure stream --channel domestic.stocks.trades.krx --symbols 005930 --dry-run
~~~

설치 후 명령을 찾을 수 없다면 Cargo 설치 경로의 `bin` 폴더가 `PATH`에 있는지 확인하세요. 기본 경로는 PowerShell에서 `$HOME\.cargo\bin`, Bash에서 `$HOME/.cargo/bin`입니다.

## 로컬 소스

CLI 소스 루트에서 다음 명령으로 Python과 Rust의 결과를 비교할 수 있습니다. 설정을 열 때는 `python symbol-search config`, `python order-check config`, `python secure-request --profile main config` 중 하나를 실행하세요. Rust는 `--` 뒤에 `config`를 넣습니다.

~~~sh
python symbol-search search 애플 --market NS --json
python order-check check --url /v1/domestic/stocks/orders/create --body order-check/example.json --strict --json
python secure-request stream --channel overseas.stocks.trades --symbols NSAAPL --dry-run
~~~

~~~sh
cargo run --release --locked --manifest-path symbol-search/Cargo.toml -- search 애플 --market NS --json
cargo run --release --locked --manifest-path order-check/Cargo.toml -- check --url /v1/domestic/stocks/orders/create --body order-check/example.json --strict --json
cargo run --release --locked --manifest-path secure-request/Cargo.toml -- stream --channel overseas.stocks.trades --symbols NSAAPL --dry-run
~~~

`AAPL`은 나스닥 상장 애플의 티커입니다. 시세 조회용 시장 코드 `NS`와 티커를 합친 `NSAAPL`이 웹소켓 구독 키입니다. 검색 결과의 `stream_key`로 확인할 수 있습니다.

## 재실행과 마스터 갱신

- **CLI 소스**는 현재 작업 폴더의 버전을 사용합니다. `uvx --from`으로 실행하면 도구별로 독립된 Python 환경을 만듭니다.
- **종목 마스터**는 같은 사용자 계정의 기본 캐시를 공유합니다. 최초에 35개를 받고, 마지막 확인부터 24시간이 지난 뒤 첫 검색이나 `update`에서 바뀐 파일만 내려받습니다. `status`는 마지막 확인 시각과 다음 확인 시각을 읽습니다.
- **오프라인 검색**을 하려면 한 번 온라인으로 검색한 뒤 아래 명령을 실행하세요. 앞의 `--offline`은 uv의 네트워크 접근을 막고, 뒤의 `--offline`은 종목 마스터 갱신을 건너뜁니다.

~~~sh
uvx --offline --from ./symbol-search trading-openapi-symbol search 005930 --exact --offline
~~~

[마스터 갱신 기준](../symbol-search/README.md#마스터-갱신) · [앱 키와 토큰 관리](../secure-request/) · [CLI 목록](../README.md) · [20개 활용 사례](https://github.com/uizuKim/hana-openapi-mcp-lab#모듈-목록)
