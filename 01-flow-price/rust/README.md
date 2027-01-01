# 01 · 외국인계와 기관계가 순매수했는데 주가가 내린 종목 · Rust

외국인계와 기관계가 나란히 순매수했는데도 주가가 내린 종목을 찾습니다. 수급은 기간 누계로, 주가는 수정 종가 기준 등락률로 비교합니다.

[계산식과 해석](../README.md) · [실행 코드](src/main.rs) · [계산 로직과 공식 필드 설명](src/logic.rs) · [Python 구현](../python/README.md)

## CLI

`01-flow-price` 폴더에서 Rust 1.91 이상과 Cargo로 빌드하세요. 컴파일할 때 [입력 스키마](../contract.json)와 [합성 데이터](../sample.json)를 바이너리에 포함하므로 두 파일 중 하나라도 수정했다면 다시 빌드해야 합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
./rust/target/release/hana-flow-price
./rust/target/release/hana-flow-price --input example.json
```

Windows에서는 실행 파일 이름에 `.exe`를 붙이세요. `CARGO_TARGET_DIR`을 지정했다면 해당 경로 아래 `release` 폴더에 바이너리가 생성됩니다.

입력 파일을 생략하면 기본값으로 계산합니다.

**[예시 입력](../example.json)으로 실행한 결과**

두 종목의 5거래일 수급과 수정 종가를 비교합니다. 005930은 `matches`, 000660은 `other`에 들어갑니다. 두 종목 모두 수급 자료가 있어 `excluded`는 비어 있습니다.

`--input -`를 지정하면 표준 입력에서 JSON 객체 하나를 읽습니다. 기본 데이터로 계산한 응답에는 `source=sample`, 직접 전달한 `data`로 계산한 응답에는 `source=replay`가 표시됩니다.

## 로컬 MCP

```sh
./rust/target/release/hana-flow-price --mcp
```

[클라이언트 등록](../../docs/mcp-clients.md)과 초기화를 마친 뒤 `hana_flow_price` 도구를 호출하세요. stdio로 JSON-RPC 요청 한 줄을 보냅니다. `arguments`에는 [예시 입력](../example.json)을 그대로 넣었습니다.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"hana_flow_price","arguments":{"symbols":["005930","000660"],"days":5}}}
```

호출에 성공하면 `result.isError=false`이고 `result.structuredContent`에 CLI와 같은 JSON 객체가 담깁니다. [호출 순서와 오류 처리](../../docs/interfaces.md)

## 요청 파라미터

| 파라미터 | JSON 타입 | 기본값 | 허용 범위와 의미 |
| --- | --- | --- |
| `symbols` | array[string] | `["005930","000660","035420"]` | 1~100개. 종목코드 배열. 중복은 첫 항목만 처리합니다. |
| `days` | integer | `5` | `1` 이상 `60` 이하. 순매수량을 누적할 거래일 수. |
| `as_of` | string | `"AUTO"` | 조회 기준일(YYYYMMDD). 서버에서는 전일까지 선택합니다. 재생 시 AUTO는 자료의 마지막 날짜를 씁니다. |
| `exchange` | string | `"KRX"` | `KRX` · `SOR` · `NXT`. 다른 시장의 자료로 빈 결과를 대체하지 않습니다. |

`data[종목코드].daily`와 `flows`를 `date`로 연결합니다. 일봉의 `close_price`와 수급의 `foreign_net_buy_quantity`, `institution_net_buy_quantity`를 읽습니다.

기준일 이후 수급은 집계에서 뺍니다. 수정 종가가 N+1개에 못 미치면 `short_history`, 일봉은 있지만 같은 날 수급이 없으면 `missing_flows`로 표시합니다. 기본 거래소는 KRX이고 조회 예시는 SOR입니다. 조회 결과가 비어도 거래소를 자동으로 바꾸지 않습니다.

## 응답 필드

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `matches[]` | object | 두 주체가 모두 순매수하고 수정 종가가 하락한 종목과 비교 기간 |
| `other[]` | object | 계산은 가능하지만 조건을 충족하지 않은 종목 |
| `matches[].foreign_shares` | integer · 주 | 외국인계 누적 순매수량 |
| `matches[].institution_shares` | integer · 주 | 기관계 누적 순매수량 |
| `matches[].return_pct` | number · % | 기간 직전 수정 종가 대비 등락률 |
| `excluded[].reason` | string | 판정 보류 사유. 수급 누락일은 `dates`에 기록 |

### 결과 검산

기본값으로 실행하면 `matches[0].return_pct`는 −5.0입니다. 수급이 누락된 종목은 `excluded[0].reason`에 `missing_flows`가 표시됩니다.

기간 누계가 순매수여도 중간에 순매도한 날이 있을 수 있습니다. 외국인계에는 기타 외국인이 포함되므로 다시 더하면 중복 집계됩니다. 이 결과만으로 매수 의도나 향후 수익률을 판단할 수 없습니다.

## 시세 조회

주식용 액세스 토큰은 조회할 프로세스의 환경 변수 `HANA_ACCESS_TOKEN`으로만 전달하세요. 모듈 폴더에서 CLI 또는 MCP 서버를 실행합니다. 기본 설정에서는 외부 API를 호출하지 않습니다.

```sh
./rust/target/release/hana-flow-price --allow-live --input live.example.json
./rust/target/release/hana-flow-price --allow-live --mcp
```

MCP 서버를 조회 모드로 시작해도 [요청 인수](../live.example.json)에 `live=true`를 지정해야 시세를 조회합니다. 성공하면 응답에 `source=live`가 표시됩니다. 토큰은 JSON 인수나 프롬프트에 넣지 마세요. [조회 조건과 오류 처리](../../docs/interfaces.md#시세-조회)

## 응답 검증

SOR 일봉과 투자자별 수급을 거래일별로 맞춰 한 종목의 5거래일 수급과 등락률을 계산했습니다. 선별 조건을 충족하지 않아 `matches`는 0건, `other`는 1건이었습니다. 데이터 누락은 없어 `excluded`도 0건이었습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](../live.example.json) · [전체 검증 결과](../../docs/results.md#응답-검증)

## Python과 Rust 성능 비교

100종목 × 일봉 6행·수급 5행 · 합성 데이터 73,822바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](../bench/result.json) · [측정 방법](../../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 105.696 | 20.38 | 82.836 | 5.103 | 12.158 | 169.4 | 20.63 | 14,407 |
| Rust | 5.126 | 3.62 | 2.051 | 2.179 | 11.126 | 294.7 | 4.13 | 14,407 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.43배, 최대 RSS는 0.20배였습니다.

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

[국내주식 투자자별 매매동향 조회](https://developers.hanaw.com/apis/domestic-stock/investor-flows/get-investor-flow) · [국내주식 일봉 조회](https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-daily)
