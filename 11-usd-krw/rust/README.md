# 11 · 미국 주식의 달러·원화 기준 등락률과 방향 비교 · Rust

미국 주식이 달러로는 올랐는데 원화로 환산하면 내린 경우를 찾습니다. 달러로 내리고 원화로 오른 종목도 함께 추립니다.

[계산식과 해석](../README.md) · [실행 코드](src/main.rs) · [계산 로직과 공식 필드 설명](src/logic.rs) · [Python 구현](../python/README.md)

## CLI

`11-usd-krw` 폴더에서 Rust 1.91 이상과 Cargo로 빌드하세요. 컴파일할 때 [입력 스키마](../contract.json)와 [합성 데이터](../sample.json)를 바이너리에 포함하므로 두 파일 중 하나라도 수정했다면 다시 빌드해야 합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
./rust/target/release/hana-usd-krw
./rust/target/release/hana-usd-krw --input example.json
```

Windows에서는 실행 파일 이름에 `.exe`를 붙이세요. `CARGO_TARGET_DIR`을 지정했다면 해당 경로 아래 `release` 폴더에 바이너리가 생성됩니다.

입력 파일을 생략하면 기본값으로 계산합니다.

**[예시 입력](../example.json)으로 실행한 결과**

지연 시세 시장 코드 `DN`에서 AAPL만 비교하면 `gap_pp=-1.5`, `reversed=true`가 나옵니다.

`--input -`를 지정하면 표준 입력에서 JSON 객체 하나를 읽습니다. 기본 데이터로 계산한 응답에는 `source=sample`, 직접 전달한 `data`로 계산한 응답에는 `source=replay`가 표시됩니다.

## 로컬 MCP

```sh
./rust/target/release/hana-usd-krw --mcp
```

[클라이언트 등록](../../docs/mcp-clients.md)과 초기화를 마친 뒤 `hana_usd_krw` 도구를 호출하세요. stdio로 JSON-RPC 요청 한 줄을 보냅니다. `arguments`에는 [예시 입력](../example.json)을 그대로 넣었습니다.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"hana_usd_krw","arguments":{"market_code":"DN","symbols":["AAPL"]}}}
```

호출에 성공하면 `result.isError=false`이고 `result.structuredContent`에 CLI와 같은 JSON 객체가 담깁니다. [호출 순서와 오류 처리](../../docs/interfaces.md)

## 요청 파라미터

| 파라미터 | JSON 타입 | 기본값 | 허용 범위와 의미 |
| --- | --- | --- |
| `symbols` | array[string] | `["AAPL","NVDA"]` | 1~100개. 종목코드 배열. 중복은 첫 항목만 처리합니다. |
| `market_code` | string | `"DN"` | `DN` · `DY` · `DA` · `NS` · `YS` · `AS`. 미국 시장 코드. D로 시작하면 지연 시세입니다. |

`data[티커].local.change_rate`와 `krw.converted_current_price_change_rate`를 비교합니다. 환율은 `krw.exchange_rate`에서 읽고 시장 코드와 현지 통화를 확인합니다.

요청한 `market_code`와 응답의 시장 코드가 다르거나 현지 통화가 USD가 아니면 `inconsistent_symbol`로 분류해 제외합니다. D로 시작하는 시장 코드는 지연 시세로 표시합니다.

## 응답 필드

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `rows[].usd_pct` | number · % | 달러 기준 전일 대비 등락률 |
| `rows[].krw_pct` | number · % | 원화 환산 전일 대비 등락률 |
| `rows[].gap_pp` | number · %p | 원화 등락률에서 달러 등락률을 뺀 값 |
| `rows[].reversed` | boolean | 상승·하락 방향이 서로 다르면 참 |
| `rows[].fx` | number · 원/달러 | 원화 환산 응답에 포함된 환율 |
| `rows[].session` | string | 달러 시세의 장 운영 구간 코드 |
| `rows[].read_utc` | array · UTC | 달러·원화 순으로 기록한 수신 시각. 자료에 없으면 각 원소는 `null` |
| `delayed` | boolean | 시장 코드가 지연 시세에 해당하는지 표시 |

### 결과 검산

AAPL의 `gap_pp`는 −1.5이고 `reversed`는 `true`입니다. 한쪽 등락률을 0으로 바꾸면 `false`가 됩니다.

두 시세를 순차 조회하므로 수신 시각이 다를 수 있습니다. `delayed`와 `read_utc`도 함께 확인하세요. 등락률 차이만으로 환율 기여분을 분리하거나 개인의 환차손익을 계산할 수 없습니다.

## 시세 조회

주식용 액세스 토큰은 조회할 프로세스의 환경 변수 `HANA_ACCESS_TOKEN`으로만 전달하세요. 모듈 폴더에서 CLI 또는 MCP 서버를 실행합니다. 기본 설정에서는 외부 API를 호출하지 않습니다.

```sh
./rust/target/release/hana-usd-krw --allow-live --input live.example.json
./rust/target/release/hana-usd-krw --allow-live --mcp
```

MCP 서버를 조회 모드로 시작해도 [요청 인수](../live.example.json)에 `live=true`를 지정해야 시세를 조회합니다. 성공하면 응답에 `source=live`가 표시됩니다. 토큰은 JSON 인수나 프롬프트에 넣지 마세요. [조회 조건과 오류 처리](../../docs/interfaces.md#시세-조회)

## 응답 검증

한 종목의 달러 기준 등락률과 원화 환산 등락률을 대조했습니다. 요청마다 달라지는 수신 시각 `read_utc`는 구현 간 비교에서 제외했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](../live.example.json) · [전체 검증 결과](../../docs/results.md#응답-검증)

## Python과 Rust 성능 비교

미국 주식 100종목 · 합성 데이터 23,602바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](../bench/result.json) · [측정 방법](../../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 83.870 | 19.88 | 59.654 | 1.831 | 2.855 | 484.8 | 20.14 | 12,766 |
| Rust | 3.310 | 3.12 | 1.561 | 1.005 | 1.644 | 900.5 | 3.27 | 12,766 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.55배, 최대 RSS는 0.16배였습니다.

AMD Ryzen 5 3600 · Docker Linux x86_64 · CPU 4개 한도 · 메모리 5 GiB · Python 3.11.2 · rustc 1.91.1 release

CLI 실행 시간과 MCP 서버 시작 시간은 각각 5회 측정했습니다. MCP 호출은 회차마다 20회 예열한 뒤 200회씩, 언어별로 총 1,000회 측정했습니다. 외부 시세 조회와 AI 모델의 응답 시간은 제외했습니다.

### 재현 명령

모듈 폴더에서 [테스트 케이스](../tests/cases.json)를 실행한 뒤 두 구현에 [같은 합성 데이터](../bench/workload.py)를 넣어 측정합니다. Windows에서 MCP 서버의 메모리를 측정하려면 psutil이 필요합니다. Linux에서 CLI의 메모리는 GNU time으로 측정합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
python tests/check.py
python bench/compare.py --calls 200 --rounds 5 --warmup 20
```

## 공식 문서

[해외주식 현재가 조회](https://developers.hanaw.com/apis/overseas-stock/quotes/get-quote) · [해외주식 원화환산 시세 조회](https://developers.hanaw.com/apis/overseas-stock/quotes/get-quote-krw)
