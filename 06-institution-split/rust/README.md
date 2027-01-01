# 06 · 기관계 순매수일의 연기금·금융투자 매매 방향 · Rust

기관계가 순매수한 날에도 연기금과 금융투자의 매매 방향은 엇갈릴 수 있습니다. 두 주체가 동반 순매수한 날과 한쪽이라도 순매도한 날을 구분합니다.

[계산식과 해석](../README.md) · [실행 코드](src/main.rs) · [계산 로직과 공식 필드 설명](src/logic.rs) · [Python 구현](../python/README.md)

## CLI

`06-institution-split` 폴더에서 Rust 1.91 이상과 Cargo로 빌드하세요. 컴파일할 때 [입력 스키마](../contract.json)와 [합성 데이터](../sample.json)를 바이너리에 포함하므로 두 파일 중 하나라도 수정했다면 다시 빌드해야 합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
./rust/target/release/hana-institution-split
./rust/target/release/hana-institution-split --input example.json
```

Windows에서는 실행 파일 이름에 `.exe`를 붙이세요. `CARGO_TARGET_DIR`을 지정했다면 해당 경로 아래 `release` 폴더에 바이너리가 생성됩니다.

입력 파일을 생략하면 기본값으로 계산합니다.

**[예시 입력](../example.json)으로 실행한 결과**

최근 3거래일 중 기관계 순매수일은 2일입니다. 이 가운데 연기금과 금융투자가 동반 순매수한 날은 0일입니다.

`--input -`를 지정하면 표준 입력에서 JSON 객체 하나를 읽습니다. 기본 데이터로 계산한 응답에는 `source=sample`, 직접 전달한 `data`로 계산한 응답에는 `source=replay`가 표시됩니다.

## 로컬 MCP

```sh
./rust/target/release/hana-institution-split --mcp
```

[클라이언트 등록](../../docs/mcp-clients.md)과 초기화를 마친 뒤 `hana_institution_split` 도구를 호출하세요. stdio로 JSON-RPC 요청 한 줄을 보냅니다. `arguments`에는 [예시 입력](../example.json)을 그대로 넣었습니다.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"hana_institution_split","arguments":{"days":3}}}
```

호출에 성공하면 `result.isError=false`이고 `result.structuredContent`에 CLI와 같은 JSON 객체가 담깁니다. [호출 순서와 오류 처리](../../docs/interfaces.md)

## 요청 파라미터

| 파라미터 | JSON 타입 | 기본값 | 허용 범위와 의미 |
| --- | --- | --- |
| `symbols` | array[string] | `["005930"]` | 1~100개. 종목코드 배열. 중복은 첫 항목만 처리합니다. |
| `days` | integer | `5` | `1` 이상 `60` 이하. 완료된 거래일 수 |
| `as_of` | string | `"AUTO"` | 조회 기준일(YYYYMMDD). 서버에서는 전일까지 선택합니다. 재생 시 AUTO는 자료의 마지막 날짜를 씁니다. |
| `exchange` | string | `"KRX"` | `KRX` · `SOR` · `NXT`. 다른 시장의 자료로 빈 결과를 대체하지 않습니다. |

`data[종목코드].flows[]`에서 `institution_net_buy_quantity`, `pension_fund_net_buy_quantity`, `financial_investment_net_buy_quantity`를 날짜별로 읽습니다.

기준일 이후의 수급을 제외한 뒤 최근 N일을 집계합니다. 자료가 부족하면 `short_history`를 반환합니다. 기본 거래소는 KRX이고 조회 예시에서는 SOR를 지정했습니다.

## 응답 필드

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `exchange` | string | 선택한 거래소 코드 |
| `rows[].institution_buy_days` | integer · 일 | 기관계 순매수 일수 |
| `rows[].both_buy_days` | integer · 일 | 기관계·연기금·금융투자가 모두 순매수한 일수 |
| `rows[].divergence[].date` | string · 거래일 | 세부 주체 중 한쪽 이상이 순매도한 날 |
| `rows[].divergence[].total` | integer · 주 | 기관계 순매수량. `pension`은 연기금, `financial`은 금융투자 |

### 결과 검산

기관계가 순매수한 4일 중 두 주체가 동반 순매수한 날은 2일입니다. `divergence`에서는 매매 방향이 엇갈린 두 날짜를 확인하세요.

연기금과 금융투자 수급은 이미 기관계 합계에 포함됩니다. 한쪽의 순매수량이 0이고 다른 쪽이 양수라면 동반 순매수와 방향 불일치 어느 쪽에도 해당하지 않습니다.

## 시세 조회

주식용 액세스 토큰은 조회할 프로세스의 환경 변수 `HANA_ACCESS_TOKEN`으로만 전달하세요. 모듈 폴더에서 CLI 또는 MCP 서버를 실행합니다. 기본 설정에서는 외부 API를 호출하지 않습니다.

```sh
./rust/target/release/hana-institution-split --allow-live --input live.example.json
./rust/target/release/hana-institution-split --allow-live --mcp
```

MCP 서버를 조회 모드로 시작해도 [요청 인수](../live.example.json)에 `live=true`를 지정해야 시세를 조회합니다. 성공하면 응답에 `source=live`가 표시됩니다. 토큰은 JSON 인수나 프롬프트에 넣지 마세요. [조회 조건과 오류 처리](../../docs/interfaces.md#시세-조회)

## 응답 검증

SOR 기준으로 최근 5거래일의 기관계 순매수량을 연기금과 금융투자의 순매수량과 대조했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](../live.example.json) · [전체 검증 결과](../../docs/results.md#응답-검증)

## Python과 Rust 성능 비교

100종목 × 60거래일 · 합성 데이터 840,632바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](../bench/result.json) · [측정 방법](../../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 178.539 | 25.59 | 85.703 | 47.668 | 76.699 | 19.6 | 28.28 | 158,059 |
| Rust | 35.771 | 12.31 | 2.197 | 32.560 | 56.946 | 28.6 | 13.72 | 158,059 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.68배, 최대 RSS는 0.49배였습니다.

AMD Ryzen 5 3600 · Docker Linux x86_64 · CPU 4개 한도 · 메모리 5 GiB · Python 3.11.2 · rustc 1.91.1 release

CLI 실행 시간과 MCP 서버 시작 시간은 각각 5회 측정했습니다. MCP 호출은 회차마다 2회 예열한 뒤 10회씩, 언어별로 총 50회 측정했습니다. 외부 시세 조회와 AI 모델의 응답 시간은 제외했습니다.

### 재현 명령

모듈 폴더에서 [테스트 케이스](../tests/cases.json)를 실행한 뒤 두 구현에 [같은 합성 데이터](../bench/workload.py)를 넣어 측정합니다. Windows에서 MCP 서버의 메모리를 측정하려면 psutil이 필요합니다. Linux에서 CLI의 메모리는 GNU time으로 측정합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
python tests/check.py
python bench/compare.py --calls 10 --rounds 5 --warmup 2
```

## 공식 문서

[국내주식 투자자별 매매동향 조회](https://developers.hanaw.com/apis/domestic-stock/investor-flows/get-investor-flow)
