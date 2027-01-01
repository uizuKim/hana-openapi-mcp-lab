# trading-openapi-order-check · 매매 요청 입력값 검사

기본 `check`는 주문 URL과 JSON 본문을 로컬에서 검사합니다. 예를 들어 NXT 시장가 주문에 가격을 넣고 유효 조건을 빼면 `price`를 지우고 `time_in_force`에 `IOC`나 `FOK`를 지정하라고 알려 줍니다. 앱 키 없이 실행할 수 있습니다.

**로컬 0.3.0**에서 `--live`를 붙이면 현재 장에서 쓸 수 있는 호가, 종목 상태와 가격제한폭, 계좌의 주문 여력까지 확인합니다. `--snapshot`은 같은 검사를 저장된 자료로 재현합니다. 어느 모드에서도 주문을 보내거나 가격을 고치지 않습니다.

[Python 사용법](python/README.md) · [Rust 사용법](rust/README.md) · [종목 검색](../symbol-search/) · [보안 요청 CLI](../secure-request/)

## 패키지 설치

주문 검사기는 보조 프로그램을 `PATH`에서 찾지 않습니다. Rust는 실행 파일이 있는 폴더, Python은 현재 인터프리터의 스크립트 설치 폴더를 사용합니다. 설치 위치가 다르면 `TRADING_OPENAPI_HELPER_DIR`에 두 정식 실행 파일이 들어 있는 신뢰할 수 있는 폴더의 절대 경로를 지정하세요. 현재 작업 폴더, 링크, 타인이 수정할 수 있는 경로는 거부합니다. 보조 프로그램마다 표준 출력을 2 MiB로 제한하고 45초 안에 응답을 마치지 않으면 종료합니다.

예를 들어 Cargo 기본 설치 경로를 쓰는 경우 PowerShell에서는 `$env:TRADING_OPENAPI_HELPER_DIR = "$HOME\.cargo\bin"`, Bash에서는 `export TRADING_OPENAPI_HELPER_DIR="$HOME/.cargo/bin"`을 사용합니다. Python 소스를 직접 실행할 때는 `python -m pip install "apsw>=3.54.0.0,<4"`를 먼저 실행하세요.

0.3.0부터 패키지와 실행 명령이 `hana-order-check`에서 `trading-openapi-order-check`로 바뀝니다. 기존 설정 `~/.hana-cli/hana-order-check.json`을 그대로 사용합니다. 이 폴더에서 한 가지 구현만 설치하세요.

| Python | Rust |
| --- | --- |
| `uv tool install .` | `cargo install --locked --path .` |

설치 후 `trading-openapi-order-check config show --json`으로 설정을 확인하세요. [선택형 별칭](../docs/cli.md#터미널-별칭)을 불러오면 `t-check`로 실행할 수 있습니다.

## 이용 조건

**상업적 이용과 유·무상 재배포를 금지합니다.** 개인은 본인 명의 계좌에서 자기 자산을 직접 투자·관리해 수익을 얻을 수 있습니다. 그 밖에는 비상업적 연구에 필요한 범위에서만 사용할 수 있습니다.

[CLI 라이선스 2.0](LICENSE)은 원본과 수정본의 소스 코드, 실행 파일, 패키지, 문서에 적용됩니다. 기존 `hana-order-check` 등 [MIT](LICENSE-MIT) 또는 1.0 라이선스로 제공된 사본에는 당시 허락된 권리가 유지됩니다.

## 설치 없이 실행하기

[uvx](../docs/cli.md#패키지-설치)로 이 폴더에서 실행하세요.

~~~sh
uvx --from . trading-openapi-order-check describe --url /v1/domestic/stocks/orders/create
~~~

## 터미널 환경설정

<details>
<summary>엄격 검사를 선택한 화면</summary>

~~~text
trading-openapi-order-check  ·  매매 입력값 검사 환경설정
[검사 기준]    변경 1건
─────────────────────────────────────────────────────────────────────────────
› 확인 필요 처리                                                 * 엄격 검사
  상품 코드                                                             전체
  출력 형식                                                      일반 텍스트

─────────────────────────────────────────────────────────────────────────────
엄격 검사는 경고만 있어도 종료 코드 1을 반환합니다. 오류가 있는 요청은 항상
실패합니다.
↑↓ 이동  ←→ 변경  Enter 선택  S 저장  R 기본값  Esc 취소
~~~

</details>

`trading-openapi-order-check config`를 실행하세요. Python 소스를 받았다면 이 폴더에서 `python . config`를 실행하면 됩니다. 방향키로 값을 고르고 `S`로 변경 전후를 확인한 뒤 `Enter`로 저장하세요.

| 항목 | 사용 기준 |
| --- | --- |
| 확인 필요 처리 | ‘엄격 검사’를 선택하면 입력 오류가 없어도 `review`가 남은 요청은 종료 코드 `1`을 반환합니다. |
| 상품 코드 | `list`와 `check`에 적용합니다. 주식과 파생상품을 함께 검사할 때는 ‘전체’를 선택하세요. |
| 출력 형식 | `list`, `describe`, `check` 결과를 일반 텍스트나 JSON으로 받습니다. |

주문 본문, 계좌번호, 원주문 정보는 설정에 저장하지 않습니다. 배치 작업에서 항상 같은 기준을 쓰려면 `trading-openapi-order-check --no-config check --batch batch.example.json --strict --json`처럼 옵션을 직접 지정하세요. [설정 조회와 초기화](../docs/cli.md#터미널-환경설정)

## 첫 실행

`order-check` 폴더에서 실행하세요. [단건 예제](example.json)는 국내주식 2주를 주당 70,000원에 매수하는 지정가 주문입니다. 예제 가격은 설명을 위해 정한 값입니다.

~~~sh
python . describe --url /v1/domestic/stocks/orders/create
python . check --url /v1/domestic/stocks/orders/create --body example.json
~~~

~~~sh
cargo run --release --locked --manifest-path Cargo.toml -- check --url /v1/domestic/stocks/orders/create --body example.json
~~~

~~~text
입력 1건 · 오류 0건 · 확인 필요 0건 · 전송 0건
[0] 입력 통과 · 국내주식 주문 생성 (현금)
~~~

`list`로 상품별 API 목록을 보고 `describe`로 필수 항목, 조건부 입력 기준, 자료형, 허용값과 기본값을 확인하세요. `describe`는 원주문번호 자리에 `{order_id}`를 그대로 써도 됩니다. `check`에는 대조할 주문번호를 넣으세요.

~~~sh
python . list --product 210
python . describe --url "/v1/domestic/derivatives/orders/{order_id}/replace" --json
~~~

## 국내주식 호가단위 자동 판별

`check`와 `check --live`는 [trading-openapi-symbol](../symbol-search/)이 갱신한 종목 마스터를 읽습니다. 먼저 `trading-openapi-symbol update`로 종목을 받아 두세요. 기본 캐시(`~/.hana-symbol/v1.sqlite3`)가 있으면 읽기 전용으로 열고, `--snapshot`에서는 파일 안의 `symbols`만 사용합니다.

1. 주문용 표준코드가 한 종목에만 일치하는지 확인합니다. 최근 24시간 내 확인한 자료만 사용합니다.
2. [종목 마스터](https://developers.hanaw.com/apis/symbol-master)의 ETF 분류를 먼저 확인합니다. 일반주식과 ETF 모두 `KR7`으로 시작할 수 있습니다. 국내주식 파일에 포함된 ETN도 구분합니다.
3. [주문 정책](https://developers.hanaw.com/guides/order-policy)에 따라 **주문 단가**가 속한 구간의 호가단위를 적용합니다. 가격을 반올림하거나 주문 본문을 바꾸지 않습니다.

| 상품 | 주문 단가 | 호가단위 | 호가 검사 |
| --- | ---: | ---: | --- |
| 일반주식 | 180,650원 | 100원 | `tick` 오류 |
| 일반주식 | 199,900원 | 100원 | 통과 |
| 일반주식 | 200,100원 | 500원 | `tick` 오류 |
| ETF·ETN | 70,005원 | 5원 | 통과 |

JSON의 `pricing`에서 상품 유형(`instrument`), 호가단위(`tick_size`), 판별 근거(`basis`)를 확인할 수 있습니다. 직접 지정한 유형이나 단위가 마스터 기준과 다르면 `instrument_conflict` 또는 `tick_conflict`로 차단합니다. 종목 유형이 불분명하고 유형에 따라 판정이 달라지면 `tick_context`가 남습니다. 이때는 마스터를 갱신하거나 `--context`에 확인한 기준을 넣으세요.

## 주문 전 사전 검사

### 계좌 없이 확인하기

`order-check` 폴더에서 [주문 예제](example.json)와 [가상 조회 응답](snapshot.example.json)을 사용합니다. PowerShell과 Bash에서 같은 명령으로 실행할 수 있습니다.

~~~sh
python -B . --no-config check --url /v1/domestic/stocks/orders/create --body example.json --snapshot snapshot.example.json --show-limits
cargo run --release --locked -- --no-config check --url /v1/domestic/stocks/orders/create --body example.json --snapshot snapshot.example.json --show-limits
~~~

~~~text
사전 검사 · 20261229 10:15 KST · snapshot · API 조회 시도 0건
입력 1건 · 오류 0건 · 확인 필요 0건 · 주문 전송 0건
[0] 사전 검사 통과 · 국내주식 주문 생성 (현금)
  STOCK · 호가 단위 100원
  장 운영 · KRX 정규장 접속매매 09:00~15:20
  허용 호가 · 지정가, 시장가 · 선택한 호가의 유효 조건 FOK, IOC, 생략
  종목 · 005930 · 정상 · 거래정지 목록에 없음 · 하한가~상한가 49,000~91,000
  주문 여력 · 매수 · KRW · 주문금액 140,000 · 가능 수량 10 · 현금 주문가능금액 350,000 · 미수 없는 금액 350,000 · 미수 없는 수량 5
~~~

예제 계좌에서는 주당 70,000원에 최대 10주까지 살 수 있습니다. 결제일에 미수를 남기지 않으려면 5주까지 매수할 수 있습니다. `quantity`만 6으로 바꾸면 주문금액이 420,000원으로 늘어 `review`, 11로 바꾸면 최대 수량을 넘어 `invalid`가 됩니다.

[매수 가능 조회](https://developers.hanaw.com/apis/domestic-stock/accounts/get-buyable)의 `quantity`는 입력한 종목·호가·가격에 따른 최대 수량입니다. `min_amount`와 `min_quantity`는 미수 없이 주문할 수 있는 금액과 수량입니다. [잔고](https://developers.hanaw.com/apis/domestic-stock/accounts/get-balance)의 `orderable_amount`는 계좌의 현금 주문가능금액입니다. 시장가는 현재가로 주문금액을 추정하지 않습니다.

### 일괄 매수와 잔액 차감

`--batch`에 `--snapshot` 또는 `--live`를 붙이면 입력 순서대로 매수 여력을 계산합니다. [예제 주문 3건](cash-batch.example.json)은 모두 주당 70,000원입니다. 가상 계좌의 현금 주문가능금액은 350,000원입니다.

~~~sh
python -B . --no-config check --batch cash-batch.example.json --snapshot snapshot.example.json --show-limits
cargo run --release --locked -- --no-config check --batch cash-batch.example.json --snapshot snapshot.example.json --show-limits
~~~

| 순서 | 수량 | 주문금액 | 차감 전 | 판정 | 차감 후 |
| ---: | ---: | ---: | ---: | --- | ---: |
| 1 | 2주 | 140,000원 | 350,000원 | 통과 | 210,000원 |
| 2 | 4주 | 280,000원 | 210,000원 | 70,000원 부족 | 210,000원 |
| 3 | 3주 | 210,000원 | 210,000원 | 통과 | 0원 |

두 번째 주문은 `batch_cash_exceeded`로 거절돼 잔액이 그대로입니다. 세 번째 주문은 남은 금액을 모두 사용할 수 있습니다. 한 건이 거절돼 이 예제의 종료 코드는 `1`입니다.

- **현금 매수**는 같은 프로필의 `balance.orderable_amount`에서 통과한 지정가 주문의 단가와 수량을 곱한 금액만 차감합니다. 종목이나 거래소가 바뀌어도 현금 한도는 하나입니다. 거래소별 응답이 다르면 지금까지 확인한 한도 중 작은 값을 씁니다.
- **수량과 미수 위험**은 종목·가격별로 따로 검사합니다. 같은 조건의 누적 수량이 최대 수량을 넘으면 `batch_quantity_exceeded`, 미수 없는 범위만 넘으면 `settlement_risk`입니다. 오류나 경고가 있는 주문과 매도대금은 잔액에 반영하지 않습니다.
- **신용 매수**는 신용 매수가능금액을 기준으로 계산합니다. 현금과 신용을 섞으면 다른 한도를 쓰는 주문은 `review`로 남깁니다. 시장가가 먼저 오면 체결금액이 불확실해 뒤의 매수도 확인이 필요합니다. 해외주식의 통합증거금과 파생상품 증거금은 원화 현금으로 환산하지 않습니다.
- **출력**은 `preflight.capacity.batch.status`에 차감(`reserved`), 부족(`insufficient`), 제외(`skipped`), 확인 필요(`unavailable`)를 표시합니다. `--show-limits`를 붙이면 차감 전(`before`), 차감액(`reserved`), 차감 후(`after`), 부족액(`shortfall`)을 문자열로 제공합니다. 금액은 기본 출력에서 숨깁니다.

차감은 이번 실행에만 적용합니다. 실제 계좌에 자금을 묶지 않으며, 수수료나 다른 채널에서 발생한 주문은 따로 반영하지 않습니다. 기본 `check --batch`는 계좌를 조회하지 않아 잔액을 계산하지 않습니다.

### 시세와 계좌 조회하기

[trading-openapi-secure](../secure-request/)와 [trading-openapi-symbol](../symbol-search/)을 설치하세요. `trading-openapi-secure`에 본인 계좌의 상품별 앱 키를 등록합니다. 아래 예시는 `main` 프로필을 사용합니다. `--profile`을 생략하면 `default`로 조회합니다.

~~~sh
trading-openapi-symbol update
trading-openapi-secure --no-config --profile main status --product 010
python -B . --no-config check --url /v1/domestic/stocks/orders/create --body example.json --live --profile main
cargo run --release --locked -- --no-config check --url /v1/domestic/stocks/orders/create --body example.json --live --profile main --json
~~~

예제 단가는 당일 상·하한가를 벗어날 수 있습니다. 실제로 확인할 종목과 단가를 주문 파일에 넣으세요. 계좌 금액과 수량은 기본 출력에서 숨깁니다. `--show-limits`를 붙이면 화면과 JSON에 표시되니 로그를 공유할 때 주의하세요.

국내주식 현금 매수는 [종목 시세](https://developers.hanaw.com/apis/domestic-stock/quotes/get-quote-full), [거래정지 목록](https://developers.hanaw.com/apis/domestic-stock/screening/get-symbol-market-designations), 매수 가능 수량, 잔고를 조회합니다. 매도는 매도 가능 수량과 비교합니다. `--market-alerts`를 추가하면 관리종목, 투자주의·경고·위험, 투자주의환기, 단기과열, 정리매매도 대조합니다. 목록은 사유별 최대 64페이지까지 조회합니다. 미완료·중복 페이지, 해제일 당일, 조회 실패는 확인이 필요합니다.

[종목 마스터](https://developers.hanaw.com/apis/symbol-master)는 `trading-openapi-symbol`의 로컬 캐시를 읽습니다. 주문용 표준코드와 시세코드의 짝이 확인된 종목만 시세를 조회합니다. 예를 들어 삼성전자우의 주문코드는 `KR7005931001`, 시세코드는 `005935`입니다. 마스터를 확인한 지 24시간이 지났거나 코드가 모호하면 시세를 추정하지 않고 `review`를 반환합니다. `trading-openapi-symbol update`로 갱신하세요.

종목 캐시는 본인만 수정할 수 있는 폴더에 두세요. 캐시 경로의 링크, 다중 연결 파일, 다른 일반 사용자가 수정할 수 있는 폴더나 파일을 거부합니다. DB와 `-journal`·`-wal`·`-shm`을 함께 확인합니다. Python은 APSW, Rust는 패키지에 포함된 SQLite를 사용합니다. 두 구현 모두 SQLite 3.54.0 이상이 필요합니다.

국내주식 검사에서 기존 캐시의 권한이 안전하지 않거나 파일이 비었거나 손상되어 읽을 수 없으면 `cache_unavailable` 경고를 표시합니다. 다른 오류가 없으면 `review`로 보류합니다. 기본 검사에서 경고만 있으면 종료 코드는 0이며, `--strict`와 `--live`에서는 1입니다. 해당 주문의 실시간 조회는 건너뜁니다. 캐시 미설치·만료 시에는 기존 오프라인 규칙을 적용하며 `--snapshot`은 지정한 파일만 사용합니다.

### 상품별 판정 기준

[주문 정책](https://developers.hanaw.com/guides/order-policy)의 평상시 시간표를 한국 시각으로 적용합니다. 시작은 포함하고 종료는 제외합니다. 예를 들어 KRX에서 15시 40분에는 장후 시간외 종가를 접수하고, NXT에서는 종가매매와 애프터마켓이 겹칩니다. 휴장일과 임시 거래 중단을 모두 알려 주는 API는 확인하지 못했습니다. 휴장일임을 알고 있다면 `--context`에 `{"trading_day":false}`를 넣으세요. 자정을 넘긴 장의 휴장 여부는 장이 시작된 날을 기준으로 봅니다.

| 신규 주문 | 확인 항목과 한계 |
| --- | --- |
| 국내주식 현금·신용 | KRX·NXT·SOR의 허용 호가와 유효 조건, 상장 상태, 거래정지, 당일 하한가와 상한가를 확인합니다. ETF는 [상세 시세](https://developers.hanaw.com/apis/domestic-stock/quotes/get-quote-full)만 KRX로 조회합니다. SOR 주문의 거래소와 거래 가능 여부 경고는 유지합니다. 배당락·권리락은 거래정지와 구분합니다. 신용 매수는 `01`·`03`의 지정가·시장가만 신용 한도와 대조합니다. NXT 종가매매와 신용 상환 등 한도가 불분명한 주문은 `review`입니다. |
| 해외주식 | 시장별 장 구간, 미국 서머타임, 시세의 `session`, 통화, 매매 단위와 매수 가능 금액·수량 또는 매도 가능 수량을 대조합니다. 미국은 필요하면 `{"market_code":"NS"}`처럼 거래소를 지정합니다. 시세에 거래정지와 가격제한폭 정보가 부족해 `review`가 남습니다. |
| 국내파생 주간·야간 | `{"instrument":"KOSPI200_FUTURE","position_effect":"OPEN"}`처럼 상품과 신규·청산 구분을 지정하세요. 최종거래일, 당일 가격제한폭과 동적 가격제한폭, 주간 신규·청산 가능 수량을 확인합니다. 지정가는 수수료 포함 기준입니다. 야간 주문에는 주간 한도를 적용하지 않습니다. [야간 잔고 조회](https://developers.hanaw.com/apis/domestic-derivatives/accounts/get-night-balance)는 별도 요청으로 검사할 수 있습니다. 야간 주문 사전 검사에서 자동으로 조회하지 않습니다. 최종거래일 저녁부터는 해당 월물의 주문을 거절합니다. |
| 해외파생 | `{"session_group":"CME","tick_size":0.25}`처럼 [상품군](preflight.json)과 호가 단위를 지정합니다. 일반 지정가 선물의 방향별 주문 가능 계약 수를 대조합니다. 시세에 가격제한폭 정보가 없어 `review`가 남습니다. 표준시 기준만 명시된 상품의 서머타임 운영 시간은 추정하지 않습니다. |

국내파생의 `position_effect`는 신규 `OPEN`, 청산 `CLOSE`입니다. 시세용 상품 구분을 직접 지정하려면 `quote_exchange`를 사용합니다. 해외선물의 `quote_symbol`은 마스터와 일치해야 합니다. `--live`에서는 기준일과 시각을 직접 바꿀 수 없습니다. 조회가 60초를 넘기거나 조회 도중 장 구간이 바뀌면 다시 확인하세요.

정정·취소·예약 주문과 대리인·투자일임 계좌는 사전 조회 대상에서 제외합니다. 원주문과 위임 계좌의 조건이 필요하므로 입력 검사 결과와 함께 확인 사유를 표시합니다. `--batch`는 같은 조회 조건을 한 번만 요청합니다. 지정가 매수는 [잔액을 순차 차감](#일괄-매수와-잔액-차감)합니다. 중복 매도나 증거금 조건 등으로 잔여 한도를 확정하기 어려우면 `batch_review`가 남습니다.

### 조회 경로와 판정 결과

- `--live`는 [조회 전용 목록](preflight.json)에 있는 18개 경로만 사용합니다. 원주문 URL과 본문을 그대로 전송하지 않습니다. 토큰 보관·갱신, 모든 조회의 서명과 앱 키별 초당 10건 제한은 `trading-openapi-secure`가 맡습니다.
- `--snapshot`은 네트워크나 동반 CLI를 사용하지 않습니다. `as_of_date`, `as_of_time`, `symbols`, `responses`를 [예제](snapshot.example.json)처럼 작성하세요. 조회 경로와 요청 본문이 모두 일치해야 하며, 자료가 없으면 `review`가 됩니다. 실제 계좌 응답은 소스 관리에서 제외하세요.
- JSON의 `preflight.market`, `preflight.instrument`, `preflight.capacity`에 장 구간, 종목 정보와 주문 여력을 담습니다. `lookup_count`는 보안 CLI가 응답에 기록한 API 조회 시도 횟수입니다. `sent`는 주문 전송 여부입니다.
- 두 모드는 항상 엄격 검사로 실행합니다. `review`이면 해당 행과 전체 `ok`가 모두 `false`이고 종료 코드는 `1`입니다. 조회가 거절되면 해당 금액은 표시하지 않습니다. 예를 들어 [XB2162](https://developers.hanaw.com/apis/error-handling)는 매수 가능 조회에서 희망가가 상한가를 초과했다는 거절 코드입니다. 가격을 자동으로 바꿔 재조회하지 않습니다.

## 네 가지 주문을 한 번에 검사하기

[일괄 요청](batch.example.json)에 국내외 주식과 국내외 파생상품 요청을 한 건씩 넣었습니다. [보조 정보](context.example.json)에는 거래 시각, 호가 단위와 원주문 내역을 같은 순서로 담았습니다. 두 파일을 따로 받기 때문에 검사에 쓴 값이 주문 본문에 섞이지 않습니다.

~~~sh
python . check --batch batch.example.json
python . check --batch batch.example.json --context context.example.json --strict --json
~~~

두 명령 모두 입력 오류가 있어 종료 코드 `1`을 반환합니다. 보조 정보를 추가하면 어느 항목을 고쳐야 하는지 더 구체적으로 알 수 있습니다.

| 순번 | 요청 | 본문만 검사 | 보조 정보까지 대조 |
| ---: | --- | --- | --- |
| 0 | 국내주식 NXT 시장가 | 오류 4개 | 12자리 표준종목코드와 양의 정수 수량이 필요합니다. 가격을 빼고 IOC·FOK 중 하나를 지정합니다. |
| 1 | 미국주식 지정가 0.1234달러 | 소수 넷째 자리 허용 여부 확인 | 호가 단위가 0.0001달러여서 통과합니다. |
| 2 | 국내파생 2계약 부분 정정 | 원주문과 호가 단위 확인 | 체결 0계약, 잔량 3계약입니다. 360.05는 0.05포인트 단위에 맞습니다. |
| 3 | 해외파생 2계약 취소 | 잔량 확인 | 미체결 잔량이 3계약이어서 전량 취소 조건에 어긋납니다. |

**해외파생 취소**는 [취소 API 소개](https://developers.hanaw.com/apis/overseas-derivatives/orders/cancel-order)에 일부 취소가 가능하다고 쓰여 있습니다. 같은 페이지의 `quantity` 설명과 [주문 안내](https://developers.hanaw.com/apis/order-api-guide)는 전량 취소를 요구합니다. 검사기는 두 곳에서 일치하는 전량 기준을 적용합니다. 잔량을 주지 않으면 `review`로 남깁니다.

## 검증 범위

[하나증권 OpenAPI 명세](https://developers.hanaw.com/openapi.json)에서 주문 31개와 계좌 26개를 골라 [요청 항목 415개](catalog.json)를 정리했습니다. 이 중 신규·정정·취소와 예약주문이 22개, 주문 목록·주문 가능 수량·잔고 등을 조회하는 API가 35개입니다. 검사 대상은 POST 경로와 요청 본문입니다.

| 상품 코드 | 점검 항목 |
| --- | --- |
| `010` 국내주식 | 현금·신용별 KRX, NXT, SOR 허용 조합, 유효 조건, 가격 구간별 호가 단위, 신용 상환 시 대출 식별자나 대출일자, 예약 기간 |
| `010` 해외주식 | 시장별 현지 종목코드 형식, 신규 지정가 주문, 미국주식 가격 자릿수, 예약 기간의 선후 관계 |
| `210` 국내파생 | 주간·야간 구분, 야간 거래 대상, 지정가 전용 상품, 계약 수량, 정정 시 원주문 FAS 여부 |
| `220` 해외파생 | 주문용 월물 코드, STOP 발동 가격, GTD 만료일, 지정 청산 포지션 번호, 취소 수량 |
| 공통 | 필수값과 입력 조건, 자료형, 미등록 필드, 조회 기간, 주문대리인 전용 항목, 원주문 대조 |

[종목 검색](../symbol-search/) 결과에서 `order_symbol`을 확인하세요. 국내주식의 시세용 단축코드 `005930`을 현금 주문에 그대로 넣으면 `symbol12` 오류가 납니다. 기본 검사는 코드 형식과 마스터에서 확인한 상품별 호가단위를 검사합니다. 종목 상태와 거래정지 여부는 `--live` 또는 `--snapshot`으로 점검하세요.

## 입력과 보조 정보

`--body`에는 본문 객체 하나를, `--batch`에는 `url`과 `body`를 가진 객체 배열을 넣습니다. URL은 `/v1/`로 시작하는 경로나 `https://openapi.hanaw.com:18443`을 포함한 전체 주소를 받습니다. 경로와 주문번호는 ASCII 문자로 입력하세요.

배열의 `id`와 `product`는 선택 항목입니다. `id`를 생략하면 0부터 시작하는 순번을 씁니다. `--product`를 지정하면 모든 요청이 해당 상품에 속하는지 대조합니다. 공통 거래내역 조회는 경로만으로 계좌 상품을 정할 수 없습니다. [보안 요청 CLI](../secure-request/)에서도 같은 배열을 쓰려면 해당 행에 `product`를 지정하세요.

`--context`는 단건일 때 객체, 일괄일 때 요청과 건수가 같은 배열입니다. 보조 정보가 필요 없는 행에는 `{}`를 넣으세요.

| 필드 | 검사 기준 |
| --- | --- |
| `instrument` | 국내주식은 자동 판별이 어려울 때 `STOCK`, `ETF`, `ETN`, `ELW` 중 하나를 지정합니다. 국내파생은 [상품 유형 목록](policy.json)의 `instrument.kr-derivative`를 참고하세요. |
| `tick_size` | 거래소나 상품별 최소 가격 변동 폭입니다. 문서에 호가 단위가 있는 상품은 입력한 단위와 대조합니다. |
| `as_of_date`, `next_business_date` | 기준일과 다음 영업일을 `YYYYMMDD`로 입력합니다. 조회 종료일, GTD 만료일, 기간 예약 시작일을 해당 요청에 맞춰 비교합니다. |
| `as_of_time` | 한국 시각 `HHMMSS`입니다. 국내주식 신규 주문의 시간대별 제한과 국내파생 야간 신규 접수 시간을 확인합니다. |
| `original` | 원주문의 `order_id`, `symbol`, `order_date`, `order_type`, `exchange`, `time_in_force`, `filled_quantity`, `remaining_quantity` 중 해당 요청에 필요한 값만 넣습니다. |
| `account_role` | 기본값은 `SELF`입니다. `AGENT`이면 주문대리인용 필드가 있는지 확인합니다. 위임 권한과 암호화 여부는 별도 확인이 필요합니다. |
| `wrap` | 투자일임 주문이면 `true`, 일반 주문이면 `false`입니다. 투자일임용 필드를 쓸 때 대조합니다. |

[주문 정책](https://developers.hanaw.com/guides/order-policy)의 평상시 운영 시간을 적용합니다. 시작 시각은 포함하고 종료 시각은 제외합니다. 국내주식 기간 예약은 시작일을 포함해 최대 30일로 계산합니다. [계좌·주문 조회 제한](https://developers.hanaw.com/apis/error-handling)은 시작일과 종료일을 포함해 최대 30일입니다. 예를 들어 2026년 2월 1일부터 3월 2일까지는 30일로 통과하며, 10월 1일부터 31일까지는 31일로 거부합니다. 기존 오류 코드 `month`는 유지합니다.

기본 검사에서 영업일과 원주문 내역은 직접 입력합니다. 국내주식의 상품 유형은 마스터에서 확인할 수 없는 경우에 지정하세요. 기준 시각을 생략하면 시간대 검사를 건너뜁니다. 사전 검사를 통과해도 주문 시점에는 시세, 증거금, 미체결 잔량 등이 달라질 수 있습니다.

## 결과를 프로그램에서 읽기

`--json`을 붙이면 `results`에 입력 순서대로 결과를 담습니다. `index`는 0부터 시작합니다. `errors`와 `warnings`에서 필드 경로, 코드, 조치 방법과 근거 문서 URL을 확인할 수 있습니다. 허용값이나 대조할 항목이 있으면 `expected`에 표시합니다.

| 상태 | 의미 | 기본 종료 코드 | `--strict` 또는 사전 검사 |
| --- | --- | ---: | ---: |
| `pass` | 적용한 규칙을 모두 통과 | 0 | 0 |
| `review` | 입력 오류는 없지만 추가 확인 필요 | 0 | 1 |
| `invalid` | 입력 오류, 거래 제한 또는 한도 초과 | 1 | 1 |
| 실행 오류 | 옵션, 파일, JSON 구문 또는 배열 크기 오류 | 2 | 2 |

잘못된 요청이 한 건이라도 있으면 일괄 검사의 종료 코드는 `1`입니다. 기본 입력 검사에서 `--strict`는 경고만 있어도 전체 `ok`를 `false`로 바꿉니다. 사전 검사는 개별 행의 `ok`에도 같은 기준을 적용합니다. 실행 오류는 표준 오류로 보냅니다.

`sent`는 항상 `false`입니다. `signature_required`는 해당 API가 서명을 요구하는지 나타냅니다. 검사 결과에 원주문 본문, 계좌번호, 주문번호는 남기지 않습니다. 기본 입력 검사에서 `TS`로 시작하는 코드는 [개발자센터의 주문 거절 조건](https://developers.hanaw.com/guides/order-policy)과 입력을 대조한 결과입니다. 사전 검사에서는 조회 API가 돌려준 업무 오류도 표시합니다.

입력은 UTF-8 JSON으로 파일당 2 MiB, 1회 최대 500건입니다. 파일명에 `-`를 지정하면 표준 입력을 읽습니다. 중복 키와 32단계를 넘는 중첩은 거부합니다. 숫자 표기는 128자, 지수 절댓값은 999,999까지 받으며 검산 범위는 정수부 16자리와 유효 소수부 18자리입니다.

## 성능 비교

| 입력 | Python P50 / P95 (ms) | Rust P50 / P95 (ms) |
| --- | ---: | ---: |
| 단건 | 53.897 / 65.498 | 2.445 / 2.738 |
| 일괄 100건 | 59.082 / 66.814 | 4.007 / 4.546 |
| 일괄 500건 | 81.261 / 121.176 | 10.309 / 14.951 |
| 사전 검사 1건 | 61.788 / 87.510 | 2.892 / 3.227 |
| 사전 검사 100건 | 79.867 / 86.496 | 8.836 / 10.748 |

기본 검사는 개인 설정과 PC의 종목 캐시를 제외했습니다. 사전 검사는 `--snapshot --show-limits`로 마스터와 계좌 응답을 읽었습니다. 100건은 주당 70,000원에 2주씩 매수하는 가상 주문입니다. 첫 잔액 1,400만 원에서 마지막 주문까지 차감한 뒤 잔액이 0원인지 확인했습니다. 네트워크 대기 시간은 포함하지 않았습니다.

Linux x86_64에서 Python 3.11.2와 Rust 1.91.1 릴리스 빌드를 각각 3회 예열한 뒤 31회씩 실행했습니다. P50은 중앙값, P95는 95백분위수입니다. 같은 국내주식 지정가 주문을 표준 입력으로 읽고 검사한 뒤 JSON을 출력하고 종료할 때까지 쟀습니다. 일괄 처리 시간은 배열 전체를 한 번에 검사한 값입니다. [측정 원본](checks/performance.json)

## 검증 방법

~~~sh
python -B checks/run.py
python -B checks/benchmark.py
~~~

두 명령 모두 Rust 빌드가 필요합니다. Python만 검사할 때는 `python -B checks/run.py --python-only`를 실행하세요. [검증 코드](checks/run.py)는 필드와 경로 1,010건, 주문 조건 301건을 점검하고 57개 API의 설명과 오류 출력을 비교합니다. [사전 검사](checks/preflight_cases.py)에서는 장 전환 시각, 거래정지 해제일, 마스터 유효기간과 호가단위 경계, 일괄 주문 500건의 잔액과 부족액도 대조합니다.

공식 예제 57건을 두 구현에 넣은 결과 입력 오류는 0건, 추가 확인은 18건이었습니다. [명세 대조 도구](checks/catalog.py)는 별도로 받은 `openapi.json`과 같은 폴더 아래의 `apis/` 문서를 읽습니다. `python -B checks/catalog.py 경로/openapi.json`으로 요청 필드와 조회 기간, ETF 상세 시세의 거래소 조건을 점검합니다. `python -B checks/run.py --docs 문서폴더`로 필드 표와 공식 예제, 사전 조회용 API 18개의 명세를 다시 확인할 수 있습니다.
