# 05 · 직전 구간 대비 거래량 배수와 급증 여부 · Rust

장중 거래량이 급증했는지 살필 때 최근 N분간 거래량을 바로 앞 N분과 비교합니다. 두 구간의 거래량과 배수를 함께 반환합니다.

[계산식과 해석](../README.md) · [실행 코드](src/main.rs) · [계산 로직과 공식 필드 설명](src/logic.rs) · [Python 구현](../python/README.md)

## CLI

`05-volume-spike` 폴더에서 Rust 1.91 이상과 Cargo로 빌드하세요. 컴파일할 때 [입력 스키마](../contract.json)와 [합성 데이터](../sample.json)를 바이너리에 포함하므로 두 파일 중 하나라도 수정했다면 다시 빌드해야 합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
./rust/target/release/hana-volume-spike
./rust/target/release/hana-volume-spike --input example.json
```

Windows에서는 실행 파일 이름에 `.exe`를 붙이세요. `CARGO_TARGET_DIR`을 지정했다면 해당 경로 아래 `release` 폴더에 바이너리가 생성됩니다.

입력 파일을 생략하면 기본값으로 계산합니다.

**[예시 입력](../example.json)으로 실행한 결과**

급증 기준을 3배로 높이면 거래량 배수는 `ratio=2.5`로 유지되고 판정만 `spike=false`로 바뀝니다.

`--input -`를 지정하면 표준 입력에서 JSON 객체 하나를 읽습니다. 기본 데이터로 계산한 응답에는 `source=sample`, 직접 전달한 `data`로 계산한 응답에는 `source=replay`가 표시됩니다.

## 로컬 MCP

```sh
./rust/target/release/hana-volume-spike --mcp
```

[클라이언트 등록](../../docs/mcp-clients.md)과 초기화를 마친 뒤 `hana_volume_spike` 도구를 호출하세요. stdio로 JSON-RPC 요청 한 줄을 보냅니다. `arguments`에는 [예시 입력](../example.json)을 그대로 넣었습니다.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"hana_volume_spike","arguments":{"minutes":5,"multiple":3}}}
```

호출에 성공하면 `result.isError=false`이고 `result.structuredContent`에 CLI와 같은 JSON 객체가 담깁니다. [호출 순서와 오류 처리](../../docs/interfaces.md)

## 요청 파라미터

| 파라미터 | JSON 타입 | 기본값 | 허용 범위와 의미 |
| --- | --- | --- |
| `symbols` | array[string] | `["005930"]` | 1~100개. 종목코드 배열. 중복은 첫 항목만 처리합니다. |
| `minutes` | integer | `5` | `1` 이상 `60` 이하. 각 구간의 길이(분) |
| `multiple` | number | `2` | `1` 이상 `100` 이하. 급증 기준 배율 |

`data[종목코드].bars[]`의 `date`, `time`, `volume`을 사용합니다. 서버에서는 KRX 원주가 1분봉 중 봉에 표시된 시각에서 60초 이상 지난 봉을 선택합니다.

분봉 간격이 60초에서 벗어나거나 거래일이 바뀌면 `missing_interval`을 반환합니다. 직전 구간의 거래량이 0이면 배수를 계산할 수 없어 `zero_baseline`으로 처리합니다. `spike`는 반올림 전 배수로 판정합니다.

## 응답 필드

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `rows[].previous` | integer · 주 | 직전 구간 거래량 합계 |
| `rows[].recent` | integer · 주 | 최근 구간 거래량 합계 |
| `rows[].ratio` | number · 배 | 표시용 비율. 소수점 이하 여섯 자리로 반올림 |
| `rows[].spike` | boolean | 기준 배율 이상 여부 |
| `rows[].previous_start` | string · KST | 직전 구간 첫 봉 시각. 끝은 `previous_end` |
| `rows[].recent_start` | string · KST | 최근 구간 첫 봉 시각. 끝은 `end` |

### 결과 검산

기본값에서 `previous=50`과 `recent=125`를 대조하면 `ratio=2.5`입니다. 급증 기준을 충족하므로 `spike=true`가 됩니다.

직전 구간의 거래량이 적으면 몇 건의 체결만으로도 배수가 커질 수 있습니다. 두 구간의 절대 거래량도 함께 확인해야 합니다. 거래량만으로 매매 주체나 주가 방향을 추론할 수 없습니다.

## 시세 조회

주식용 액세스 토큰은 조회할 프로세스의 환경 변수 `HANA_ACCESS_TOKEN`으로만 전달하세요. 모듈 폴더에서 CLI 또는 MCP 서버를 실행합니다. 기본 설정에서는 외부 API를 호출하지 않습니다.

```sh
./rust/target/release/hana-volume-spike --allow-live --input live.example.json
./rust/target/release/hana-volume-spike --allow-live --mcp
```

MCP 서버를 조회 모드로 시작해도 [요청 인수](../live.example.json)에 `live=true`를 지정해야 시세를 조회합니다. 성공하면 응답에 `source=live`가 표시됩니다. 토큰은 JSON 인수나 프롬프트에 넣지 마세요. [조회 조건과 오류 처리](../../docs/interfaces.md#시세-조회)

## 응답 검증

당일 1분봉 중 연속된 10개를 골라 직전 5분과 최근 5분의 거래량을 비교했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](../live.example.json) · [전체 검증 결과](../../docs/results.md#응답-검증)

## Python과 Rust 성능 비교

100종목 × 390분 · 합성 데이터 1,991,922바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](../bench/result.json) · [측정 방법](../../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 191.884 | 38.00 | 92.213 | 60.360 | 113.712 | 13.7 | 42.12 | 18,842 |
| Rust | 91.262 | 37.12 | 2.114 | 62.126 | 95.979 | 14.6 | 37.66 | 18,842 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 1.03배, 최대 RSS는 0.89배였습니다.

AMD Ryzen 5 3600 · Docker Linux x86_64 · CPU 4개 한도 · 메모리 5 GiB · Python 3.11.2 · rustc 1.91.1 release

CLI 실행 시간과 MCP 서버 시작 시간은 각각 5회 측정했습니다. MCP 호출은 회차마다 2회 예열한 뒤 6회씩, 언어별로 총 30회 측정했습니다. 외부 시세 조회와 AI 모델의 응답 시간은 제외했습니다.

### 재현 명령

모듈 폴더에서 [테스트 케이스](../tests/cases.json)를 실행한 뒤 두 구현에 [같은 합성 데이터](../bench/workload.py)를 넣어 측정합니다. Windows에서 MCP 서버의 메모리를 측정하려면 psutil이 필요합니다. Linux에서 CLI의 메모리는 GNU time으로 측정합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
python tests/check.py
python bench/compare.py --calls 6 --rounds 5 --warmup 2
```

## 공식 문서

[국내주식 분봉 조회](https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-minute)
