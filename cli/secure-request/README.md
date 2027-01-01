# trading-openapi-secure · 하나증권 REST 요청과 웹소켓 시세 구독

`request`는 국내외 주식·파생상품을 한 번에 조회하고, [`stream`](#실시간-시세-구독)은 웹소켓으로 체결과 호가를 받습니다. CLI가 요청 URL이나 구독 채널에 맞는 앱 키를 고르고 토큰을 관리합니다. AI 앱에 인증 정보와 주문 권한을 넘기지 않도록 [01~20번 분석 모듈](https://github.com/uizuKim/hana-openapi-mcp-lab#모듈-목록)과 분리했습니다.

[Python 실행](python/README.md) · [Rust 빌드와 실행](rust/README.md) · [단건 예시](example.json) · [주식 두 종목](bulk.example.json) · [주식·파생 혼합](mixed.example.json) · [실행 결과](#실행-결과) · [성능 비교](#성능-비교)

**[Rust 상주 주문 엔진과 내 계좌 체결 알림](ENGINE.md)** · 이 소스에서 빌드한 `trading-openapi-secure` 하나로 실행합니다. `engine start`의 기본 모드는 상태 조회와 미리보기만 허용합니다. 실제 요청과 종료에는 `--grants-stdin`으로 프로그램별 권한을 부여하고 `--auth-stdin`으로 인증합니다. 체결 수신이 필요할 때만 `fills`를 실행합니다. 주문 상태와 체결 이력은 저장하지 않습니다.

[유즈케이스 체크리스트](checks/USE_CASES.md) · [테스트케이스 체크리스트](checks/TEST_CASES.md) · [오프라인 검사 방법과 검증 기록](checks/CLI_CASES.md)

## 패키지 설치

0.5.0부터 패키지와 실행 명령은 `trading-openapi-secure`입니다. 이 폴더에서 한 가지 구현을 골라 설치하세요. 상주 엔진과 내 계좌 체결 수신에는 Rust가 필요합니다.

| Python | Rust |
| --- | --- |
| `uv tool install .` | `cargo install --locked --path .` |

`hana-secure`를 쓰던 스크립트는 실행 명령을 바꾸세요. 이전 이름의 별칭은 설치하지 않습니다. 터미널에서는 [`t-secure` 별칭](../docs/cli.md#터미널-별칭)을 선택해 쓸 수 있습니다.

같은 사용자 계정과 프로필이면 설정, 앱 키, 토큰, 호출 한도와 엔진 연결 경로를 그대로 사용합니다. `config show --json`은 새 이름을 표시하며 디스크의 설정 파일명과 내부 식별자는 유지합니다. [패키지 설치와 버전 전환](../docs/cli.md#패키지-설치)

## 이용 조건

**상업적 이용과 유·무상 재배포를 금지합니다.** 개인은 본인 명의 계좌에서 자기 자산을 직접 투자·관리해 수익을 얻을 수 있습니다. 그 밖에는 비상업적 연구에 필요한 범위에서만 사용할 수 있습니다.

[CLI 라이선스 2.0](LICENSE)은 원본과 수정본의 소스 코드, 실행 파일, 패키지, 문서에 적용됩니다. 기존 `hana-secure` 등 [MIT](LICENSE-MIT) 또는 1.0 라이선스로 제공된 사본에는 당시 허락된 권리가 유지됩니다.

## 설치 확인

다음 명령은 앱 키 없이 설정과 삼성전자 KRX 체결 구독 인수를 점검합니다.

~~~sh
trading-openapi-secure config show --json
trading-openapi-secure stream --channel domestic.stocks.trades.krx --symbols 005930 --dry-run
~~~

## 터미널 환경설정

<details>
<summary>비동기 요청을 선택한 화면</summary>

~~~text
trading-openapi-secure  ·  보안 요청 환경설정  ·  main
[REST 요청]    실시간 시세    앱 키·토큰    변경 1건
─────────────────────────────────────────────────────────────────────────────
› 요청 처리                                                         * 비동기
  동시 처리 수                                                             4
  응답 형식                                                             JSON
  서명 범위                                                        전체 요청

─────────────────────────────────────────────────────────────────────────────
동기는 순서대로 처리합니다. 비동기 요청도 앱 키별 초당 10건을 지킵니다.
↑↓ 이동  ←→ 변경  Enter 선택  Tab 탭  S 저장  R 기본값  Esc 취소
~~~

</details>

`trading-openapi-secure --profile main config`를 실행하세요. Python 소스를 받았다면 이 폴더에서 `python . --profile main config`를 실행하면 됩니다. `Tab`으로 다음 탭을 열고 `Enter`로 후보를 확인하세요.

| 탭 | 설정할 수 있는 항목 | 적용 범위 |
| --- | --- | --- |
| REST 요청 | 동기·비동기, 동시 처리 수, JSON·JSON Lines, 서명 범위 | `request`의 기본값입니다. 동시 처리 수는 비동기 요청에만 적용합니다. |
| 실시간 시세 | 자동 재접속, 수신 시간, 수신 건수 | `stream`에 적용합니다. 시간과 건수를 함께 정하면 먼저 도달한 조건에서 종료합니다. |
| 앱 키·토큰 | 상품별 앱 키 등록·교체, 토큰 상태와 만료 시각 확인 | 상품을 선택한 뒤에만 운영체제 보관함을 읽습니다. 토큰을 발급하거나 주문을 보내지 않습니다. |

일반 설정은 `S`로 변경 내역을 확인한 뒤 `Enter`로 저장합니다. `main` 프로필의 설정은 `~/.hana-cli/hana-secure.main.json`에 기록합니다. 계좌번호, 인증 정보, 주문 승인 여부는 기록하지 않습니다. 주문 전송에는 여전히 `--allow-order`와 터미널 확인이 필요합니다.

**앱 키 등록과 교체는 별도로 확정합니다.** 상품을 선택하고 App Key와 App Secret을 입력한 뒤 프로필과 상품 코드를 확인하세요. `Y`를 누르면 즉시 보관함에 반영합니다. 일반 설정 화면에서 `Esc`를 눌러도 등록한 앱 키는 유지됩니다. 다른 키로 교체하면 이전 키의 캐시 토큰을 삭제합니다.

`trading-openapi-secure --profile main config show --json`으로 일반 설정만 조회할 수 있습니다. 이번 요청에만 동기를 적용하려면 `request`에 `--mode sync`를 붙이세요. [전체 조작법과 설정 우선순위](../docs/cli.md#터미널-환경설정)

## 먼저 입력 확인하기

주문 유형에 따른 가격 입력, 호가 단위, 정정·취소 잔량은 필요할 때 [매매 입력값 검사](../order-check/)로 확인할 수 있습니다. 별도로 실행하는 로컬 검사이며 상주 엔진이 자동으로 호출하지 않습니다.

`secure-request` 폴더에서 `--dry-run`으로 입력부터 점검하세요. 각 요청에 어떤 상품 코드를 쓸지, 서명을 적용할지 확인할 수 있습니다. 이 단계에서는 자격 증명 저장소를 열거나 토큰을 발급하지 않습니다.

**Python 3.10 이상**

~~~sh
python . request --url /v1/domestic/stocks/quotes/full --body example.json --dry-run
python . request --batch mixed.example.json --mode async --jobs 4 --dry-run
~~~

**Rust 1.91 이상**

~~~sh
cargo run --release --locked --manifest-path Cargo.toml -- request --url /v1/domestic/stocks/quotes/full --body example.json --dry-run
cargo run --release --locked --manifest-path Cargo.toml -- request --batch mixed.example.json --mode async --jobs 4 --dry-run
~~~

단건 요청을 점검한 결과입니다. `body_bytes`는 파일 끝의 줄바꿈까지 포함한 요청 본문의 바이트 수입니다.

~~~json
{"index":0,"id":0,"product":"010","ok":true,"dry_run":true,"method":"POST","path":"/v1/domestic/stocks/quotes/full","order":false,"signed":true,"body_bytes":37,"fields":["exchange","symbol"]}
~~~

## 계좌별 앱 키 선택

`--profile main`은 함께 쓸 계좌를 한 프로필로 묶는 옵션입니다. 한 프로필에는 상품별로 앱 키와 시크릿을 한 쌍씩 등록할 수 있습니다. 같은 유형의 계좌를 여러 개 쓴다면 `main`과 `sub`처럼 프로필을 나누세요.

프로필 이름은 영문 소문자나 숫자로 시작합니다. 하이픈과 밑줄을 포함해 최대 48자까지 쓸 수 있으며 이름을 생략하면 `default`를 사용합니다.

| 계좌 유형 | 상품 코드 | CLI가 선택하는 경로 | 조회 | 주문·정정·취소 |
| --- | --- | --- | ---: | ---: |
| 종합매매 | `010` | 국내·해외주식, 국내 업종지수와 국내외 시장 지표 | 105 | 13 |
| 국내파생 | `210` | `/v1/domestic/derivatives/` | 23 | 6 |
| 해외파생 | `220` | `/v1/overseas/derivatives/` | 16 | 3 |
| 직접 지정 | 세 코드 중 하나 | `/v1/accounts/transactions/list` | 1 | 0 |

[하나증권 계좌 유형 안내](https://developers.hanaw.com/guides/apply)에 따르면 모든 계좌 유형에서 조회성 API와 잔고 관리 API를 사용할 수 있습니다. 위 표는 CLI가 요청 경로에 따라 어느 계좌의 앱 키를 선택하는지 정리한 것입니다. 앱 키를 등록하기 전에 발급 내역에서 계좌 유형을 확인하세요.

- 국내주식과 해외주식은 `010`의 액세스 토큰과 초당 10회 한도를 공유합니다. 국내파생과 해외파생은 앱 키가 다르므로 토큰을 따로 갱신하고 호출량도 키별로 집계합니다.
- [계좌 거래내역](https://developers.hanaw.com/apis/accounts/list-transactions)은 토큰에 연결된 계좌를 조회합니다. 단건은 `--product 210`처럼 지정하세요. 일괄 조회는 해당 항목에 `"product":"210"`을 넣습니다. 상품 코드는 앞자리 0을 보존할 수 있도록 문자열로 지정하세요. `product`는 CLI가 계좌를 선택할 때만 쓰고 요청 본문에는 넣지 않습니다.
- URL과 상품 코드가 맞지 않으면 전송 전에 `product_mismatch`로 중단합니다. 다른 상품의 키로 재시도하지 않습니다. 여러 상품을 한 배열에 담을 때는 명령 전체에 적용되는 `--product`를 생략하세요.

## 인증과 토큰 관리

사용하는 상품만 터미널에서 등록하세요. App Key와 App Secret은 입력해도 화면에 표시되지 않습니다. 한 프로필에서 같은 앱 키를 두 상품에 중복 등록할 수 없습니다.

~~~sh
python python/trading_openapi_secure.py --profile main configure --product 010
python python/trading_openapi_secure.py --profile main configure --product 210
python python/trading_openapi_secure.py --profile main configure --product 220
python python/trading_openapi_secure.py --profile main status
~~~

| 명령 | 동작 | 외부 호출 |
| --- | --- | --- |
| `configure --product 010` | 해당 상품의 자격 증명 등록. 교체할 때만 `--replace` 사용 | 없음 |
| `status` | 세 상품의 등록 여부, 토큰 상태, 만료 일시와 남은 초 확인 | 없음 |
| `status --product 210` | 국내파생 계좌만 확인 | 없음 |
| `token --product 210` | 유효한 토큰 재사용. 토큰이 없거나 만료까지 10분 이하이면 발급 | 필요할 때 |
| `token --product 220 --force` | 해외파생 토큰 강제 재발급 | 1회 |
| `request` | 필요한 상품의 토큰만 갱신하고 전송 | 요청별 |
| `forget --product 010 --yes` | 해당 상품의 자격 증명과 같은 앱 키의 공유 토큰을 로컬에서 삭제 | 없음 |

### 이전 버전에서 옮기기

v0.1에서 단일 키를 등록한 프로필은 `status`를 실행하면 `migration_required=true`가 표시됩니다. 계좌의 상품 코드를 확인한 뒤 한 번만 옮기세요. 아래 예시에서는 기존 `stocks` 프로필의 종합매매 키를 `main` 프로필의 `010`으로 옮깁니다.

~~~sh
python python/trading_openapi_secure.py --profile stocks status
python python/trading_openapi_secure.py --profile main migrate --from-profile stocks --product 010 --yes
~~~

`--from-profile`을 생략하면 이름이 같은 이전 프로필을 찾습니다. 대상에 키가 있으면 덮어쓰지 않고 중단합니다. 키를 새 위치에 저장하고 다시 읽어 검증한 뒤에만 기존 항목을 삭제합니다. 이때 토큰은 새로 발급하지 않습니다.

### 토큰의 유효 기간

`request`가 필요할 때 토큰을 갱신하므로 요청할 때마다 `token`을 따로 실행할 필요가 없습니다. `status`로 확인할 수 있는 상태는 `missing`, `valid`, `renew_due`, `expired`, `clock_changed`입니다. PC 시각이 발급 시각보다 이르면 시계를 동기화하세요. `status`는 로컬 저장소만 읽으므로 서버에서 토큰이 폐기됐는지는 알 수 없습니다.

[인증 안내](https://developers.hanaw.com/guides/authentication)에 따르면 같은 앱 키로 새 토큰을 발급하면 다른 프로그램이 쓰던 이전 토큰도 무효가 됩니다. `--force`를 반복해서 실행하지 마세요. `forget`은 로컬 OS 저장소의 항목만 삭제합니다. 서버에서도 토큰을 폐기하려면 [토큰 폐기 절차](https://developers.hanaw.com/apis/auth/revoke-access-token)를 따르세요.

### 자격 증명 보관 위치

| 운영체제 | 저장소 | 준비 사항 |
| --- | --- | --- |
| Windows | 자격 증명 관리자 | 현재 사용자로 실행 |
| macOS | 로그인 키체인 | Python은 `python -m pip install -r python/requirements.txt` 실행 |
| Linux | Secret Service | 잠금 해제된 키 모음, 사용자 D-Bus 세션, `/usr/bin/secret-tool` 필요 |

자격 증명은 프로필과 상품별로, 토큰은 앱 키별로 보관합니다. Python과 Rust는 같은 저장 형식을 씁니다. OS 저장소가 없거나 잠겨서 값을 읽을 수 없으면 CLI가 작업을 중단합니다. 같은 사용자 권한으로 실행되는 프로그램은 별도로 신뢰 여부를 판단해야 합니다. 프로필 이름에는 계좌번호나 앱 키를 쓰지 마세요.

## 요청 만들기

단건 요청에는 `--url`과 `--body`를, 일괄 요청에는 `--batch`를 사용합니다. 파일 이름 자리에 `-`를 쓰면 표준 입력에서 UTF-8 JSON을 읽습니다. 주문 확인 화면은 가격과 수량의 소수 자릿수·지수 표기를 입력 그대로 표시하고 계좌 비밀번호 필드는 제외합니다. 계좌 비밀번호가 든 본문은 파이프로만 전달할 수 있습니다. 비밀번호를 명령행에 직접 쓰면 셸 기록에 남을 수 있습니다.

~~~json
[
  {"id":"quote-1","url":"/v1/domestic/stocks/quotes/full","body":{"symbol":"005930","exchange":"KRX"}},
  {"id":"quote-2","url":"https://openapi.hanaw.com:18443/v1/domestic/stocks/quotes/full","body":{"symbol":"000660","exchange":"KRX"}}
]
~~~

아래 명령은 실제 시세를 조회합니다. [혼합 예시](mixed.example.json)는 국내주식·해외주식·국내선물·해외선물 시세를 한 건씩 요청합니다. 예시의 선물이 만기를 지났다면 조회할 월물의 시세용 표준종목코드로 바꾸세요.

~~~sh
python python/trading_openapi_secure.py --profile main request --url /v1/domestic/stocks/quotes/full --body example.json --mode sync
python python/trading_openapi_secure.py --profile main request --batch mixed.example.json --mode async --jobs 4 --format jsonl
~~~

| 옵션 | 기본값 | 선택 기준 |
| --- | --- | --- |
| `--product` | URL에 따라 선택 | 공통 거래내역은 직접 지정. 배열 전체에 적용하려면 모든 항목의 상품 코드가 같아야 함 |
| `--mode sync` 또는 `async` | `sync` | 앞 요청의 결과를 기다리려면 동기, 서로 독립적인 조회에는 비동기 |
| `--jobs` | `4` | 비동기 모드에서 상품을 통틀어 동시에 처리할 최대 요청 수. 1~10 |
| `--format json` 또는 `jsonl` | `json` | 입력 순서대로 일괄 출력하거나 완료한 건부터 한 줄씩 출력 |
| `--sign all` 또는 `required` | `all` | 전체 업무 요청 서명 또는 공식 필수 경로만 서명 |
| `--dry-run` | 끔 | 네트워크 호출 없이 입력과 서명 적용 여부 점검 |
| `--allow-order` | 끔 | 주문이 포함된 요청에 한해 터미널 확인 절차 시작 |
| `--engine` | 끔 | Rust에서 같은 프로필의 [상주 엔진](ENGINE.md) 사용. 연결 실패 시 직접 전송하지 않음 |

입력 크기는 최대 2 MiB이고 한 배열에 1~500건을 담을 수 있습니다. `id`에는 영문·숫자·점·밑줄·하이픈으로 구성한 최대 64자의 문자열이나 0~9,007,199,254,740,991 사이의 정수를 씁니다. 생략하면 0부터 시작하는 입력 순번을 사용합니다. `1`과 `"1"`은 같은 식별자로 처리합니다.

전송 전에 배열 전체의 URL 경로와 상품 코드, 중복 키, 필수 필드, 자료형, 열거값을 검증합니다. 입력 오류가 한 건이라도 있으면 전송하지 않습니다. 매매 가능 시간, 잔고, 호가 단위와 계좌 권한은 서버가 확인합니다.

**조회만 요청한 경우**에는 등록한 상품만 조회합니다. 예를 들어 `010`만 등록했다면 혼합 예시의 앞 두 건인 국내·해외주식 시세를 조회합니다. 뒤 두 건은 파생상품 키가 없어 전송하지 않고 항목별로 `product_not_configured`와 `attempts=0`을 반환합니다.

**주문이 한 건이라도 포함된 경우**에는 배열에 필요한 상품별 키를 모두 확인합니다. 하나라도 빠졌다면 토큰 발급과 전송 전에 전체를 중단합니다. 전송이 시작된 뒤에는 각 요청을 독립적으로 처리합니다. 일부가 실패해도 이미 접수된 주문은 자동으로 취소되지 않습니다.

## 실행 결과

단건 요청은 JSON 객체 하나를 표준 출력으로 반환합니다. 일괄 요청은 입력 순서대로 JSON 배열을 반환하고 `--format jsonl`을 지정하면 완료된 건부터 한 줄씩 출력합니다. `id`나 `index`로 원래 요청을 찾고 `product`로 어떤 계좌 유형을 선택했는지 확인하세요. 아래 예시는 일부 필드만 표시했습니다.

배열의 일부를 출력한 뒤 Python에서 메모리 오류가 발생하거나 Rust 엔진과의 연결이 끊기면, 출력이 가능한 경우 마지막에 오류 객체를 추가하고 배열을 닫습니다. 종료 코드는 2입니다. 이미 전송된 주문은 취소되지 않으므로 결과가 없는 주문은 접수 여부를 확인하세요.

~~~jsonl
{"id":"us-future","index":3,"product":"220","ok":false,"http_status":null,"code":null,"request_id":null,"attempts":0,"elapsed_ms":0,"data":null,"error":"product_not_configured"}
{"id":"us-stock","index":1,"product":"010","ok":true,"http_status":200,"code":"MC0000","request_id":"sample-2","attempts":1,"elapsed_ms":91,"data":{"code":"MC0000","request_id":"sample-2"},"error":null}
{"id":"kr-stock","index":0,"product":"010","ok":false,"http_status":429,"code":"EGW00200","request_id":null,"attempts":1,"elapsed_ms":105,"data":null,"error":"rate_limited"}
~~~

- `ok`는 HTTP 200 또는 201 응답으로 처리 코드가 들어 있는 JSON 객체를 받았는지 표시합니다. 주문이 접수돼도 미체결 수량이 남을 수 있습니다. **업무 승인과 체결 여부는 각 API의 `code`와 응답 필드로 확인하세요.**
- `attempts`는 해당 업무 요청의 전송 시도 횟수이며 토큰 발급 횟수는 제외합니다. `elapsed_ms`는 해당 항목의 처리를 시작한 뒤 토큰 발급과 호출 한도 때문에 대기한 시간까지 포함합니다.
- `data`에는 인증 관련 필드를 제거한 응답 본문이 담깁니다. 오류가 나면 `error`와 확인 가능한 HTTP 상태, 업무 코드, 요청 추적 번호만 남깁니다. 잔고나 체결 내역이 포함될 수 있으므로 출력 파일의 접근 권한도 관리하세요.
- 종료 코드 `0`은 전건 처리, `1`은 한 건 이상 실패, `2`는 인수·입력·설정 등 실행 전 오류를 뜻합니다. 입력 오류는 `{"ok":false,"error":"missing_field","index":1}`처럼 객체 하나로 반환합니다. 오류가 난 항목을 특정할 수 없으면 `index`는 `null`입니다.

## 서명과 호출 한도

[공식 REST 명세](https://developers.hanaw.com/openapi.json)에 등재된 [업무 경로 168개](routes.json)만 호출할 수 있습니다. 요청 대상은 `https://openapi.hanaw.com:18443`으로 고정합니다. 다른 호스트, 쿼리 문자열, 리디렉션, 임의 인증 헤더는 허용하지 않습니다. [인증 토큰 발급](https://developers.hanaw.com/apis/auth/issue-access-token)은 별도의 폼 요청으로 처리합니다.

국내파생 예탁금·잔고는 상품 `210`의 [주간](https://developers.hanaw.com/apis/domestic-derivatives/accounts/get-balance)과 [야간](https://developers.hanaw.com/apis/domestic-derivatives/accounts/get-night-balance) 조회로 구분합니다. 야간 잔고는 필요한 경우에만 명시적으로 요청합니다. 아래 예시는 계좌에 접속하지 않습니다. Rust 엔진을 거치려면 `--engine`을 추가하세요.

~~~sh
echo '{}' | trading-openapi-secure request --url /v1/domestic/derivatives/night-balance --body - --sign required --dry-run
~~~

주간 응답에서 `maintenance_margin_amount`는 유지증거금 중 현금분입니다. 총액은 주간·야간 모두 `maintenance_margin_total_amount`입니다. [계좌·주문 조회](https://developers.hanaw.com/apis/error-handling)의 기간 제한이 30일인 경로에서는 시작일과 종료일을 모두 포함해 요청을 나누세요. 이 CLI는 날짜 범위를 자동으로 분할하지 않습니다.

[부인방지 서명](https://developers.hanaw.com/apis/rest-api-guide#부인방지-서명)을 만들 때는 전송할 JSON 원문 바이트를 SHA-256으로 해시합니다. UTC 밀리초 시각, UUID, 실제 요청 경로, 소문자 16진수 해시를 순서대로 연결한 뒤 HMAC-SHA256으로 서명하고 Base64로 인코딩합니다. 일괄 요청도 항목별로 서명합니다. 공백이나 소수 자릿수가 바뀌지 않도록 요청 본문을 다시 직렬화하지 않습니다. [공식 예시와 대조할 값](checks/signature.json)

**[앱 키당 초당 10회](https://developers.hanaw.com/apis/rate-limit)** 한도에는 조회·주문·토큰 발급·재시도가 모두 포함됩니다. 같은 기기에서 같은 OS 사용자로 실행한 Python과 Rust CLI는 앱 키별로 10개의 파일 잠금을 공유합니다. 프로필을 나눠도 앱 키가 같으면 호출량을 합산합니다. 각 잠금은 응답이 끝나고 1.02초가 지나야 다시 쓸 수 있어 서버 응답이 느릴수록 실제 처리량이 줄어듭니다.

`~/.hana-secure-v1`에는 프로필과 앱 키 해시별 잠금 파일, 호출 시각과 상품별 키 등록 번호를 남깁니다. 등록 번호는 교체·삭제·재등록을 구별하는 숫자입니다. 키와 시크릿은 이 파일에 쓰지 않습니다. 실행 중에는 이 폴더를 지우지 마세요. 서버는 다른 기기나 사용자, 다른 프로그램이 같은 앱 키로 보낸 요청도 합산합니다. CLI는 그 호출량을 알 수 없으므로 키를 함께 쓸 때는 총 호출량을 별도로 관리하세요.

### 오류와 주문 처리

| 상황 | CLI 동작 | 확인할 사항 |
| --- | --- | --- |
| 조회에서 `401 / EGW00121` | 최신 토큰을 다시 확인하고 필요하면 재발급한 뒤 1회만 재요청 | 새 토큰도 거절되면 같은 배열에서 추가 발급 중단 |
| 서명 오류 또는 다른 인증 오류 | 자동 재전송 중단 | PC 시각, 앱 키와 시크릿 조합, 업무 코드 확인 |
| `429 / EGW00200` | 해당 항목을 `rate_limited`로 반환 | 총 호출량 확인 후 실패한 조회만 간격을 두고 재요청 |
| 주문의 타임아웃·통신 오류 | 자동 재전송 금지 | 주문 목록과 미체결 내역에서 접수 여부 먼저 확인 |
| `vault_unavailable` | 인증 중단 | OS 저장소 잠금 및 세션 확인 |

주문 생성·정정·취소 22개 경로는 `--sign required`를 선택해도 서명합니다. 기본 설정에서는 주문이 한 건만 섞여도 배열 전체를 차단합니다. 전송하려면 `--allow-order`를 지정한 뒤 터미널에서 프로필, 상품 코드, 종목, 매매 구분, 수량, 가격을 확인하고 표시된 문구를 직접 입력해야 합니다. 주문 접수 순서는 입력 순서와 다를 수 있습니다. 앞선 주문의 접수 결과가 필요한 정정·취소 요청은 그 결과를 확인한 뒤 별도로 보내세요. [공식 오류 처리](https://developers.hanaw.com/apis/error-handling)

두 구현 모두 전송 직전에 승인 당시의 상품과 키 등록 상태를 다시 확인합니다. 대기 중에 키가 바뀌면 이전 세션으로는 신규·정정·취소를 전송하지 않습니다. [상주 엔진](ENGINE.md)은 변경된 상품을 다시 승인할 때까지 주문을 차단합니다.

## 실시간 시세 구독

`stream`은 체결·호가·업종지수·프로그램매매·환율 등 공개 시세 채널 54개를 지원합니다. 내 주문, 체결 통지와 포지션 등 계좌 전용 채널 7개는 입력 단계에서 거절합니다. 시세 이용 신청이 필요한 종목은 앱 키가 있어도 수신이 제한될 수 있습니다.

ETF는 [REST 시세](https://developers.hanaw.com/apis/domestic-stock/quotes/get-quote-full) 본문에서 `exchange`를 `KRX`로 지정합니다. 공개 시세의 [체결](https://developers.hanaw.com/apis/domestic-stock/websocket/trades/sor)·[호가](https://developers.hanaw.com/apis/domestic-stock/websocket/orderbook/sor)는 각각 `domestic.stocks.trades.krx`와 `domestic.stocks.orderbook.krx`를 사용합니다. 직접 지정한 주문 거래소와 시세 채널은 CLI가 변경하지 않습니다.

먼저 구독할 종목과 연결 수를 확인하세요. `--list`와 `--dry-run`은 네트워크와 인증 정보를 사용하지 않습니다. Python으로 실시간 시세를 받으려면 `websockets` 패키지가 필요합니다.

~~~sh
python -m pip install -r python/requirements.txt
python python/trading_openapi_secure.py stream --list --product 010
python python/trading_openapi_secure.py stream --batch streams.example.json --dry-run
python python/trading_openapi_secure.py --profile main stream --channel domestic.stocks.trades.krx --symbols 005930,000660 --seconds 30
~~~

`--batch`는 파일이나 표준 입력(`-`)에서 JSON 배열을 읽습니다. [예제](streams.example.json)의 구독은 4개 채널에 총 5건입니다. 삼성전자 체결과 호가는 서로 다른 채널이라 2건으로 셉니다.

~~~json
[
  {"channel":"domestic.stocks.trades.krx","symbols":["005930","000660"]},
  {"channel":"domestic.stocks.orderbook.krx","symbols":["005930"]},
  {"channel":"domestic.indices.trades","industry_codes":["001"]},
  {"channel":"domestic.markets.program-trades","markets":["KOSPI"]}
]
~~~

| 구독 대상 | 상품 | 입력 키와 예시 |
| --- | --- | --- |
| 국내주식 체결·호가 | `010` | `--symbols 005930,000660` |
| 업종지수 | `010` | `--industry-codes 001` |
| 프로그램매매 | `010` | `--markets KOSPI,KOSDAQ` |
| 해외주식 | `010` | `--symbols NSAAPL`. 나스닥 코드 `NS`와 티커 `AAPL`을 연결 |
| 환율 | `010` | `--symbols USDKRWSMBS` |
| 국내파생 | `210` | `--symbols A0173000`. 주간·야간과 상품군에 맞는 채널 선택 |
| 해외파생 | `220` | `--symbols ESH7`. 만기와 시세용 코드를 확인한 뒤 입력 |

종목명으로 찾을 때는 [종목 검색 CLI](../symbol-search/)의 `stream_key`를 확인하세요. 채널별 입력 키와 공식 문서 주소는 [채널 목록](channels.json)에 있습니다. `--product`를 지정하면 모든 채널의 상품 코드가 이 값과 일치해야 합니다. 여러 상품을 섞은 배열에서는 등록된 상품만 구독하고 나머지는 `product_not_configured`와 `attempts=0`으로 보고합니다.

### 시세와 연결 상태 분리

~~~sh
python python/trading_openapi_secure.py --profile main stream --batch streams.example.json --seconds 60 --max-events 100 > ticks.jsonl 2> events.jsonl
~~~

`--seconds`로 수신 시간을 1~86,400초 범위에서 정합니다. `--max-events`는 전체 연결에서 받을 시세 건수의 합계입니다. 위 명령은 60초가 지나거나 시세 100건을 받으면 종료합니다. 두 옵션을 생략하면 Ctrl+C를 누를 때까지 수신합니다. 재접속을 끄려면 `--no-reconnect`를 추가하세요.

- `ticks.jsonl`에는 요청한 채널과 종목의 시세가 한 줄에 한 건씩 담깁니다. `received_at_ms`는 로컬 수신 시각(유닉스 밀리초)입니다. 거래소 체결 시각은 `data.trade_time`에서 확인하세요. 가격, 수량, 비율은 원본의 소수점과 자릿수를 유지하기 위해 문자열로 출력합니다.
- `events.jsonl`에는 연결, 구독 전송, 첫 수신, 오류, 종료 건수가 기록됩니다. `product`, `connection`, `generation`으로 연결과 재접속 차수를 구분합니다. 인증 헤더와 원문 오류 메시지는 기록하지 않습니다.

| 이벤트 | 판단 기준 |
| --- | --- |
| `connected` | 웹소켓이 열림 |
| `subscription_sent` | 구독 요청을 전송함. 서버는 별도 구독 확인 응답을 보내지 않음 |
| `first_message` | 요청한 채널과 종목에서 첫 시세를 수신함 |
| `token_updated` | 새 토큰을 빈 `body`와 함께 전송함 |
| `disconnected`, `reconnecting` | 연결이 끊긴 시각과 다음 접속까지 대기 시간 |
| `resumed` | 이전에 수신했던 종목의 시세가 재개됨. 직전 수신과 단절, 재개 시각을 기록 |
| `error`, `summary` | 오류 코드, 종료 시 전체 출력 건수와 성공 여부 |

**시세가 0건이면 구독 결과를 확정할 수 없습니다.** 장이 닫혔거나 체결·호가 변동이 없는 동안에도 연결은 유지될 수 있습니다. 단절 중 빠진 체결은 자동으로 채우지 않습니다. 체결 내역과 대조할 때는 [20번 재접속 구간 검증](https://github.com/uizuKim/hana-openapi-mcp-lab/tree/main/20-reconnect-audit/)을 참고하세요.

### 연결 한도와 토큰 갱신

[하나증권 실시간 API](https://developers.hanaw.com/apis/websocket-guide)는 연결한 뒤 각 JSON 메시지의 `header.authorization`으로 인증합니다. REST의 `--sign` 옵션은 `stream`에 적용하지 않습니다. CLI는 30초마다 같은 앱 키의 토큰을 확인합니다. 만료까지 10분 이하가 남았거나 다른 프로세스가 새 토큰을 발급하면, 연결을 유지한 채 새 토큰과 빈 `body`를 보냅니다.

[요청 한도](https://developers.hanaw.com/apis/rate-limit)는 앱 키당 연결 2개, 연결당 구독 30건, 연결당 클라이언트 메시지 초당 2건입니다. 토큰 발급은 REST의 초당 10회 한도에 포함됩니다.

- 같은 채널과 종목이 반복되면 하나로 합칩니다. 앱 키별로 31~60건은 두 연결에 나누고 61건부터는 접속 전에 거절합니다. 같은 OS 사용자로 실행한 두 CLI는 앱 키별 연결 수를 공유합니다.
- 구독과 토큰 교체 메시지는 연결별로 최소 550ms 간격을 둡니다. 수신 시세에는 이 간격을 적용하지 않습니다. 20초마다 Ping을 보내고 20초 안에 Pong이 오지 않으면 다시 연결합니다.
- 통신이 끊기면 1초부터 최대 30초까지 대기 시간을 두 배씩 늘리고 1초 미만의 무작위 지연을 더합니다. 재접속하면 원래 구독 목록을 복원합니다. 시세를 수신하거나 연결이 60초 유지되면 대기 시간을 초기화합니다.
- `EGW00121`이면 저장된 토큰을 확인한 뒤 한 번 갱신합니다. 연결이 60초 유지되기 전에 새 토큰도 거절되면 해당 연결을 중단합니다. `10011`이면 연결 수를, `EGW00311`이면 시세 이용 권한을 확인하세요. `EWS10005`는 사용할 수 없는 채널입니다. 재연결을 중단하므로 `stream --list` 또는 Rust의 `fills --list`에서 채널명을 확인하세요. `EWS10003` 또는 `ESW10003`은 발신 간격과 한 번에 구독하는 종목 수를 점검하세요.

기한 내에 구독 요청을 모두 보내지 못했거나 일부 상품에서 오류가 발생하면 종료 코드가 1입니다. 입력 오류는 2, 사용자가 중단하면 130입니다. 실시간 구독에서는 입력 오류도 표준 오류로 보냅니다.

## 성능 비교

| 작업 | Python P50 / P95 | Rust P50 / P95 |
| --- | ---: | ---: |
| 단건 입력 검증 (ms) | 87.740 / 94.445 | 2.633 / 3.474 |
| 100건 동기 검증 (ms) | 103.067 / 141.652 | 3.633 / 4.928 |
| 100건 비동기 검증 · 동시 4건 (ms) | 110.084 / 116.276 | 6.797 / 7.726 |
| 혼합 100건 비동기 검증 · 동시 4건 (ms) | 108.816 / 112.660 | 7.198 / 8.496 |
| 웹소켓 구독 60건 검증 (ms) | 90.984 / 126.431 | 1.958 / 3.402 |
| 서명 1건 (μs) | 4.175 / 4.507 | 0.929 / 1.057 |

개인 설정의 영향을 제외하기 위해 CLI에는 `--no-config`를 적용했습니다.

Linux x86_64에서 Python 3.11.2와 Rust 1.91.1 릴리스 빌드를 각각 3회 예열한 뒤 31회 측정했습니다. 웹소켓 항목은 60건을 두 연결에 배분하는 작업입니다. 입력 검증 시간은 `--dry-run` 프로세스가 시작한 시점부터 JSON을 출력하고 종료할 때까지 측정했습니다. 서명은 회차마다 공식 예시를 2,000번 계산한 뒤 건당 평균 시간의 분포를 구했습니다. [측정값](checks/performance.json)

혼합 100건은 [네 가지 시세 요청](mixed.example.json)을 25번 반복한 입력입니다. 입력 검증은 네트워크 대기가 없어 비동기 처리의 스레드 관리 비용이 더 컸습니다. 서명 시간에는 해시, HMAC, Base64 처리를 포함하고 OS 저장소 접근과 서버 응답 시간은 제외했습니다. 이 수치로 주문 접수 속도나 실시간 처리량을 추정할 수 없습니다.

## 검증 범위

### 시세 재구독 결과

2026년 12월 29일에 각 채널에서 첫 메시지를 확인한 뒤 연결을 한 번 끊었습니다. 표는 연결을 끊기 전과 자동 재구독 후의 수신 건수를 보여줍니다. 시각은 한국 시각입니다.

| 관측 시작과 채널 | 종료 조건 | Python 전 → 후 | Rust 전 → 후 |
| --- | --- | ---: | ---: |
| 08:06 · NXT 삼성전자 체결 | 9초 | 17 → 132 | 13 → 130 |
| 08:06 · NXT SK하이닉스 호가 | 9초 | 1 → 16 | 1 → 16 |
| 08:46 · 국내 지수선물 주간 체결 | 12초 또는 12건 | 1 → 1 | 1 → 11 |
| 09:14 · KRX 삼성전자 체결 | 9초 | 7 → 79 | 3 → 67 |
| 09:14 · KRX SK하이닉스 호가 | 9초 | 1 → 17 | 1 → 18 |

주식은 하나의 연결에서 체결과 호가를 함께 구독했습니다. 두 구현을 순서대로 실행했으므로 수신 건수로 처리 속도를 비교할 수 없습니다.

모든 채널에서 `resumed`를 확인했습니다. 이 이벤트는 재구독 후 첫 시세를 받았다는 뜻입니다. 단절 중 빠진 체결량은 [20번 모듈](https://github.com/uizuKim/hana-openapi-mcp-lab/tree/main/20-reconnect-audit/)에서 당일 체결 이력과 대조합니다.

### 인증과 요청 처리

- 공개 시세 54개 채널의 공식 예시를 재생해 두 언어에서 데이터 필드 1,425개를 대조했습니다. 각 구현에서 나스닥 체결 6건, 해외선물 체결 4건을 수신했습니다. 나스닥은 첫 체결 뒤 연결을 끊고 재구독한 뒤 같은 종목의 수신 재개를 확인했습니다. 나머지 채널의 구독 권한과 장중 수신은 이 결과로 판단할 수 없습니다.
- 모의 프레임으로 토큰 교체와 재발급 중단 조건을 확인했습니다. 구독하지 않은 종목은 출력에서 제외했고 계좌 전용 7개 채널은 접속 전에 차단했습니다.
- Python과 Rust 모두 본문 해시와 서명값이 공식 예시와 일치했습니다. 두 구현에서 각각 상품별 토큰 3개로 국내주식·해외주식·국내선물·해외선물 시세를 한 건씩 조회했습니다. 총 8건 모두 HTTP 200과 `MC0000`을 반환했습니다. 주문은 전송하지 않았습니다.
- Windows와 Linux에서 168개 경로와 오류 입력 44건을 두 구현에 넣어 검증 결과를 대조했습니다. Python과 Rust 프로세스를 각각 2개씩 띄워 총 52회 모의 호출했습니다. 연속 11건의 첫 요청과 마지막 요청 사이가 모든 구간에서 1초 이상이었습니다.
- 국내파생 토큰만 거절되면 해당 토큰만 갱신했습니다. 주식 키만 등록한 상태에서는 파생상품 조회를 건너뛰었고 주문이 섞인 배열은 키가 빠지면 전송 전에 전체가 중단됐습니다.
- Windows와 Linux에서 임시 자격 증명을 저장하고 두 구현이 공유한 뒤 삭제하는 과정까지 확인했습니다. Apple Silicon·Intel Mac에서는 임시 키체인으로 Python과 Rust 각각의 등록·조회·교체·삭제를 확인했습니다. 두 프로그램이 같은 항목을 사용할 때는 macOS가 별도로 접근 승인을 요청할 수 있습니다.

[Python 검증 절차](python/README.md#검증) · [Rust와 교차 검증](rust/README.md#검증) · [공식 명세 대조 스크립트](tools/routes.py)
