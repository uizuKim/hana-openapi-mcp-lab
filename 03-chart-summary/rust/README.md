# 03 · 수정주가 기준 최고가·최저가와 최대 거래량 기록일 · Rust

수정주가 일봉에서 기간 최고가와 최저가, 최대 일거래량을 기록한 날짜를 찾습니다. 같은 기록을 세운 날이 여럿이면 모두 반환합니다.

[계산식과 해석](../README.md) · [실행 코드](src/main.rs) · [계산 로직과 공식 필드 설명](src/logic.rs) · [Python 구현](../python/README.md)

## CLI

`03-chart-summary` 폴더에서 Rust 1.91 이상과 Cargo로 빌드하세요. 컴파일할 때 [입력 스키마](../contract.json)와 [합성 데이터](../sample.json)를 바이너리에 포함하므로 두 파일 중 하나라도 수정했다면 다시 빌드해야 합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
./rust/target/release/hana-chart-summary
./rust/target/release/hana-chart-summary --input example.json
```

Windows에서는 실행 파일 이름에 `.exe`를 붙이세요. `CARGO_TARGET_DIR`을 지정했다면 해당 경로 아래 `release` 폴더에 바이너리가 생성됩니다.

입력 파일을 생략하면 기본값으로 계산합니다.

**[예시 입력](../example.json)으로 실행한 결과**

최근 5개 일봉으로 기간을 좁히면 최고가는 11,000원으로 같지만 최대 일거래량은 10,004주로 줄어듭니다.

`--input -`를 지정하면 표준 입력에서 JSON 객체 하나를 읽습니다. 기본 데이터로 계산한 응답에는 `source=sample`, 직접 전달한 `data`로 계산한 응답에는 `source=replay`가 표시됩니다.

## 로컬 MCP

```sh
./rust/target/release/hana-chart-summary --mcp
```

[클라이언트 등록](../../docs/mcp-clients.md)과 초기화를 마친 뒤 `hana_chart_summary` 도구를 호출하세요. stdio로 JSON-RPC 요청 한 줄을 보냅니다. `arguments`에는 [예시 입력](../example.json)을 그대로 넣었습니다.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"hana_chart_summary","arguments":{"days":5}}}
```

호출에 성공하면 `result.isError=false`이고 `result.structuredContent`에 CLI와 같은 JSON 객체가 담깁니다. [호출 순서와 오류 처리](../../docs/interfaces.md)

## 요청 파라미터

| 파라미터 | JSON 타입 | 기본값 | 허용 범위와 의미 |
| --- | --- | --- |
| `symbols` | array[string] | `["005930"]` | 1~100개. 종목코드 배열. 중복은 첫 항목만 처리합니다. |
| `days` | integer | `20` | `1` 이상 `250` 이하. 완료된 일봉 수 |
| `as_of` | string | `"AUTO"` | 조회 기준일(YYYYMMDD). 서버에서는 전일까지 선택합니다. 재생 시 AUTO는 자료의 마지막 날짜를 씁니다. |

`data[종목코드].daily[]`의 `date`를 기준으로 `high_price`, `low_price`, `accumulated_volume`을 읽습니다. 서버 요청은 `price_adjustment_type=ADJUSTED`입니다.

아직 형성 중인 당일 일봉을 제외하려고 서버 조회 기준일을 한국 시간 전일까지로 제한합니다. 일봉 수가 부족한 종목은 `short_history`, 거래일이 중복된 종목은 `duplicate_date`로 분류해 제외합니다.

## 응답 필드

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `rows[].start` | string · 거래일 | 관측 구간의 첫 날짜 |
| `rows[].end` | string · 거래일 | 관측 구간의 마지막 날짜 |
| `rows[].high.value` | integer · 원 | 기간 중 최고가 |
| `rows[].low.value` | integer · 원 | 기간 중 최저가 |
| `rows[].volume.value` | integer · 주 | 최대 일거래량 |
| `rows[].high.dates[]` | string · 거래일 | 최고가 기록일. `low`와 `volume`도 같은 구조 |

### 결과 검산

최고가를 기록한 날이 두 번입니다. `rows[0].high.dates`에 두 날짜가 모두 있어야 합니다.

장중 고가와 저가는 종가와 다를 수 있습니다. 가격을 비교할 때는 수정주가 적용 기준을 맞춰야 합니다. 기간 최고가와 최저가만으로는 가격 경로나 최대 낙폭을 알 수 없습니다.

## 시세 조회

주식용 액세스 토큰은 조회할 프로세스의 환경 변수 `HANA_ACCESS_TOKEN`으로만 전달하세요. 모듈 폴더에서 CLI 또는 MCP 서버를 실행합니다. 기본 설정에서는 외부 API를 호출하지 않습니다.

```sh
./rust/target/release/hana-chart-summary --allow-live --input live.example.json
./rust/target/release/hana-chart-summary --allow-live --mcp
```

MCP 서버를 조회 모드로 시작해도 [요청 인수](../live.example.json)에 `live=true`를 지정해야 시세를 조회합니다. 성공하면 응답에 `source=live`가 표시됩니다. 토큰은 JSON 인수나 프롬프트에 넣지 마세요. [조회 조건과 오류 처리](../../docs/interfaces.md#시세-조회)

## 응답 검증

수정주가 일봉 20개에서 기간 최고가, 최저가, 최대 일거래량을 기록한 거래일을 확인했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](../live.example.json) · [전체 검증 결과](../../docs/results.md#응답-검증)

## Python과 Rust 성능 비교

100종목 × 250일 · 합성 데이터 2,203,033바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](../bench/result.json) · [측정 방법](../../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 239.166 | 34.75 | 85.612 | 128.640 | 239.505 | 6.8 | 38.05 | 18,767 |
| Rust | 92.165 | 26.88 | 2.245 | 76.190 | 117.448 | 12.1 | 29.76 | 18,767 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.59배, 최대 RSS는 0.78배였습니다. 요약 결과의 텍스트 크기는 입력의 0.85%였습니다.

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

[국내주식 일봉 조회](https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-daily)
