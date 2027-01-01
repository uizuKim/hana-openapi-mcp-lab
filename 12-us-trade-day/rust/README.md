# 12 · 미국 주식 분봉의 현지 영업일별 거래량 집계 · Rust

한국 시각으로 자정을 넘긴 미국 주식 분봉을 어느 거래일에 합산할지 정합니다. 같은 현지 영업일에 속한 분봉은 한국 날짜가 달라도 함께 집계합니다.

[계산식과 해석](../README.md) · [실행 코드](src/main.rs) · [계산 로직과 공식 필드 설명](src/logic.rs) · [Python 구현](../python/README.md)

## CLI

`12-us-trade-day` 폴더에서 Rust 1.91 이상과 Cargo로 빌드하세요. 컴파일할 때 [입력 스키마](../contract.json)와 [합성 데이터](../sample.json)를 바이너리에 포함하므로 두 파일 중 하나라도 수정했다면 다시 빌드해야 합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
./rust/target/release/hana-us-trade-day
./rust/target/release/hana-us-trade-day --input example.json
```

Windows에서는 실행 파일 이름에 `.exe`를 붙이세요. `CARGO_TARGET_DIR`을 지정했다면 해당 경로 아래 `release` 폴더에 바이너리가 생성됩니다.

입력 파일을 생략하면 기본값으로 계산합니다.

**[예시 입력](../example.json)으로 실행한 결과**

한국 시각으로 자정 전후에 걸친 분봉 두 개를 재생합니다. 현지 영업일 20261222에 분봉 2개가 함께 잡혀 거래량은 21주입니다.

`--input -`를 지정하면 표준 입력에서 JSON 객체 하나를 읽습니다. 기본 데이터로 계산한 응답에는 `source=sample`, 직접 전달한 `data`로 계산한 응답에는 `source=replay`가 표시됩니다.

## 로컬 MCP

```sh
./rust/target/release/hana-us-trade-day --mcp
```

[클라이언트 등록](../../docs/mcp-clients.md)과 초기화를 마친 뒤 `hana_us_trade_day` 도구를 호출하세요. stdio로 JSON-RPC 요청 한 줄을 보냅니다. `arguments`에는 [예시 입력](../example.json)을 그대로 넣었습니다.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"hana_us_trade_day","arguments":{"data":{"bars":[{"kst_date":"20261222","kst_time":"235900","local_trade_date":"20261222","volume":"10"},{"kst_date":"20261223","kst_time":"000000","local_trade_date":"20261222","volume":"11"}]}}}}
```

호출에 성공하면 `result.isError=false`이고 `result.structuredContent`에 CLI와 같은 JSON 객체가 담깁니다. [호출 순서와 오류 처리](../../docs/interfaces.md)

## 요청 파라미터

| 파라미터 | JSON 타입 | 기본값 | 허용 범위와 의미 |
| --- | --- | --- |
| `market_code` | string | `"DN"` | `DN` · `DY` · `DA` · `NS` · `YS` · `AS`. 미국 시장 코드. D로 시작하면 지연 시세입니다. |
| `symbol` | string | `"NVDA"` | 미국 티커 |
| `base_date` | string | `"AUTO"` | 조회 기준일(YYYYMMDD). `AUTO`는 실행 시점의 한국 날짜 |
| `bars` | integer | `390` | `1` 이상 `1000` 이하. 서버에서 받을 최대 분봉 수 |

`data.bars[]`에 `local_trade_date`, `kst_date`, `kst_time`, `volume`을 넣습니다. 시각은 한국 시간대의 `HHMMSS`, 날짜는 `YYYYMMDD`입니다.

현지 영업일이 달라도 한국 날짜와 시각이 모두 같은 분봉이 중복되면 `invalid_time`으로 중단합니다. 음수 거래량은 `invalid_number`로 처리합니다. `AUTO`는 한국 날짜를 조회 기준일로 씁니다.

## 응답 필드

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `days[].local_trade_date` | string · YYYYMMDD | API가 지정한 현지 영업일 |
| `days[].bars` | integer · 개 | 해당 영업일의 관측 분봉 수 |
| `days[].volume` | integer · 주 | 관측한 분봉의 거래량 합계 |
| `days[].kst_first` | string · KST | 처음 관측한 한국 일시, YYYYMMDDHHMMSS |
| `days[].kst_last` | string · KST | 마지막으로 관측한 한국 일시, YYYYMMDDHHMMSS |

### 결과 검산

첫 현지 영업일에는 분봉 수 `bars`가 3이고 거래량 `volume`은 33주입니다. 한국 날짜가 바뀌어도 같은 영업일에 합산합니다.

조회 구간이 현지 영업일의 일부에 그칠 수 있습니다. 첫 분봉과 마지막 분봉 사이에 빠진 분봉이 있는지도 확인하세요. 일부 구간의 거래량을 일봉 거래량과 대조하면 차이가 날 수 있습니다.

## 시세 조회

주식용 액세스 토큰은 조회할 프로세스의 환경 변수 `HANA_ACCESS_TOKEN`으로만 전달하세요. 모듈 폴더에서 CLI 또는 MCP 서버를 실행합니다. 기본 설정에서는 외부 API를 호출하지 않습니다.

```sh
./rust/target/release/hana-us-trade-day --allow-live --input live.example.json
./rust/target/release/hana-us-trade-day --allow-live --mcp
```

MCP 서버를 조회 모드로 시작해도 [요청 인수](../live.example.json)에 `live=true`를 지정해야 시세를 조회합니다. 성공하면 응답에 `source=live`가 표시됩니다. 토큰은 JSON 인수나 프롬프트에 넣지 마세요. [조회 조건과 오류 처리](../../docs/interfaces.md#시세-조회)

## 응답 검증

조회한 미국 주식 분봉은 모두 같은 현지 영업일에 속했습니다. 해당 영업일 기준으로 거래량을 합산했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](../live.example.json) · [전체 검증 결과](../../docs/results.md#응답-검증)

## Python과 Rust 성능 비교

분봉 100,000건 · 합성 데이터 8,790,019바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](../bench/result.json) · [측정 방법](../../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 583.797 | 83.88 | 58.996 | 400.532 | 506.233 | 2.4 | 94.48 | 29,617 |
| Rust | 268.948 | 99.50 | 1.615 | 196.455 | 230.236 | 5.0 | 115.82 | 29,617 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.49배, 최대 RSS는 1.23배였습니다.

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

[해외주식 분봉 조회](https://developers.hanaw.com/apis/overseas-stock/quotes/get-candle-minute)
