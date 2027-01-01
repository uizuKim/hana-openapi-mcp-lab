# 13 · 코스피200 선물 주간·야간 거래량과 미결제약정 증감 · Rust

같은 월물의 선물을 주간과 야간으로 나눠 거래량과 미결제약정 증감을 비교합니다.

[계산식과 해석](../README.md) · [실행 코드](src/main.rs) · [계산 로직과 공식 필드 설명](src/logic.rs) · [Python 구현](../python/README.md)

## CLI

`13-futures-sessions` 폴더에서 Rust 1.91 이상과 Cargo로 빌드하세요. 컴파일할 때 [입력 스키마](../contract.json)와 [합성 데이터](../sample.json)를 바이너리에 포함하므로 두 파일 중 하나라도 수정했다면 다시 빌드해야 합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
./rust/target/release/hana-futures-sessions
./rust/target/release/hana-futures-sessions --input example.json
```

Windows에서는 실행 파일 이름에 `.exe`를 붙이세요. `CARGO_TARGET_DIR`을 지정했다면 해당 경로 아래 `release` 폴더에 바이너리가 생성됩니다.

입력 파일을 생략하면 기본값으로 계산합니다.

**[예시 입력](../example.json)으로 실행한 결과**

한국 달력 날짜를 기준으로 자정 전후의 야간 분봉을 이으면 거래량은 55계약이고 미결제약정 증감은 `oi_delta=-5`입니다.

`--input -`를 지정하면 표준 입력에서 JSON 객체 하나를 읽습니다. 기본 데이터로 계산한 응답에는 `source=sample`, 직접 전달한 `data`로 계산한 응답에는 `source=replay`가 표시됩니다.

## 로컬 MCP

```sh
./rust/target/release/hana-futures-sessions --mcp
```

[클라이언트 등록](../../docs/mcp-clients.md)과 초기화를 마친 뒤 `hana_futures_sessions` 도구를 호출하세요. stdio로 JSON-RPC 요청 한 줄을 보냅니다. `arguments`에는 [예시 입력](../example.json)을 그대로 넣었습니다.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"hana_futures_sessions","arguments":{"date_mode":"calendar"}}}
```

호출에 성공하면 `result.isError=false`이고 `result.structuredContent`에 CLI와 같은 JSON 객체가 담깁니다. [호출 순서와 오류 처리](../../docs/interfaces.md)

## 요청 파라미터

| 파라미터 | JSON 타입 | 기본값 | 허용 범위와 의미 |
| --- | --- | --- |
| `symbol` | string | `"A0173000"` | 코스피200 선물 단축코드. 만기 전 종목으로 바꿔 조회 |
| `base_date` | string | `"AUTO"` | 기준일(YYYYMMDD). `AUTO`는 실행 시점의 한국 날짜 |
| `date_mode` | string | `"separate"` | `separate`는 자정 전후 구간 분리, `calendar`는 한국 달력 날짜로 확인된 야간 자료 연결 |
| `bars` | integer | `240` | `2` 이상 `900` 이하. 각 세션에서 수신할 최대 분봉 수 |

`data.day[]`와 `data.night[]`를 분리합니다. 각 봉의 `date`, `time`, `volume`, `open_interest_quantity`를 읽습니다. `symbol`은 조회 시점에 거래 가능한 월물의 단축코드로 지정합니다.

`calendar`는 야간 00시부터 06시 정각까지의 분봉을 달력상 전날에 배정합니다. 휴장일을 따로 계산하지 않으므로 응답 날짜가 한국 달력 기준임을 확인한 경우에만 사용하세요. 같은 세션에서 시각이 중복되면 `invalid_time`을 반환합니다.

## 응답 필드

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `day[]` | object | 주간 관측 구간. 야간도 `night[]`에 같은 형식으로 반환 |
| `night[].session_key` | string | 기본값은 날짜에 `-am` 또는 `-pm`을 붙인 구간 키 |
| `day[].first` | string · 일시 | 첫 관측 일시. 마지막 일시는 `last` |
| `day[].volume` | integer · 계약 | 해당 구간의 거래량 합계 |
| `day[].opening_oi` | integer · 계약 | 첫 관측 시점의 미결제약정 |
| `day[].oi_delta` | integer 또는 null · 계약 | 구간의 미결제약정 증감. 관측치가 하나면 `null` |

### 결과 검산

기본값으로 실행하면 야간 두 구간의 `oi_delta`가 모두 `null`입니다. `date_mode=calendar`로 두 구간을 합치면 미결제약정 증감은 −5계약입니다.

첫 분봉의 미결제약정은 개장 직전 잔량과 다를 수 있습니다. 미결제약정 증감만으로 매매 주체나 포지션 방향을 판정할 수 없습니다. 월물이 바뀌면 서로 다른 계약의 잔량을 이어 붙이지 마세요.

## 시세 조회

국내파생용 액세스 토큰은 조회할 프로세스의 환경 변수 `HANA_ACCESS_TOKEN`으로만 전달하세요. 모듈 폴더에서 CLI 또는 MCP 서버를 실행합니다. 기본 설정에서는 외부 API를 호출하지 않습니다.

```sh
./rust/target/release/hana-futures-sessions --allow-live --input live.example.json
./rust/target/release/hana-futures-sessions --allow-live --mcp
```

MCP 서버를 조회 모드로 시작해도 [요청 인수](../live.example.json)에 `live=true`를 지정해야 시세를 조회합니다. 성공하면 응답에 `source=live`가 표시됩니다. 토큰은 JSON 인수나 프롬프트에 넣지 마세요. [조회 조건과 오류 처리](../../docs/interfaces.md#시세-조회)

## 응답 검증

주간과 야간 1분봉을 각각 120개씩 조회해 세션별 거래량과 미결제약정 증감을 계산했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](../live.example.json) · [전체 검증 결과](../../docs/results.md#응답-검증)

## Python과 Rust 성능 비교

주간·야간 각 50,000건 · 합성 데이터 8,200,028바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](../bench/result.json) · [측정 방법](../../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 483.883 | 79.12 | 51.833 | 391.078 | 568.366 | 2.3 | 89.90 | 41,661 |
| Rust | 253.476 | 98.88 | 1.585 | 211.952 | 277.363 | 4.4 | 101.28 | 41,661 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.54배, 최대 RSS는 1.13배였습니다.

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

[국내선물옵션 분봉 조회](https://developers.hanaw.com/apis/domestic-derivatives/quotes/get-candle-minute) · [주문 정책](https://developers.hanaw.com/guides/order-policy)
