# 07 · 지수는 올랐지만 하락 종목이 더 많았던 구간 · Rust

업종지수가 올라도 구성 종목 중에는 내린 종목이 더 많을 수 있습니다. 이런 구간을 찾아 상승·하락 종목 수의 격차가 가장 컸던 시각을 짚습니다.

[계산식과 해석](../README.md) · [실행 코드](src/main.rs) · [계산 로직과 공식 필드 설명](src/logic.rs) · [Python 구현](../python/README.md)

## CLI

`07-index-breadth` 폴더에서 Rust 1.91 이상과 Cargo로 빌드하세요. 컴파일할 때 [입력 스키마](../contract.json)와 [합성 데이터](../sample.json)를 바이너리에 포함하므로 두 파일 중 하나라도 수정했다면 다시 빌드해야 합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
./rust/target/release/hana-index-breadth
./rust/target/release/hana-index-breadth --input example.json
```

Windows에서는 실행 파일 이름에 `.exe`를 붙이세요. `CARGO_TARGET_DIR`을 지정했다면 해당 경로 아래 `release` 폴더에 바이너리가 생성됩니다.

입력 파일을 생략하면 기본값으로 계산합니다.

**[예시 입력](../example.json)으로 실행한 결과**

관측 간격을 120초까지 허용하면 09시 03분과 05분의 관측치가 한 구간으로 묶입니다.

`--input -`를 지정하면 표준 입력에서 JSON 객체 하나를 읽습니다. 기본 데이터로 계산한 응답에는 `source=sample`, 직접 전달한 `data`로 계산한 응답에는 `source=replay`가 표시됩니다.

## 로컬 MCP

```sh
./rust/target/release/hana-index-breadth --mcp
```

[클라이언트 등록](../../docs/mcp-clients.md)과 초기화를 마친 뒤 `hana_index_breadth` 도구를 호출하세요. stdio로 JSON-RPC 요청 한 줄을 보냅니다. `arguments`에는 [예시 입력](../example.json)을 그대로 넣었습니다.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"hana_index_breadth","arguments":{"max_gap":120}}}
```

호출에 성공하면 `result.isError=false`이고 `result.structuredContent`에 CLI와 같은 JSON 객체가 담깁니다. [호출 순서와 오류 처리](../../docs/interfaces.md)

## 요청 파라미터

| 파라미터 | JSON 타입 | 기본값 | 허용 범위와 의미 |
| --- | --- | --- |
| `industry_code` | string | `"001"` | 업종지수 코드 |
| `max_gap` | integer | `60` | `1` 이상 `3600` 이하. 연속 구간으로 묶을 최대 시차(초) |
| `row_limit` | integer | `100` | `2` 이상 `2000` 이하. 서버에서 받을 최대 행 수입니다. 조회한 범위 안에서만 계산합니다. |

`data[업종코드][]`의 `time`, `change_direction`, `advancing_count`, `declining_count`를 읽습니다. 서버에서는 `time_type=REGULAR`로 한 업종을 조회합니다.

`888888`과 `999999`는 시각으로 해석하지 않고 `ignored_times`에 집계합니다. 두 값에 특정 시장 상태를 임의로 부여하지 않습니다. 그 밖의 잘못된 시각이나 중복 시각은 `invalid_time`으로 처리합니다.

## 응답 필드

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `rows[].count` | integer · 건 | 유효한 시각의 관측 수 |
| `rows[].ignored_times` | integer · 행 | 시각으로 해석하지 않은 행 수 |
| `rows[].intervals[].start` | string · KST | 구간 첫 관측 시각. 마지막은 `end` |
| `rows[].intervals[].peak` | integer · 종목 | 구간 내 하락 종목 수와 상승 종목 수의 최대 차이 |
| `rows[].intervals[].peak_time` | string · KST | 최대 차이가 처음 나타난 시각 |
| `rows[].intervals[].observations` | integer · 건 | 해당 구간에 포함한 관측 수 |

### 결과 검산

첫 구간의 관측치는 2건입니다. 상승·하락 종목 수의 최대 격차(`peak`)는 3종목이고 발생 시각(`peak_time`)은 `090100`입니다.

종목 수만으로는 개별 종목의 수익률이나 시가총액에 따른 지수 기여도를 알 수 없습니다. 상한가·하한가 종목 수는 별도 항목으로 표시하며 격차를 계산할 때 다시 더하지 않습니다.

## 시세 조회

주식용 액세스 토큰은 조회할 프로세스의 환경 변수 `HANA_ACCESS_TOKEN`으로만 전달하세요. 모듈 폴더에서 CLI 또는 MCP 서버를 실행합니다. 기본 설정에서는 외부 API를 호출하지 않습니다.

```sh
./rust/target/release/hana-index-breadth --allow-live --input live.example.json
./rust/target/release/hana-index-breadth --allow-live --mcp
```

MCP 서버를 조회 모드로 시작해도 [요청 인수](../live.example.json)에 `live=true`를 지정해야 시세를 조회합니다. 성공하면 응답에 `source=live`가 표시됩니다. 토큰은 JSON 인수나 프롬프트에 넣지 마세요. [조회 조건과 오류 처리](../../docs/interfaces.md#시세-조회)

## 응답 검증

60행 가운데 시각을 해석할 수 없는 2행을 제외했습니다. 나머지 58행에서는 지수가 오르는 동안 하락 종목 수가 상승 종목 수를 웃돈 구간이 없었습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](../live.example.json) · [전체 검증 결과](../../docs/results.md#응답-검증)

## Python과 Rust 성능 비교

30개 지수 × 390시점 · 합성 데이터 1,638,340바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](../bench/result.json) · [측정 방법](../../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 313.132 | 31.53 | 82.891 | 170.964 | 300.172 | 5.1 | 36.65 | 402,418 |
| Rust | 116.471 | 19.39 | 2.064 | 86.332 | 180.608 | 10.0 | 22.39 | 402,418 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.50배, 최대 RSS는 0.61배였습니다.

AMD Ryzen 5 3600 · Docker Linux x86_64 · CPU 4개 한도 · 메모리 5 GiB · Python 3.11.2 · rustc 1.91.1 release

CLI 실행 시간과 MCP 서버 시작 시간은 각각 5회 측정했습니다. MCP 호출은 회차마다 2회 예열한 뒤 8회씩, 언어별로 총 40회 측정했습니다. 외부 시세 조회와 AI 모델의 응답 시간은 제외했습니다.

### 재현 명령

모듈 폴더에서 [테스트 케이스](../tests/cases.json)를 실행한 뒤 두 구현에 [같은 합성 데이터](../bench/workload.py)를 넣어 측정합니다. Windows에서 MCP 서버의 메모리를 측정하려면 psutil이 필요합니다. Linux에서 CLI의 메모리는 GNU time으로 측정합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
python tests/check.py
python bench/compare.py --calls 8 --rounds 5 --warmup 2
```

## 공식 문서

[국내 업종지수 시간대별 등락종목수 조회](https://developers.hanaw.com/apis/domestic-market/indices/get-index-advance-decline)
