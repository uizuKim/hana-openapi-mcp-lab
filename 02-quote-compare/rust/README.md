# 02 · 종목별 시세 기준 시각과 지연 여부 비교 · Rust

같은 거래소에서 조회한 종목이라도 마지막 시세 시각은 다를 수 있습니다. 가장 최근 시세를 기준으로 종목별 시차를 구합니다.

[계산식과 해석](../README.md) · [실행 코드](src/main.rs) · [계산 로직과 공식 필드 설명](src/logic.rs) · [Python 구현](../python/README.md)

## CLI

`02-quote-compare` 폴더에서 Rust 1.91 이상과 Cargo로 빌드하세요. 컴파일할 때 [입력 스키마](../contract.json)와 [합성 데이터](../sample.json)를 바이너리에 포함하므로 두 파일 중 하나라도 수정했다면 다시 빌드해야 합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
./rust/target/release/hana-quote-compare
./rust/target/release/hana-quote-compare --input example.json
```

Windows에서는 실행 파일 이름에 `.exe`를 붙이세요. `CARGO_TARGET_DIR`을 지정했다면 해당 경로 아래 `release` 폴더에 바이너리가 생성됩니다.

입력 파일을 생략하면 기본값으로 계산합니다.

**[예시 입력](../example.json)으로 실행한 결과**

허용 시차를 120초로 늘리면 000660은 `lag_seconds=120`이어도 `stale=false`로 바뀝니다.

`--input -`를 지정하면 표준 입력에서 JSON 객체 하나를 읽습니다. 기본 데이터로 계산한 응답에는 `source=sample`, 직접 전달한 `data`로 계산한 응답에는 `source=replay`가 표시됩니다.

## 로컬 MCP

```sh
./rust/target/release/hana-quote-compare --mcp
```

[클라이언트 등록](../../docs/mcp-clients.md)과 초기화를 마친 뒤 `hana_quote_compare` 도구를 호출하세요. stdio로 JSON-RPC 요청 한 줄을 보냅니다. `arguments`에는 [예시 입력](../example.json)을 그대로 넣었습니다.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"hana_quote_compare","arguments":{"symbols":["005930","000660"],"tolerance":120}}}
```

호출에 성공하면 `result.isError=false`이고 `result.structuredContent`에 CLI와 같은 JSON 객체가 담깁니다. [호출 순서와 오류 처리](../../docs/interfaces.md)

## 요청 파라미터

| 파라미터 | JSON 타입 | 기본값 | 허용 범위와 의미 |
| --- | --- | --- |
| `symbols` | array[string] | `["005930","000660","035420","035720"]` | 1~100개. 종목코드 배열. 중복은 첫 항목만 처리합니다. |
| `exchange` | string | `"KRX"` | `KRX` · `NXT` · `SOR`. 동일 거래소에서 비교 |
| `tolerance` | integer | `60` | `0` 이상 `86400` 이하. 가장 최근 체결 종목 기준 시각과 허용할 차이(초) |

`data[종목코드].quote`에서 `date`와 `time`을 결합합니다. `is_intraday_traded`가 `Y`인 행만 비교합니다.

당일 체결이 없으면 `no_trades`, 비교할 시세가 없으면 `unavailable`로 표시합니다. 조회 오류가 난 종목은 기준 시각을 정할 때 제외합니다.

## 응답 필드

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `latest_kst` | string 또는 null · KST | 유효 시세 중 가장 늦은 일시 |
| `rows[].as_of_kst` | string · KST | 종목별 시세 일시(YYYYMMDDHHMMSS) |
| `rows[].lag_seconds` | integer · 초 | 가장 늦은 시세와의 차이 |
| `rows[].stale` | boolean | 허용 시차 초과 여부 |
| `rows[].turnover_krw` | integer · 원 | 누적 거래대금 |
| `excluded[].reason` | string | 당일 체결 없음, 자료 부족, 조회 실패 등 제외 사유 |

### 결과 검산

기본 허용값으로 실행하면 000660의 `lag_seconds`는 120이고 `stale`은 `true`입니다.

모든 종목의 시세가 함께 늦어지면 상대 시차는 0초일 수 있습니다. 종목별 거래 빈도나 시세 생성 시각도 시차에 영향을 주므로 이 값만으로 네트워크 지연을 판단할 수 없습니다.

## 시세 조회

주식용 액세스 토큰은 조회할 프로세스의 환경 변수 `HANA_ACCESS_TOKEN`으로만 전달하세요. 모듈 폴더에서 CLI 또는 MCP 서버를 실행합니다. 기본 설정에서는 외부 API를 호출하지 않습니다.

```sh
./rust/target/release/hana-quote-compare --allow-live --input live.example.json
./rust/target/release/hana-quote-compare --allow-live --mcp
```

MCP 서버를 조회 모드로 시작해도 [요청 인수](../live.example.json)에 `live=true`를 지정해야 시세를 조회합니다. 성공하면 응답에 `source=live`가 표시됩니다. 토큰은 JSON 인수나 프롬프트에 넣지 마세요. [조회 조건과 오류 처리](../../docs/interfaces.md#시세-조회)

## 응답 검증

두 종목 모두 당일 체결과 유효한 시세 시각이 있어 시차를 계산했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](../live.example.json) · [전체 검증 결과](../../docs/results.md#응답-검증)

## Python과 Rust 성능 비교

100종목, 조회 실패 5건 포함 · 합성 데이터 18,092바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](../bench/result.json) · [측정 방법](../../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 155.292 | 19.82 | 97.435 | 3.017 | 10.453 | 243.4 | 20.17 | 13,490 |
| Rust | 3.421 | 3.00 | 2.065 | 1.162 | 5.416 | 541.7 | 3.20 | 13,490 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.39배, 최대 RSS는 0.16배였습니다.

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

[국내주식 현재가 상세 조회](https://developers.hanaw.com/apis/domestic-stock/quotes/get-quote-full)
