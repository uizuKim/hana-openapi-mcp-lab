# 16 · 일봉 연속조회의 중복·충돌과 페이지 순서 검증 · Rust

일봉을 여러 페이지로 나눠 받을 때 같은 거래일이 반복되거나 페이지마다 종가가 달라지는지 검사합니다. 연속조회 키가 올바른 순서로 이어졌는지도 확인합니다.

[계산식과 해석](../README.md) · [실행 코드](src/main.rs) · [계산 로직과 공식 필드 설명](src/logic.rs) · [Python 구현](../python/README.md)

## CLI

`16-page-audit` 폴더에서 Rust 1.91 이상과 Cargo로 빌드하세요. 컴파일할 때 [입력 스키마](../contract.json)와 [합성 데이터](../sample.json)를 바이너리에 포함하므로 두 파일 중 하나라도 수정했다면 다시 빌드해야 합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
./rust/target/release/hana-page-audit
./rust/target/release/hana-page-audit --input example.json
```

Windows에서는 실행 파일 이름에 `.exe`를 붙이세요. `CARGO_TARGET_DIR`을 지정했다면 해당 경로 아래 `release` 폴더에 바이너리가 생성됩니다.

입력 파일을 생략하면 기본값으로 계산합니다.

**[예시 입력](../example.json)으로 실행한 결과**

조회 키는 정상적으로 이어져 `stop=end`로 끝납니다. 같은 날짜의 종가가 70,200원에서 70,300원으로 달라져 `conflicts`에는 20261221이 남습니다.

`--input -`를 지정하면 표준 입력에서 JSON 객체 하나를 읽습니다. 기본 데이터로 계산한 응답에는 `source=sample`, 직접 전달한 `data`로 계산한 응답에는 `source=replay`가 표시됩니다.

## 로컬 MCP

```sh
./rust/target/release/hana-page-audit --mcp
```

[클라이언트 등록](../../docs/mcp-clients.md)과 초기화를 마친 뒤 `hana_page_audit` 도구를 호출하세요. stdio로 JSON-RPC 요청 한 줄을 보냅니다. `arguments`에는 [예시 입력](../example.json)을 그대로 넣었습니다.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"hana_page_audit","arguments":{"data":{"pages":[{"candles":[{"date":"20261221","close_price":"70200"}],"next_cursor":"A"},{"cursor":"A","candles":[{"date":"20261221","close_price":"70300"}]}]}}}}
```

호출에 성공하면 `result.isError=false`이고 `result.structuredContent`에 CLI와 같은 JSON 객체가 담깁니다. [호출 순서와 오류 처리](../../docs/interfaces.md)

## 요청 파라미터

| 파라미터 | JSON 타입 | 기본값 | 허용 범위와 의미 |
| --- | --- | --- |
| `symbol` | string | `"005930"` | 국내주식 종목코드 6자리 |
| `as_of` | string | `"AUTO"` | 조회 기준일(YYYYMMDD). 서버에서는 전일까지 선택합니다. 재생은 입력한 페이지 전체를 검사합니다. |
| `pages` | integer | `3` | `1` 이상 `10` 이하. 서버에 요청할 최대 페이지 수 |

`data.pages[]`에 요청 순서대로 `cursor`, `next_cursor`, `candles[]`를 넣습니다. 일봉의 `date`로 최초 등장 페이지와 값을 찾습니다. 실제 조회 키는 결과에 싣지 않습니다.

`stop=more`이면 다음 페이지가 남아 있습니다. `end`는 다음 조회 키가 없을 때, `empty`는 입력 페이지가 없을 때 반환합니다. 변경 내역에는 가격·거래량·거래대금·등락 방향·권리락 관련 필드만 표시합니다.

## 응답 필드

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `rows` | integer · 행 | 중복과 충돌을 포함한 검사 행 수 |
| `unique_dates` | integer · 일 | 중복을 제거한 날짜 수 |
| `duplicates[]` | string · YYYYMMDD | 최초 행과 같은 데이터가 반복된 날짜 |
| `conflicts[]` | string · YYYYMMDD | 최초 행과 다른 값이 나온 날짜 |
| `changes[].fields` | object | 필드별 최초 값 `first`와 이후 값 `later` |
| `cycles[]` | integer · 페이지 | 다음 키가 반복된 페이지 번호. 1부터 시작 |
| `broken_links[]` | integer · 페이지 | 직전 응답과 요청 키가 이어지지 않은 페이지 번호 |
| `out_of_order[]` | string · YYYYMMDD | 내림차순에서 벗어난 날짜 |
| `stop` | string | `end`, `more`, `cycle`, `empty` 중 하나 |

### 결과 검산

기본 데이터에서는 3페이지에서 조회 키가 반복됩니다. `example.json`에서는 연속조회가 정상 종료돼도 두 페이지의 종가가 100원 다릅니다.

같은 날의 종가가 다르면 수정주가 적용 여부와 조회 시점, 권리락 구분부터 확인하세요. 이 검사만으로 어느 종가가 맞는지 결정할 수 없습니다. 거래일 간격이 벌어진 경우에도 누락을 판단하기 전에 휴장일과 거래정지 여부를 확인해야 합니다.

## 시세 조회

주식용 액세스 토큰은 조회할 프로세스의 환경 변수 `HANA_ACCESS_TOKEN`으로만 전달하세요. 모듈 폴더에서 CLI 또는 MCP 서버를 실행합니다. 기본 설정에서는 외부 API를 호출하지 않습니다.

```sh
./rust/target/release/hana-page-audit --allow-live --input live.example.json
./rust/target/release/hana-page-audit --allow-live --mcp
```

MCP 서버를 조회 모드로 시작해도 [요청 인수](../live.example.json)에 `live=true`를 지정해야 시세를 조회합니다. 성공하면 응답에 `source=live`가 표시됩니다. 토큰은 JSON 인수나 프롬프트에 넣지 마세요. [조회 조건과 오류 처리](../../docs/interfaces.md#시세-조회)

## 응답 검증

두 페이지에서 받은 일봉 40행에는 중복 날짜나 값 충돌이 없었습니다. 다음 페이지가 남아 있어 `stop=more`를 반환했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](../live.example.json) · [전체 검증 결과](../../docs/results.md#응답-검증)

## Python과 Rust 성능 비교

1,000페이지 × 일봉 100행 · 합성 데이터 4,248,798바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](../bench/result.json) · [측정 방법](../../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 232.959 | 68.79 | 48.506 | 166.626 | 186.541 | 6.0 | 72.73 | 160 |
| Rust | 154.838 | 88.89 | 1.486 | 104.363 | 120.145 | 9.4 | 97.46 | 160 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.63배, 최대 RSS는 1.34배였습니다.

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

[국내주식 일봉 조회](https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-daily) · [REST API 사용 안내](https://developers.hanaw.com/apis/rest-api-guide)
