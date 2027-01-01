# 04 · 수정 종가로 검증하는 연속 상승과 보합·하락일 · Rust

최근 N거래일 동안 매일 주가가 올랐는지 수정 종가로 검증합니다. 보합이나 하락으로 연속 상승이 끊긴 날은 전일 종가와 당일 종가를 함께 보여 줍니다.

[계산식과 해석](../README.md) · [실행 코드](src/main.rs) · [계산 로직과 공식 필드 설명](src/logic.rs) · [Python 구현](../python/README.md)

## CLI

`04-claim-check` 폴더에서 Rust 1.91 이상과 Cargo로 빌드하세요. 컴파일할 때 [입력 스키마](../contract.json)와 [합성 데이터](../sample.json)를 바이너리에 포함하므로 두 파일 중 하나라도 수정했다면 다시 빌드해야 합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
./rust/target/release/hana-claim-check
./rust/target/release/hana-claim-check --input example.json
```

Windows에서는 실행 파일 이름에 `.exe`를 붙이세요. `CARGO_TARGET_DIR`을 지정했다면 해당 경로 아래 `release` 폴더에 바이너리가 생성됩니다.

입력 파일을 생략하면 기본값으로 계산합니다.

**[예시 입력](../example.json)으로 실행한 결과**

기간을 3거래일로 줄이면 보합일이 비교 대상에서 빠집니다. 수정 종가 4개로 세 구간을 대조한 결과는 `verdict=true`입니다.

`--input -`를 지정하면 표준 입력에서 JSON 객체 하나를 읽습니다. 기본 데이터로 계산한 응답에는 `source=sample`, 직접 전달한 `data`로 계산한 응답에는 `source=replay`가 표시됩니다.

## 로컬 MCP

```sh
./rust/target/release/hana-claim-check --mcp
```

[클라이언트 등록](../../docs/mcp-clients.md)과 초기화를 마친 뒤 `hana_claim_check` 도구를 호출하세요. stdio로 JSON-RPC 요청 한 줄을 보냅니다. `arguments`에는 [예시 입력](../example.json)을 그대로 넣었습니다.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"hana_claim_check","arguments":{"days":3}}}
```

호출에 성공하면 `result.isError=false`이고 `result.structuredContent`에 CLI와 같은 JSON 객체가 담깁니다. [호출 순서와 오류 처리](../../docs/interfaces.md)

## 요청 파라미터

| 파라미터 | JSON 타입 | 기본값 | 허용 범위와 의미 |
| --- | --- | --- |
| `symbol` | string | `"005930"` | 국내주식 종목코드 6자리 |
| `days` | integer | `5` | `1` 이상 `250` 이하. 연속 상승을 주장한 거래일 수 |
| `as_of` | string | `"AUTO"` | 조회 기준일(YYYYMMDD). 서버에서는 전일까지 선택합니다. 재생 시 AUTO는 자료의 마지막 날짜를 씁니다. |

`data.daily[]`에서 `date`와 `close_price`를 읽습니다. 자연어에서 종목과 기간을 추출하는 단계는 호출하는 앱이 맡습니다.

`verdict`는 불리언 값과 문자열 `insufficient`를 구분해 처리하세요. 문자열을 불리언으로 일괄 변환하면 자료 부족을 상승으로 잘못 판정할 수 있습니다.

## 응답 필드

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `observations` | integer · 개 | 검산에 사용한 수정 종가 수 |
| `verdict` | boolean 또는 string | 참, 거짓 또는 자료 부족 |
| `counterexamples[].date` | string · 거래일 | 상승 조건에 어긋난 날짜 |
| `counterexamples[].previous` | integer · 원 | 직전 거래일 수정 종가 |
| `counterexamples[].close` | integer · 원 | 해당일 수정 종가 |
| `counterexamples[].kind` | string | 보합 또는 하락 구분 |

### 결과 검산

기본값으로 실행하면 `verdict=false`입니다. 첫 반례의 `kind`가 `flat`이므로 연속 상승이 끊긴 날은 보합이었습니다.

기간 등락률이 플러스여도 중간에 보합이나 하락이 있으면 연속 상승이 끊깁니다. 종가가 부족하면 판단을 보류합니다.

## 시세 조회

주식용 액세스 토큰은 조회할 프로세스의 환경 변수 `HANA_ACCESS_TOKEN`으로만 전달하세요. 모듈 폴더에서 CLI 또는 MCP 서버를 실행합니다. 기본 설정에서는 외부 API를 호출하지 않습니다.

```sh
./rust/target/release/hana-claim-check --allow-live --input live.example.json
./rust/target/release/hana-claim-check --allow-live --mcp
```

MCP 서버를 조회 모드로 시작해도 [요청 인수](../live.example.json)에 `live=true`를 지정해야 시세를 조회합니다. 성공하면 응답에 `source=live`가 표시됩니다. 토큰은 JSON 인수나 프롬프트에 넣지 마세요. [조회 조건과 오류 처리](../../docs/interfaces.md#시세-조회)

## 응답 검증

수정 종가 6개로 5거래일의 전일 대비 등락을 대조했습니다. 이 중 2개 구간에서 연속 상승 조건이 깨졌습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](../live.example.json) · [전체 검증 결과](../../docs/results.md#응답-검증)

## Python과 Rust 성능 비교

5거래일 연속 상승 주장 1건 · 합성 데이터 2,326바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](../bench/result.json) · [측정 방법](../../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 100.874 | 19.62 | 98.005 | 0.254 | 0.898 | 2,498.3 | 19.94 | 203 |
| Rust | 2.323 | 2.62 | 1.796 | 0.168 | 0.317 | 4,548.9 | 2.88 | 203 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.66배, 최대 RSS는 0.14배였습니다.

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

[국내주식 일봉 조회](https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-daily)
