# 10 · 프로그램매매가 누적 순매도에 진입한 시점 · Rust

종목별 프로그램매매가 장중 누적 순매수에서 누적 순매도로 돌아선 시각을 찾습니다. 전환 직전과 직후의 순매수 대금도 함께 표시합니다.

[계산식과 해석](../README.md) · [실행 코드](src/main.rs) · [계산 로직과 공식 필드 설명](src/logic.rs) · [Python 구현](../python/README.md)

## CLI

`10-program-reversal` 폴더에서 Rust 1.91 이상과 Cargo로 빌드하세요. 컴파일할 때 [입력 스키마](../contract.json)와 [합성 데이터](../sample.json)를 바이너리에 포함하므로 두 파일 중 하나라도 수정했다면 다시 빌드해야 합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
./rust/target/release/hana-program-reversal
./rust/target/release/hana-program-reversal --input example.json
```

Windows에서는 실행 파일 이름에 `.exe`를 붙이세요. `CARGO_TARGET_DIR`을 지정했다면 해당 경로 아래 `release` 폴더에 바이너리가 생성됩니다.

입력 파일을 생략하면 기본값으로 계산합니다.

**[예시 입력](../example.json)으로 실행한 결과**

표시 건수를 한 건으로 제한하면 `events`에는 첫 전환만 남습니다. 전체 전환 횟수는 `count=2`로 유지됩니다.

`--input -`를 지정하면 표준 입력에서 JSON 객체 하나를 읽습니다. 기본 데이터로 계산한 응답에는 `source=sample`, 직접 전달한 `data`로 계산한 응답에는 `source=replay`가 표시됩니다.

## 로컬 MCP

```sh
./rust/target/release/hana-program-reversal --mcp
```

[클라이언트 등록](../../docs/mcp-clients.md)과 초기화를 마친 뒤 `hana_program_reversal` 도구를 호출하세요. stdio로 JSON-RPC 요청 한 줄을 보냅니다. `arguments`에는 [예시 입력](../example.json)을 그대로 넣었습니다.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"hana_program_reversal","arguments":{"limit":1}}}
```

호출에 성공하면 `result.isError=false`이고 `result.structuredContent`에 CLI와 같은 JSON 객체가 담깁니다. [호출 순서와 오류 처리](../../docs/interfaces.md)

## 요청 파라미터

| 파라미터 | JSON 타입 | 기본값 | 허용 범위와 의미 |
| --- | --- | --- |
| `symbol` | string | `"005930"` | 국내주식 종목코드 6자리 |
| `exchange` | string | `"SOR"` | `SOR` · `NXT`. 프로그램매매 조회 시장 |
| `limit` | integer | `5` | `1` 이상 `50` 이하. 시간순으로 표시할 최대 전환 건수 |
| `row_limit` | integer | `100` | `2` 이상 `2000` 이하. 서버에서 받을 최대 행 수입니다. 조회한 범위 안에서만 계산합니다. |
| `same_second` | string | `"skip"` | 같은 초에 여러 행이 있으면 `skip`은 해당 초를 제외하고, `reject`는 오류를 반환합니다. |

`data[종목코드][]`의 `time`과 `total_net_buy_amount`를 읽습니다. `row_limit`은 서버에서 가져올 행 수이고 `limit`은 결과에 표시할 전환 수입니다.

`same_second=skip`이면 같은 초에 속한 중복 행을 모두 제외하고 직전 부호도 초기화합니다. 제외 구간을 건너뛰어 전환을 판정하지 않습니다. `reject`를 지정하면 중복 시각을 발견하는 즉시 `invalid_time`을 반환합니다.

## 응답 필드

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `rows[].count` | integer · 회 | 관측 범위의 전체 전환 수 |
| `rows[].events[].time` | string · KST | 음수로 바뀐 첫 관측 시각. 직전 시각은 `previous_time` |
| `rows[].events[].before_krw` | integer · 원 | 전환 직전 누적값. 전환 후는 `after_krw` |
| `rows[].usable_seconds` | integer · 개 | 한 건만 관측된 시각 수 |
| `rows[].ambiguous_seconds` | integer · 개 | 여러 행이 겹친 초의 수 |
| `rows[].skipped_rows` | integer · 행 | 시각 중복으로 제외한 전체 행 수 |

### 결과 검산

`limit=1`로 실행하면 `events` 배열 길이는 1이지만 전체 전환 건수인 `count`는 2입니다.

전환 시각은 조회한 시계열에서 부호가 바뀐 것을 처음 확인한 시각입니다. 실제 체결 순서나 정확한 전환 순간은 알 수 없습니다. 조회 범위보다 앞서 발생한 전환도 집계에서 빠집니다.

## 시세 조회

주식용 액세스 토큰은 조회할 프로세스의 환경 변수 `HANA_ACCESS_TOKEN`으로만 전달하세요. 모듈 폴더에서 CLI 또는 MCP 서버를 실행합니다. 기본 설정에서는 외부 API를 호출하지 않습니다.

```sh
./rust/target/release/hana-program-reversal --allow-live --input live.example.json
./rust/target/release/hana-program-reversal --allow-live --mcp
```

MCP 서버를 조회 모드로 시작해도 [요청 인수](../live.example.json)에 `live=true`를 지정해야 시세를 조회합니다. 성공하면 응답에 `source=live`가 표시됩니다. 토큰은 JSON 인수나 프롬프트에 넣지 마세요. [조회 조건과 오류 처리](../../docs/interfaces.md#시세-조회)

## 응답 검증

60행 중 동일한 초에 여러 건이 기록된 36행을 제외했습니다. 순서를 확인할 수 있는 24개 시각에서는 누적 순매도 전환이 없었습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](../live.example.json) · [전체 검증 결과](../../docs/results.md#응답-검증)

## Python과 Rust 성능 비교

100종목 × 1,000시점 · 합성 데이터 4,740,110바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](../bench/result.json) · [측정 방법](../../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 434.016 | 59.88 | 77.499 | 269.361 | 476.041 | 3.5 | 65.02 | 48,628 |
| Rust | 233.439 | 83.38 | 2.209 | 125.641 | 206.798 | 7.6 | 88.34 | 48,628 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.47배, 최대 RSS는 1.36배였습니다.

AMD Ryzen 5 3600 · Docker Linux x86_64 · CPU 4개 한도 · 메모리 5 GiB · Python 3.11.2 · rustc 1.91.1 release

CLI 실행 시간과 MCP 서버 시작 시간은 각각 5회 측정했습니다. MCP 호출은 회차마다 20회 예열한 뒤 8회씩, 언어별로 총 40회 측정했습니다. 외부 시세 조회와 AI 모델의 응답 시간은 제외했습니다.

### 재현 명령

모듈 폴더에서 [테스트 케이스](../tests/cases.json)를 실행한 뒤 두 구현에 [같은 합성 데이터](../bench/workload.py)를 넣어 측정합니다. Windows에서 MCP 서버의 메모리를 측정하려면 psutil이 필요합니다. Linux에서 CLI의 메모리는 GNU time으로 측정합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
python tests/check.py
python bench/compare.py --calls 8 --rounds 5 --warmup 20
```

## 공식 문서

[국내주식 프로그램매매 시간대별 조회](https://developers.hanaw.com/apis/domestic-stock/quotes/get-program-trade-intraday)
