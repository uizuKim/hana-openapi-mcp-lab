# 18 · KRX·NXT 최우선 매도호가의 시차와 가격 차이 · Rust

같은 종목의 KRX와 NXT 매도 1호가가 얼마씩 차이 나는지 비교합니다. 장 운영 구간이 같고 호가 접수 시차가 허용 범위 안에 있을 때만 가격 차이를 계산합니다.

[계산식과 해석](../README.md) · [실행 코드](src/main.rs) · [계산 로직과 공식 필드 설명](src/logic.rs) · [Python 구현](../python/README.md)

## CLI

`18-venue-asks` 폴더에서 Rust 1.91 이상과 Cargo로 빌드하세요. 컴파일할 때 [입력 스키마](../contract.json)와 [합성 데이터](../sample.json)를 바이너리에 포함하므로 두 파일 중 하나라도 수정했다면 다시 빌드해야 합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
./rust/target/release/hana-venue-asks
./rust/target/release/hana-venue-asks --input example.json
```

Windows에서는 실행 파일 이름에 `.exe`를 붙이세요. `CARGO_TARGET_DIR`을 지정했다면 해당 경로 아래 `release` 폴더에 바이너리가 생성됩니다.

입력 파일을 생략하면 기본값으로 계산합니다.

**[예시 입력](../example.json)으로 실행한 결과**

접수 시각이 같은 초인 호가만 비교하도록 설정하면 조건을 충족하는 호가 쌍이 없습니다. 결과는 `comparable=0`, `last_comparable=null`입니다.

`--input -`를 지정하면 표준 입력에서 JSON 객체 하나를 읽습니다. 기본 데이터로 계산한 응답에는 `source=sample`, 직접 전달한 `data`로 계산한 응답에는 `source=replay`가 표시됩니다.

## 로컬 MCP

```sh
./rust/target/release/hana-venue-asks --mcp
```

[클라이언트 등록](../../docs/mcp-clients.md)과 초기화를 마친 뒤 `hana_venue_asks` 도구를 호출하세요. stdio로 JSON-RPC 요청 한 줄을 보냅니다. `arguments`에는 [예시 입력](../example.json)을 그대로 넣었습니다.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"hana_venue_asks","arguments":{"max_skew_seconds":0}}}
```

호출에 성공하면 `result.isError=false`이고 `result.structuredContent`에 CLI와 같은 JSON 객체가 담깁니다. [호출 순서와 오류 처리](../../docs/interfaces.md)

## 요청 파라미터

| 파라미터 | JSON 타입 | 기본값 | 허용 범위와 의미 |
| --- | --- | --- |
| `symbol` | string | `"005930"` | 국내주식 종목코드 6자리 |
| `max_skew_seconds` | integer | `2` | `0` 이상 `60` 이하. 허용할 최대 호가 접수 시차(초) |
| `capture_seconds` | integer | `5` | `1` 이상 `60` 이하. 실시간 관찰 시간(초) |

`data.frames[]`를 수신 순서대로 읽습니다. `domestic.stocks.orderbook.krx`와 `domestic.stocks.orderbook.nxt`의 `data.quote_received_time`, `market_session`, `ask_price_1`을 비교합니다.

같은 거래소에서 직전 호가보다 접수 시각이 이른 메시지는 제외합니다. 접수 시각이 초 단위로 같으면 후속 호가도 반영합니다. 한쪽 호가 누락, 0원 호가, 장 구간 불일치와 시차 초과는 따로 구분합니다. 유효한 시세 메시지가 없으면 `no_frames`를 반환합니다.

## 응답 필드

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `latest.status` | string | `comparable`, `missing_krx`, `missing_nxt`, `no_ask`, `session_mismatch`, `stale` |
| `latest.skew_seconds` | integer · 초 | 두 시장의 호가 접수 시차. 두 시각이 있어야 표시 |
| `latest.krx_minus_nxt_krw` | integer · 원 | 비교 가능한 경우에만 표시하는 가격 차이 |
| `last_comparable` | object 또는 null | 마지막으로 비교에 성공한 호가 쌍. 없으면 `null` |
| `comparable` | integer · 회 | 조건을 통과한 비교 횟수 |
| `time_reversals` | integer · 건 | 호가 접수 시각이 역전돼 제외한 메시지 수 |
| `outside_tolerance` | integer · 회 | 시차 초과로 비교를 보류한 횟수 |

### 결과 검산

허용 시차를 0초로 줄이면 `comparable=0`이고 `last_comparable=null`입니다. 비교할 호가 쌍이 없어 가격 차이를 0원으로 표시하지 않습니다.

가격 차이가 양수면 KRX 매도호가가 그만큼 높습니다. 매수호가, 호가 잔량, 주문 도달 시간과 거래비용은 계산에 포함하지 않습니다. 이 차이만으로 체결 가능 수량이나 차익을 추정할 수 없습니다.

## 시세 조회

주식용 액세스 토큰은 조회할 프로세스의 환경 변수 `HANA_ACCESS_TOKEN`으로만 전달하세요. 모듈 폴더에서 CLI 또는 MCP 서버를 실행합니다. 기본 설정에서는 외부 API를 호출하지 않습니다.

```sh
./rust/target/release/hana-venue-asks --allow-live --input live.example.json
./rust/target/release/hana-venue-asks --allow-live --mcp
```

MCP 서버를 조회 모드로 시작해도 [요청 인수](../live.example.json)에 `live=true`를 지정해야 시세를 조회합니다. 성공하면 응답에 `source=live`가 표시됩니다. 토큰은 JSON 인수나 프롬프트에 넣지 마세요. [조회 조건과 오류 처리](../../docs/interfaces.md#시세-조회)

## 응답 검증

삼성전자(005930)의 매도 1호가를 시간대별로 5초씩 네 차례 관측했습니다. 각 관측 자료를 Python과 Rust의 CLI·MCP에서 다시 계산한 결과가 모두 일치했습니다.

| 2026년 12월 29일 (KST) | KRX 수신 | NXT 수신 | 비교 가능 | 판정 |
| --- | ---: | ---: | ---: | --- |
| 08:04 | 0건 | 59건 | 0회 | KRX 호가가 없어 `missing_krx` 반환 |
| 09:05 | 64건 | 60건 | 115회 | 장 운영 구간 일치, 접수 시차 2초 이내 |

비교 횟수는 호가가 갱신될 때마다 두 시장의 최신 호가를 대조한 횟수입니다. 가격이 바뀌지 않아도 비교 조건을 충족하면 한 번으로 셉니다.

**2026년 12월 28일**  장 마감 후 5초 동안 대상 종목의 호가가 들어오지 않아 `no_frames`를 반환했습니다. 이 구간에서는 두 시장의 호가 차이를 계산할 수 없었습니다.

[조회 인수](../live.example.json) · [전체 검증 결과](../../docs/results.md#응답-검증)

## Python과 Rust 성능 비교

같은 거래일의 호가 프레임 100,000건 · 합성 데이터 16,300,021바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](../bench/result.json) · [측정 방법](../../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 491.510 | 119.62 | 31.049 | 439.237 | 693.759 | 2.0 | 134.75 | 476 |
| Rust | 300.860 | 184.12 | 1.532 | 204.642 | 232.581 | 4.8 | 185.83 | 476 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.47배, 최대 RSS는 1.38배였습니다.

AMD Ryzen 5 3600 · Docker Linux x86_64 · CPU 4개 한도 · 메모리 5 GiB · Python 3.11.2 · rustc 1.91.1 release

CLI 실행 시간과 MCP 서버 시작 시간은 각각 5회 측정했습니다. MCP 호출은 회차마다 2회 예열한 뒤 4회씩, 언어별로 총 20회 측정했습니다. 외부 시세 조회와 AI 모델의 응답 시간은 제외했습니다.

### 재현 명령

모듈 폴더에서 [테스트 케이스](../tests/cases.json)를 실행한 뒤 두 구현에 [같은 합성 데이터](../bench/workload.py)를 넣어 측정합니다. Windows에서 MCP 서버의 메모리를 측정하려면 psutil이 필요합니다. Linux에서 CLI의 메모리는 GNU time으로 측정합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
python tests/check.py
python bench/compare.py --calls 4 --rounds 5 --warmup 2
```

## 공식 문서

[국내주식 실시간 호가 구독 한국거래소(KRX)](https://developers.hanaw.com/apis/domestic-stock/websocket/orderbook/krx) · [국내주식 실시간 호가 구독 대체거래소(NXT)](https://developers.hanaw.com/apis/domestic-stock/websocket/orderbook/nxt) · [실시간 API 사용 안내](https://developers.hanaw.com/apis/websocket-guide)
