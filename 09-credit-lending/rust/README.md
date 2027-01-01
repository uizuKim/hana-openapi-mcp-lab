# 09 · 신용융자 잔고와 대차 잔고의 증감 방향 비교 · Rust

신용융자 잔고가 늘 때 대차 잔고는 줄었는지, 반대의 경우도 있었는지 확인합니다. 결제일과 집계일을 맞춰 비교하거나 두 잔고의 최신 자료를 각각 쓸 수 있습니다.

[계산식과 해석](../README.md) · [실행 코드](src/main.rs) · [계산 로직과 공식 필드 설명](src/logic.rs) · [Python 구현](../python/README.md)

## CLI

`09-credit-lending` 폴더에서 Rust 1.91 이상과 Cargo로 빌드하세요. 컴파일할 때 [입력 스키마](../contract.json)와 [합성 데이터](../sample.json)를 바이너리에 포함하므로 두 파일 중 하나라도 수정했다면 다시 빌드해야 합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
./rust/target/release/hana-credit-lending
./rust/target/release/hana-credit-lending --input example.json
```

Windows에서는 실행 파일 이름에 `.exe`를 붙이세요. `CARGO_TARGET_DIR`을 지정했다면 해당 경로 아래 `release` 폴더에 바이너리가 생성됩니다.

입력 파일을 생략하면 기본값으로 계산합니다.

**[예시 입력](../example.json)으로 실행한 결과**

두 자료에서 최근 관측값을 두 개씩 고르면 신용융자 잔고는 180주 늘고 대차 잔고는 50주 줄어듭니다.

`--input -`를 지정하면 표준 입력에서 JSON 객체 하나를 읽습니다. 기본 데이터로 계산한 응답에는 `source=sample`, 직접 전달한 `data`로 계산한 응답에는 `source=replay`가 표시됩니다.

## 로컬 MCP

```sh
./rust/target/release/hana-credit-lending --mcp
```

[클라이언트 등록](../../docs/mcp-clients.md)과 초기화를 마친 뒤 `hana_credit_lending` 도구를 호출하세요. stdio로 JSON-RPC 요청 한 줄을 보냅니다. `arguments`에는 [예시 입력](../example.json)을 그대로 넣었습니다.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"hana_credit_lending","arguments":{"observations":2}}}
```

호출에 성공하면 `result.isError=false`이고 `result.structuredContent`에 CLI와 같은 JSON 객체가 담깁니다. [호출 순서와 오류 처리](../../docs/interfaces.md)

## 요청 파라미터

| 파라미터 | JSON 타입 | 기본값 | 허용 범위와 의미 |
| --- | --- | --- |
| `symbols` | array[string] | `["005930"]` | 1~100개. 종목코드 배열. 중복은 첫 항목만 처리합니다. |
| `observations` | integer | `3` | `2` 이상 `60` 이하. 각 계열에서 사용할 최근 관측 수 |
| `date_mode` | string | `"separate"` | `separate`는 각 자료의 최근 N개 관측일, `common`은 양쪽에 공통인 최근 N개 날짜 |

`data[종목코드].credit[]`의 `settlement_date`와 `margin_loan_balance_quantity`, `lending[]`의 `date`와 `balance_quantity`를 사용합니다.

서버 조회에서 `common`을 선택하면 오늘부터 365일 전까지의 대차 자료를 요청합니다. 두 자료에서 각각 최대 200행을 읽고 같은 날짜를 중복 집계하지 않습니다. 공통 날짜가 N개보다 적으면 `short_history`를 반환합니다.

## 응답 필드

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `rows[].date_mode` | string | 적용한 날짜 선택 방식 |
| `rows[].credit.start` | string · 결제일 | 신용 관측 시작일. 종료일은 `credit.end` |
| `rows[].lending.start` | string · 집계일 | 대차 관측 시작일. 종료일은 `lending.end` |
| `rows[].credit.delta_shares` | integer · 주 | 신용융자 잔고 변화량 |
| `rows[].lending.delta_shares` | integer · 주 | 대차 잔고 변화량 |
| `rows[].opposite` | boolean | 두 변화량의 부호가 서로 반대인지 표시 |

### 결과 검산

`date_mode=common`과 `observations=2`를 지정하면 신용융자와 대차 잔고의 시작일과 종료일이 각각 일치합니다.

대차 잔고로 공매도 체결 수량을 추정할 수 없습니다. 날짜가 같아도 신용 결제와 대차 집계는 기준이 다릅니다. 어느 한쪽의 잔고 증감이 0이면 증감 방향이 엇갈린 것으로 보지 않습니다.

## 시세 조회

주식용 액세스 토큰은 조회할 프로세스의 환경 변수 `HANA_ACCESS_TOKEN`으로만 전달하세요. 모듈 폴더에서 CLI 또는 MCP 서버를 실행합니다. 기본 설정에서는 외부 API를 호출하지 않습니다.

```sh
./rust/target/release/hana-credit-lending --allow-live --input live.example.json
./rust/target/release/hana-credit-lending --allow-live --mcp
```

MCP 서버를 조회 모드로 시작해도 [요청 인수](../live.example.json)에 `live=true`를 지정해야 시세를 조회합니다. 성공하면 응답에 `source=live`가 표시됩니다. 토큰은 JSON 인수나 프롬프트에 넣지 마세요. [조회 조건과 오류 처리](../../docs/interfaces.md#시세-조회)

## 응답 검증

신용융자 잔고 200행과 대차 잔고 41행에서 날짜가 겹치는 3개 관측일을 골랐습니다. 두 잔고의 비교 시작일과 종료일이 일치했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](../live.example.json) · [전체 검증 결과](../../docs/results.md#응답-검증)

## Python과 Rust 성능 비교

100종목 × 2계열 × 60행 · 합성 데이터 688,340바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](../bench/result.json) · [측정 방법](../../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 281.197 | 24.88 | 117.796 | 64.579 | 93.276 | 15.8 | 25.80 | 19,142 |
| Rust | 56.369 | 12.75 | 2.466 | 39.247 | 64.061 | 25.3 | 13.60 | 19,142 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.61배, 최대 RSS는 0.53배였습니다.

AMD Ryzen 5 3600 · Docker Linux x86_64 · CPU 4개 한도 · 메모리 5 GiB · Python 3.11.2 · rustc 1.91.1 release

CLI 실행 시간과 MCP 서버 시작 시간은 각각 5회 측정했습니다. MCP 호출은 회차마다 2회 예열한 뒤 10회씩, 언어별로 총 50회 측정했습니다. 외부 시세 조회와 AI 모델의 응답 시간은 제외했습니다.

### 재현 명령

모듈 폴더에서 [테스트 케이스](../tests/cases.json)를 실행한 뒤 두 구현에 [같은 합성 데이터](../bench/workload.py)를 넣어 측정합니다. Windows에서 MCP 서버의 메모리를 측정하려면 psutil이 필요합니다. Linux에서 CLI의 메모리는 GNU time으로 측정합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
python tests/check.py
python bench/compare.py --calls 10 --rounds 5 --warmup 2
```

## 공식 문서

[국내주식 신용잔고 일별 조회](https://developers.hanaw.com/apis/domestic-stock/credit/get-credit-balance-daily) · [국내주식 대차거래 일별 조회](https://developers.hanaw.com/apis/domestic-stock/credit/get-securities-lending-daily)
