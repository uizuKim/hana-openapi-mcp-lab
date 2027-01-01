# 19 · KRX 실시간 체결과 REST 1분봉의 OHLCV 대조 · Rust

KRX 실시간 체결을 1분봉으로 집계해 REST 1분봉의 시가·고가·저가·종가와 거래량(OHLCV)을 대조합니다. 값이 다르면 어느 분봉의 어떤 항목이 달랐는지 표시합니다.

[계산식과 해석](../README.md) · [실행 코드](src/main.rs) · [계산 로직과 공식 필드 설명](src/logic.rs) · [Python 구현](../python/README.md)

## CLI

`19-minute-reconcile` 폴더에서 Rust 1.91 이상과 Cargo로 빌드하세요. 컴파일할 때 [입력 스키마](../contract.json)와 [합성 데이터](../sample.json)를 바이너리에 포함하므로 두 파일 중 하나라도 수정했다면 다시 빌드해야 합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
./rust/target/release/hana-minute-reconcile
./rust/target/release/hana-minute-reconcile --input example.json
```

Windows에서는 실행 파일 이름에 `.exe`를 붙이세요. `CARGO_TARGET_DIR`을 지정했다면 해당 경로 아래 `release` 폴더에 바이너리가 생성됩니다.

입력 파일을 생략하면 기본값으로 계산합니다.

**[예시 입력](../example.json)으로 실행한 결과**

시간 기준을 `END`로 고정해도 자동 판정과 같이 `compared=2`가 나옵니다. 09시 01분 봉의 거래량이 1주 다릅니다.

`--input -`를 지정하면 표준 입력에서 JSON 객체 하나를 읽습니다. 기본 데이터로 계산한 응답에는 `source=sample`, 직접 전달한 `data`로 계산한 응답에는 `source=replay`가 표시됩니다.

## 로컬 MCP

```sh
./rust/target/release/hana-minute-reconcile --mcp
```

[클라이언트 등록](../../docs/mcp-clients.md)과 초기화를 마친 뒤 `hana_minute_reconcile` 도구를 호출하세요. stdio로 JSON-RPC 요청 한 줄을 보냅니다. `arguments`에는 [예시 입력](../example.json)을 그대로 넣었습니다.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"hana_minute_reconcile","arguments":{"time_label":"END"}}}
```

호출에 성공하면 `result.isError=false`이고 `result.structuredContent`에 CLI와 같은 JSON 객체가 담깁니다. [호출 순서와 오류 처리](../../docs/interfaces.md)

## 요청 파라미터

| 파라미터 | JSON 타입 | 기본값 | 허용 범위와 의미 |
| --- | --- | --- |
| `symbol` | string | `"005930"` | 국내주식 종목코드 6자리 |
| `time_label` | string | `"AUTO"` | `AUTO` · `START` · `END`. REST 분봉 시각의 기준. `AUTO`는 OHLCV가 모두 일치한 분봉 수로 판정 |
| `zero_second` | string | `"CURRENT"` | `CURRENT`는 매분 00초 체결을 해당 분에, `PREVIOUS`는 직전 분에 포함합니다. |
| `capture_seconds` | integer | `125` | `5` 이상 `180` 이하. 실시간 체결 수집 시간(초). 첫 분과 마지막 분을 제외합니다. |

`data.trades[]`의 `trade_time`, `current_price`, `volume`을 집계합니다. `data.candles[]`, `symbol`, `date`, `exchange=KRX`, `price_adjustment_type=ORIGINAL`, `start`, `end`는 같은 관측 구간에 맞춥니다.

실시간 조회에서는 첫 분과 마지막 분을 뺍니다. 재생 데이터가 정각에 시작해도 첫 분의 체결이 일부만 담겼다면 `partial_first=true`를 지정하세요. 온전히 관측한 1분 구간이 없으면 `incomplete_session`, 두 기준의 일치 건수가 같으면 `UNRESOLVED`입니다.

`time_label`은 REST 분봉의 표기 시각을 정하고, `zero_second`는 매분 00초 체결을 어느 분에 더할지 정합니다. 두 기준은 따로 선택합니다.

| `zero_second` | 한 분의 집계 구간 | 사용 기준 |
| --- | --- | --- |
| `CURRENT` | 09:15:00 이상, 09:16:00 미만 | 기본값입니다. 정각 체결부터 새 분에 넣습니다. |
| `PREVIOUS` | 09:15:00 초과, 09:16:00 이하 | 정각에 발생한 모든 체결을 직전 분에 넣습니다. |

예를 들어 `{"time_label":"END","zero_second":"PREVIOUS"}`로 설정하면 표의 두 번째 구간을 REST의 09:16:00 분봉과 비교합니다. 마지막 체결 시각도 09:16:00이라면 그 초의 뒷부분까지 받았는지 알 수 없어 해당 분봉은 제외합니다. `AUTO`는 시각 표기만 판정합니다. 정각 체결의 귀속 기준은 자동으로 바꾸지 않습니다.

## 응답 필드

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `time_label` | string | 적용한 `START` 또는 `END`. 자동 판정 동점은 `UNRESOLVED` |
| `zero_second` | string | `PREVIOUS`를 선택했을 때만 표시합니다. 필드가 없으면 `CURRENT`를 적용한 결과입니다. |
| `exact_matches` | object · 분 | 시간 기준별 다섯 항목 완전 일치 건수 |
| `included_trades` | integer · 건 | 집계에 쓴 체결 수. 구간 밖은 `ignored_trades` |
| `complete_minutes` | integer · 분 | 처음부터 끝까지 관측한 1분 구간 수 |
| `compared` | integer · 분 | 체결과 분봉이 모두 있어 대조한 1분 구간 수 |
| `empty_minutes` | integer · 분 | 시각 기준 확정 후 양쪽 자료가 모두 없던 1분 구간 수 |
| `differences[].minute` | string · HHMMSS | 차이 또는 누락이 확인된 분의 시작 시각 |
| `differences[].fields` | object | 다른 항목의 체결 집계값 `ticks`와 REST 값 `candle`. 한쪽 누락 시에는 `reason`만 표시 |

### 결과 검산

기본 데이터로 계산하면 `time_label=END`, `compared=2`입니다. 09시 01분 봉에서 차이가 난 항목은 거래량(`volume`) 하나입니다.

분봉의 시각 기준은 관측 표본에서 추정합니다. 구간이 짧거나 체결이 드물면 두 기준을 구분하기 어렵습니다. `compared=0`이라면 차이 목록이 비어 있어도 일치 여부를 판단할 수 없습니다.

## 시세 조회

주식용 액세스 토큰은 조회할 프로세스의 환경 변수 `HANA_ACCESS_TOKEN`으로만 전달하세요. 모듈 폴더에서 CLI 또는 MCP 서버를 실행합니다. 기본 설정에서는 외부 API를 호출하지 않습니다.

```sh
./rust/target/release/hana-minute-reconcile --allow-live --input live.example.json
./rust/target/release/hana-minute-reconcile --allow-live --mcp
```

MCP 서버를 조회 모드로 시작해도 [요청 인수](../live.example.json)에 `live=true`를 지정해야 시세를 조회합니다. 성공하면 응답에 `source=live`가 표시됩니다. 토큰은 JSON 인수나 프롬프트에 넣지 마세요. [조회 조건과 오류 처리](../../docs/interfaces.md#시세-조회)

## 응답 검증

**2026년 12월 29일**  삼성전자에서 125초씩 네 차례 관측했습니다. 기본값으로 집계한 분봉은 시작 시각과 종료 시각 모두 완전 일치 건수가 0건이어서 `UNRESOLVED`를 반환했습니다.

삼성전자와 SK하이닉스에서 추가로 관측한 여섯 구간은 00초 체결을 직전 분에 넣고 종료 시각으로 대조했을 때 시가·고가·저가·종가와 거래량이 모두 일치했습니다. 이 표본만으로 모든 종목의 집계 기준을 정하기 어려워 기본값은 `CURRENT`로 유지했습니다.

`{"symbol":"005930","time_label":"AUTO","zero_second":"PREVIOUS","live":true}`로 요청하면 00초 체결을 직전 분에 넣고 REST 분봉의 표기 시각을 추정합니다. 실시간 조회는 비교할 분봉을 모두 받거나 과거 거래일이 섞인 페이지까지 확인하면 멈춥니다. 직접 재생하는 `data`에는 같은 거래일의 분봉만 넣으세요.

**2026년 12월 28일**  기본 관측 시간은 125초입니다. 장 마감 후 5초간 체결 수신 여부를 점검했을 때는 `no_frames`가 반환돼 분봉을 대조하지 못했습니다.

[조회 인수](../live.example.json) · [전체 검증 결과](../../docs/results.md#응답-검증)

## Python과 Rust 성능 비교

100분 동안의 체결 1,000,000건과 1분봉 100행 · 합성 데이터 61,013,853바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](../bench/result.json) · [측정 방법](../../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 2735.952 | 450.88 | 60.951 | 2794.950 | 3211.232 | 0.4 | 452.63 | 230 |
| Rust | 1586.353 | 885.00 | 1.698 | 1099.987 | 1371.672 | 0.9 | 892.69 | 230 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.39배, 최대 RSS는 1.97배였습니다.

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

[국내주식 실시간 체결 구독 한국거래소(KRX)](https://developers.hanaw.com/apis/domestic-stock/websocket/trades/krx) · [국내주식 분봉 조회](https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-minute) · [실시간 API 사용 안내](https://developers.hanaw.com/apis/websocket-guide)
