# 17 · 실시간 시세 구독 한도와 WebSocket 연결별 배정 · Rust

관심 종목의 체결과 호가를 구독하려면 WebSocket 연결이 몇 개 필요한지 계산합니다. 가용 연결에 배정하지 못한 구독 건수도 확인할 수 있습니다.

[계산식과 해석](../README.md) · [실행 코드](src/main.rs) · [계산 로직과 공식 필드 설명](src/logic.rs) · [Python 구현](../python/README.md)

## CLI

`17-subscription-budget` 폴더에서 Rust 1.91 이상과 Cargo로 빌드하세요. 컴파일할 때 [입력 스키마](../contract.json)와 [합성 데이터](../sample.json)를 바이너리에 포함하므로 두 파일 중 하나라도 수정했다면 다시 빌드해야 합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
./rust/target/release/hana-subscription-budget
./rust/target/release/hana-subscription-budget --input example.json
```

Windows에서는 실행 파일 이름에 `.exe`를 붙이세요. `CARGO_TARGET_DIR`을 지정했다면 해당 경로 아래 `release` 폴더에 바이너리가 생성됩니다.

입력 파일을 생략하면 기본값으로 계산합니다.

**[예시 입력](../example.json)으로 실행한 결과**

두 채널에 중복 종목 하나를 넣으면 구독 조합 2건이 중복됩니다. 이를 뺀 4건을 연결 하나에 배정합니다.

`--input -`를 지정하면 표준 입력에서 JSON 객체 하나를 읽습니다. 기본 데이터로 계산한 응답에는 `source=sample`, 직접 전달한 `data`로 계산한 응답에는 `source=replay`가 표시됩니다.

## 로컬 MCP

```sh
./rust/target/release/hana-subscription-budget --mcp
```

[클라이언트 등록](../../docs/mcp-clients.md)과 초기화를 마친 뒤 `hana_subscription_budget` 도구를 호출하세요. stdio로 JSON-RPC 요청 한 줄을 보냅니다. `arguments`에는 [예시 입력](../example.json)을 그대로 넣었습니다.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"hana_subscription_budget","arguments":{"symbols":["005930","000660","005930"],"channels":["domestic.stocks.trades.krx","domestic.stocks.orderbook.krx"]}}}
```

호출에 성공하면 `result.isError=false`이고 `result.structuredContent`에 CLI와 같은 JSON 객체가 담깁니다. [호출 순서와 오류 처리](../../docs/interfaces.md)

## 요청 파라미터

| 파라미터 | JSON 타입 | 기본값 | 허용 범위와 의미 |
| --- | --- | --- |
| `symbols` | array[string] | 합성 코드 20개 | 1~120개. 종목코드 배열. 중복은 첫 항목만 처리합니다. |
| `channels` | array[string] | KRX 체결·호가 | 1~12개. 채널 식별자는 [입력 명세](../contract.json)를 참고하세요. KRX 체결·호가와 NXT 호가를 지원합니다. |
| `available_connections` | integer | `2` | `0` 이상 `2` 이하. 같은 App Key에서 다른 프로그램이 쓰는 연결을 제외한 빈 연결 수 |
| `show` | integer | `3` | `1` 이상 `100` 이하. 배치 입력에서 상세 결과를 표시할 최대 계획 수 |

단일 계획은 `symbols`와 `channels`를 씁니다. 여러 계획을 비교할 때는 `data.plans[]`에 두 배열을 담은 객체를 최대 10,000개까지 넣습니다. 빈 목록은 허용하지 않습니다. `available_connections`는 모든 계획에 공통으로 적용합니다.

`show`는 상세 내역을 표시할 계획 수만 제한합니다. `checked`와 `overflow`는 전체 계획을 기준으로 계산합니다. 계산 과정에서 연결을 열거나 메시지를 보내지 않으므로 토큰이 필요 없습니다.

## 응답 필드

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `checked` | integer · 개 | 검사한 계획 수 |
| `overflow` | integer · 개 | 미배정 구독이 있는 계획 수 |
| `plans[].subscriptions` | integer · 건 | 종목과 채널을 조합한 고유 구독 수 |
| `plans[].deduplicated` | integer · 건 | 중복 제거로 줄어든 조합 수 |
| `plans[].required_connections` | integer · 개 | 모든 조합에 필요한 연결 수 |
| `plans[].fits` | boolean | 모든 구독을 배정할 수 있으면 참 |
| `plans[].unassigned` | integer · 건 | 한도 밖에 남은 구독 수 |
| `plans[].connections[].used` | integer · 건 | 해당 연결에 배정한 구독 수 |
| `plans[].connections[].messages[].send_after_ms` | integer · ms | 해당 연결의 첫 메시지를 기준으로 한 전송 예정 시점 |

### 결과 검산

기본값으로 계산하면 연결별 구독 건수는 30건과 10건입니다. `example.json`에서는 중복 2건을 제외한 4건만 배정합니다.

기본 계산은 App Key당 연결 2개, 연결당 구독 30건과 초당 메시지 2건을 가정합니다. 550ms는 이 모듈에서 정한 전송 간격입니다. 다른 프로그램이 사용 중인 연결은 가용 연결 수에서 빼야 합니다. 실제 수신 여부는 구독 후 시세 메시지로 확인해야 합니다.

## 검증 기록

외부 API를 호출하지 않고 종목과 채널의 조합 수, 연결별 배정 건수와 한도 초과 여부를 검증했습니다.

[전체 검증 결과](../../docs/results.md#응답-검증)

## Python과 Rust 성능 비교

구독 계획 1,000개. 29·30·31·59·60·61건과 중복 조합 포함 · 합성 데이터 484,232바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](../bench/result.json) · [측정 방법](../../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 50.470 | 16.88 | 29.259 | 13.490 | 15.358 | 73.0 | 18.14 | 1,631 |
| Rust | 19.308 | 6.38 | 1.233 | 14.692 | 18.596 | 65.3 | 6.79 | 1,631 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 1.09배, 최대 RSS는 0.37배였습니다.

AMD Ryzen 5 3600 · Docker Linux x86_64 · CPU 4개 한도 · 메모리 5 GiB · Python 3.11.2 · rustc 1.91.1 release

CLI 실행 시간과 MCP 서버 시작 시간은 각각 5회 측정했습니다. MCP 호출은 회차마다 2회 예열한 뒤 8회씩, 언어별로 총 40회 측정했습니다. 외부 시세 조회와 AI 모델의 응답 시간은 제외했습니다.

### 재현 명령

모듈 폴더에서 [테스트 케이스](../tests/cases.json)를 실행한 뒤 두 구현에 [같은 합성 데이터](../bench/workload.py)를 넣어 측정합니다. Windows에서 MCP 서버의 메모리를 측정하려면 psutil이 필요합니다. Linux에서 CLI의 메모리는 GNU time으로 측정합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
python tests/check.py
python bench/compare.py --calls 8 --rounds 5 --warmup 2
```

## 공식 문서

[요청 한도](https://developers.hanaw.com/apis/rate-limit) · [실시간 API 사용 안내](https://developers.hanaw.com/apis/websocket-guide) · [국내주식 실시간 체결 구독 한국거래소(KRX)](https://developers.hanaw.com/apis/domestic-stock/websocket/trades/krx) · [국내주식 실시간 호가 구독 한국거래소(KRX)](https://developers.hanaw.com/apis/domestic-stock/websocket/orderbook/krx) · [국내주식 실시간 호가 구독 대체거래소(NXT)](https://developers.hanaw.com/apis/domestic-stock/websocket/orderbook/nxt)
