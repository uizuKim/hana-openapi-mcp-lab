# 15 · CME 선물 월물별 최종거래일과 틱 가치 · Rust

CME 선물의 월물별 최종거래일과 한국 시각 기준 거래시간, 한 틱의 금액을 비교합니다.

[계산식과 해석](../README.md) · [실행 코드](src/main.rs) · [계산 로직과 공식 필드 설명](src/logic.rs) · [Python 구현](../python/README.md)

## CLI

`15-futures-expiry` 폴더에서 Rust 1.91 이상과 Cargo로 빌드하세요. 컴파일할 때 [입력 스키마](../contract.json)와 [합성 데이터](../sample.json)를 바이너리에 포함하므로 두 파일 중 하나라도 수정했다면 다시 빌드해야 합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
./rust/target/release/hana-futures-expiry
./rust/target/release/hana-futures-expiry --input example.json
```

Windows에서는 실행 파일 이름에 `.exe`를 붙이세요. `CARGO_TARGET_DIR`을 지정했다면 해당 경로 아래 `release` 폴더에 바이너리가 생성됩니다.

입력 파일을 생략하면 기본값으로 계산합니다.

**[예시 입력](../example.json)으로 실행한 결과**

ES로 시작하는 목록의 첫 월물인 ESM7만 조회합니다. 만기가 더 가까운 ESH7은 목록에서 두 번째이므로 빠집니다. `contracts`는 1건, `omitted`는 2건입니다.

`--input -`를 지정하면 표준 입력에서 JSON 객체 하나를 읽습니다. 기본 데이터로 계산한 응답에는 `source=sample`, 직접 전달한 `data`로 계산한 응답에는 `source=replay`가 표시됩니다.

## 로컬 MCP

```sh
./rust/target/release/hana-futures-expiry --mcp
```

[클라이언트 등록](../../docs/mcp-clients.md)과 초기화를 마친 뒤 `hana_futures_expiry` 도구를 호출하세요. stdio로 JSON-RPC 요청 한 줄을 보냅니다. `arguments`에는 [예시 입력](../example.json)을 그대로 넣었습니다.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"hana_futures_expiry","arguments":{"prefix":"ES","limit":1}}}
```

호출에 성공하면 `result.isError=false`이고 `result.structuredContent`에 CLI와 같은 JSON 객체가 담깁니다. [호출 순서와 오류 처리](../../docs/interfaces.md)

## 요청 파라미터

| 파라미터 | JSON 타입 | 기본값 | 허용 범위와 의미 |
| --- | --- | --- |
| `prefix` | string | `"ES"` | 시세용 표준종목코드의 접두어. `*`로 전체 목록 선택 |
| `limit` | integer | `5` | `1` 이상 `20` 이하. 목록에서 조회할 최대 월물 수 |

`data.symbols[].standard_symbol`을 키로 `data.contracts[코드]`를 조회합니다. 거래시간은 `start_time_2`와 `end_time_2`를 쓰며 잔존일 수는 `remaining_days`를 그대로 읽습니다.

`prefix=*`로 지정하면 전체 목록을 대상으로 삼습니다. `missing`에는 조회했지만 거래조건을 받지 못한 코드를 담고 `omitted`에는 한도를 넘어 조회하지 않은 후보 수를 기록합니다. 시세용 코드로 주문용 코드를 추정하지 않습니다.

## 응답 필드

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `contracts[].standard_symbol` | string | 시세 조회용 표준종목코드 |
| `contracts[].last_trading_date` | string · YYYYMMDD | 월물의 최종거래일 |
| `contracts[].days_left` | integer · 일 | 서버가 제공한 잔존일 수 |
| `contracts[].start_kst` | string · HHMMSS | 한국 거래 시작 시각. 종료 시각은 `end_kst` |
| `contracts[].overnight` | boolean | 종료 시각이 시작 시각보다 이른 경우 참 |
| `contracts[].tick_value` | string · 표시 통화 | `currency` 기준 틱 가치. 원문의 소수 자릿수를 유지 |
| `missing[]` | string | 거래조건을 확보하지 못한 코드 |
| `omitted` | integer · 개 | 조회 한도 때문에 선택하지 않은 후보 수 |

### 결과 검산

기본 데이터는 3월물, 6월물 순으로 정렬됩니다. `limit=1`이면 `omitted`는 2입니다. 조회하지 않은 월물은 `missing`에 포함되지 않습니다.

조회 건수를 먼저 제한하면 만기가 가장 가까운 월물이 빠질 수 있습니다. 최종거래일과 증권사의 거래 제한 시각도 다를 수 있습니다. 틱 가치를 비교할 때는 통화와 계약 수를 함께 확인하세요.

## 시세 조회

해외파생용 액세스 토큰은 조회할 프로세스의 환경 변수 `HANA_ACCESS_TOKEN`으로만 전달하세요. 모듈 폴더에서 CLI 또는 MCP 서버를 실행합니다. 기본 설정에서는 외부 API를 호출하지 않습니다.

```sh
./rust/target/release/hana-futures-expiry --allow-live --input live.example.json
./rust/target/release/hana-futures-expiry --allow-live --mcp
```

MCP 서버를 조회 모드로 시작해도 [요청 인수](../live.example.json)에 `live=true`를 지정해야 시세를 조회합니다. 성공하면 응답에 `source=live`가 표시됩니다. 토큰은 JSON 인수나 프롬프트에 넣지 마세요. [조회 조건과 오류 처리](../../docs/interfaces.md#시세-조회)

## 응답 검증

시세용 표준종목코드로 두 계약을 조회해 각 월물의 최종거래일과 틱 가치를 확인했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](../live.example.json) · [전체 검증 결과](../../docs/results.md#응답-검증)

## Python과 Rust 성능 비교

월물 후보 1,000개 · 합성 데이터 195,047바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](../bench/result.json) · [측정 방법](../../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 61.625 | 21.12 | 55.542 | 2.134 | 3.501 | 423.1 | 21.38 | 3,460 |
| Rust | 5.272 | 4.62 | 1.552 | 2.175 | 3.451 | 392.5 | 5.01 | 3,460 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 1.02배, 최대 RSS는 0.23배였습니다.

AMD Ryzen 5 3600 · Docker Linux x86_64 · CPU 4개 한도 · 메모리 5 GiB · Python 3.11.2 · rustc 1.91.1 release

CLI 실행 시간과 MCP 서버 시작 시간은 각각 5회 측정했습니다. MCP 호출은 회차마다 20회 예열한 뒤 25회씩, 언어별로 총 125회 측정했습니다. 외부 시세 조회와 AI 모델의 응답 시간은 제외했습니다.

### 재현 명령

모듈 폴더에서 [테스트 케이스](../tests/cases.json)를 실행한 뒤 두 구현에 [같은 합성 데이터](../bench/workload.py)를 넣어 측정합니다. Windows에서 MCP 서버의 메모리를 측정하려면 psutil이 필요합니다. Linux에서 CLI의 메모리는 GNU time으로 측정합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
python tests/check.py
python bench/compare.py --calls 25 --rounds 5 --warmup 20
```

## 공식 문서

[해외선물옵션 거래소별 종목 조회](https://developers.hanaw.com/apis/overseas-derivatives/products/get-symbol-by-exchange) · [해외선물옵션 거래조건 조회](https://developers.hanaw.com/apis/overseas-derivatives/products/get-contract)
