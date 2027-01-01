# 20 · 실시간 재접속 전후 누적 거래량과 체결 이력 대조 · Rust

실시간 연결이 끊긴 사이에 거래된 수량을 추산합니다. 재접속 전후의 누적 거래량과 당일 체결 이력을 맞춰 추산한 수량을 검증합니다.

[계산식과 해석](../README.md) · [실행 코드](src/main.rs) · [계산 로직과 공식 필드 설명](src/logic.rs) · [Python 구현](../python/README.md)

## CLI

`20-reconnect-audit` 폴더에서 Rust 1.91 이상과 Cargo로 빌드하세요. 컴파일할 때 [입력 스키마](../contract.json)와 [합성 데이터](../sample.json)를 바이너리에 포함하므로 두 파일 중 하나라도 수정했다면 다시 빌드해야 합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
./rust/target/release/hana-reconnect-audit
./rust/target/release/hana-reconnect-audit --input example.json
```

Windows에서는 실행 파일 이름에 `.exe`를 붙이세요. `CARGO_TARGET_DIR`을 지정했다면 해당 경로 아래 `release` 폴더에 바이너리가 생성됩니다.

입력 파일을 생략하면 기본값으로 계산합니다.

**[예시 입력](../example.json)으로 실행한 결과**

경계 체결이 빠진 구간을 재생하면 `unverified=1`로 집계합니다. 첫 구간의 `reason`은 `missing_or_conflicting_boundary`입니다.

`--input -`를 지정하면 표준 입력에서 JSON 객체 하나를 읽습니다. 기본 데이터로 계산한 응답에는 `source=sample`, 직접 전달한 `data`로 계산한 응답에는 `source=replay`가 표시됩니다.

## 로컬 MCP

```sh
./rust/target/release/hana-reconnect-audit --mcp
```

[클라이언트 등록](../../docs/mcp-clients.md)과 초기화를 마친 뒤 stdio로 `hana_reconnect_audit`의 JSON-RPC 요청을 한 줄씩 보내세요. 아래 호출은 기본 데이터를 씁니다. 다른 구간을 재생하려면 `arguments`에 [예시 입력](../example.json)의 객체 전체를 넣으세요.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"hana_reconnect_audit","arguments":{}}}
```

호출에 성공하면 `result.isError=false`이고 `result.structuredContent`에 CLI와 같은 JSON 객체가 담깁니다. [호출 순서와 오류 처리](../../docs/interfaces.md)

## 요청 파라미터

| 파라미터 | JSON 타입 | 기본값 | 허용 범위와 의미 |
| --- | --- | --- |
| `symbol` | string | `"005930"` | 국내주식 종목코드 6자리 |
| `row_limit` | integer | `100` | `1` 이상 `500` 이하. 서버에서 받을 당일 체결 수입니다. 최대 25페이지까지 조회합니다. |
| `observation` | object | `{}` | 서버 조회에 사용할 당일 단절 기록. date, symbol, exchange, gaps만 지정합니다. 생략하면 체결 이력만 확인합니다. |

재생할 때는 `data`에 `date`, `symbol`, `exchange`, `trades[]`, `gaps[]`를 넣습니다. 서버 조회에는 `observation`으로 당일 날짜·종목·거래소·단절 기록만 넘깁니다. 체결 이력은 REST로 읽습니다. 단절 기록의 구조는 [합성 자료](../sample.json)의 `gaps`를 참고하세요.

서버에서 최대 500행, 25페이지까지 조회합니다. 경계 체결이 없거나 누적 거래량이 이어지지 않으면 `unverified`와 사유를 반환합니다. 단절 기록이 비어 있으면 `needs_gap_log=true`입니다. 모듈이 직접 연결을 끊지는 않습니다.

### 정규장 체결 조회

CLI와 MCP는 `POST /v1/domestic/stocks/trades`를 호출할 때 `time_type`을 자동으로 정합니다. 평일 09:00:00~15:30:00(KST)을 KRX 정규장으로 보고 15시 30분 정각의 종가 체결까지 포함합니다.

| 조회 상황 | `time_type` |
| --- | --- |
| 모든 단절 구간의 직전·직후 체결이 당일 정규장에 속함 | `REGULAR` |
| 단절 기록 없이 정규장에 이력만 조회 | `REGULAR` |
| 장전·장후 체결이 섞였거나 한쪽 체결이 없음 | `ALL_EXCEPT_EXPECTED` |
| 단절 기록 없이 정규장 밖에 이력만 조회 | `ALL_EXCEPT_EXPECTED` |

`observation.gaps`가 있으면 `before.trade_time`과 `after.trade_time`을 봅니다. 예를 들어 장 마감 후에도 오전 10시에 끊겼다가 5초 뒤 재연결된 구간은 `REGULAR`로 조회합니다. 한 요청에 정규장과 시간외 기록을 섞으면 전체에 `ALL_EXCEPT_EXPECTED`를 적용합니다.

`time_type`은 REST 요청에만 들어갑니다. 연속 조회 중에는 첫 요청의 조건을 유지합니다. `data`를 전달하면 저장한 이력만 재생합니다. 별도 휴장일이나 임시 개장·마감 시각은 자동으로 반영하지 않습니다.

## 응답 필드

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `history_rows` | integer · 행 | 누적 거래량을 키로 집계한 고유 체결 이력 수 |
| `needs_gap_log` | boolean | 점검할 단절 기록이 없으면 참 |
| `unverified` | integer · 구간 | 이력만으로 수량을 확인하지 못한 구간 수 |
| `reports[].status` | string | `volume_reconciled`, `no_intervening_volume` 또는 `unverified` |
| `reports[].candidate_volume` | integer · 주 | 두 경계에서 산출한 중간 체결량 후보. 산출 가능한 때만 표시 |
| `reports[].matched_trades` | integer · 건 | 수량이 이어진 구간의 중간 체결 수 |
| `reports[].resubscribe_delay_seconds` | integer · 초 | 단절부터 재구독까지 걸린 시간 |
| `reports[].first_frame_delay_seconds` | integer 또는 null · 초 | 재구독부터 첫 체결 수신까지 걸린 시간 |

### 결과 검산

기본 데이터의 첫 구간은 중간 체결 이력으로 15주를 확인할 수 있습니다. `example.json`에서는 같은 15주가 산출돼도 경계 체결이 빠져 `unverified`로 남습니다.

누적 거래량이 맞아도 누락된 메시지의 원문이나 전송 순서를 복원할 수는 없습니다. 거래가 드문 종목은 첫 수신 지연에 체결 대기 시간도 포함됩니다. 단절 기록이 없으면 연결이 끊겼는지 판정하지 않습니다.

## 시세 조회

주식용 액세스 토큰은 조회할 프로세스의 환경 변수 `HANA_ACCESS_TOKEN`으로만 전달하세요. 모듈 폴더에서 CLI 또는 MCP 서버를 실행합니다. 기본 설정에서는 외부 API를 호출하지 않습니다.

```sh
./rust/target/release/hana-reconnect-audit --allow-live --input live.example.json
./rust/target/release/hana-reconnect-audit --allow-live --mcp
```

MCP 서버를 조회 모드로 시작해도 [요청 인수](../live.example.json)에 `live=true`를 지정해야 시세를 조회합니다. 성공하면 응답에 `source=live`가 표시됩니다. 토큰은 JSON 인수나 프롬프트에 넣지 마세요. [조회 조건과 오류 처리](../../docs/interfaces.md#시세-조회)

## 응답 검증

**정규장 조회 적용 후**  2026년 12월 29일 10시 22분에 KRX 체결을 재구독했습니다. 삼성전자는 중간 체결 13건의 합계가 1,097주, SK하이닉스는 7건의 합계가 108주였습니다. 두 종목 모두 누적 거래량으로 추산한 수량과 일치했습니다.

앞선 관측을 포함한 [조회 조건별 비교와 판정 보류 사유](../../docs/results.md#20번-정규장-체결-이력-대조)를 함께 확인하세요.

**변경 전**  같은 날 아래 구간에서는 `ALL_EXCEPT_EXPECTED`로 조회했습니다. 중간 거래량은 재접속 직후 처음 받은 체결 수량을 제외한 값입니다.

| 종목과 관측 시각 (KST) | 중간 거래량 추정 | 당일 체결 이력과 대조한 결과 |
| --- | ---: | --- |
| NAVER 09:14 | 0주 | 단절 사이에 추가 체결이 없었습니다. |
| 삼성전자 09:14 | 191주 | 중간 이력이 이어지지 않아 `unverified`로 남겼습니다. |
| SK하이닉스 09:17 | 1,143주 | 이력에서 확인한 수량은 705주였습니다. 누적 거래량이 세 곳에서 이어지지 않아 확정하지 않았습니다. |
| NAVER 09:20 | 134주 | 사이에 발생한 체결 5건의 합계와 일치해 `volume_reconciled`로 판정했습니다. |

같은 자료를 Python과 Rust의 CLI·MCP에 입력한 결과는 종목별로 일치했습니다. `unverified`는 수신 누락을 확정할 근거가 부족하다는 뜻입니다.

**2026년 12월 28일**  당일 체결 이력 100행에서 누적 거래량을 기준으로 고유 체결 76개를 확인했습니다. 단절 기록이 없어 `needs_gap_log=true`가 반환됐고 재접속 구간의 거래량은 판정하지 않았습니다.

[조회 인수](../live.example.json) · [전체 검증 결과](../../docs/results.md#응답-검증)

## Python과 Rust 성능 비교

같은 거래일의 KRX 체결 100,000건과 단절 기록 100개 · 합성 데이터 8,372,218바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](../bench/result.json) · [측정 방법](../../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 375.660 | 87.56 | 64.809 | 312.108 | 673.509 | 2.6 | 93.28 | 13,455 |
| Rust | 212.828 | 99.25 | 1.860 | 146.135 | 180.231 | 6.7 | 106.88 | 13,455 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.47배, 최대 RSS는 1.15배였습니다.

AMD Ryzen 5 3600 · Docker Linux x86_64 · CPU 4개 한도 · 메모리 5 GiB · Python 3.11.2 · rustc 1.91.1 release

CLI 실행 시간과 MCP 서버 시작 시간은 각각 5회 측정했습니다. MCP 호출은 회차마다 2회 예열한 뒤 4회씩, 언어별로 총 20회 측정했습니다. 외부 시세 조회와 AI 모델의 응답 시간은 제외했습니다.

### 재현 명령

모듈 폴더에서 [테스트 케이스](../tests/cases.json)를 실행한 뒤 두 구현에 [같은 합성 데이터](../bench/workload.py)를 넣어 측정합니다. Windows에서 MCP 서버의 메모리를 측정하려면 psutil이 필요합니다. Linux에서 CLI의 메모리는 GNU time으로 측정합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
cargo test --locked --manifest-path rust/Cargo.toml
python tests/check.py
python bench/compare.py --calls 4 --rounds 5 --warmup 2
```

## 공식 문서

[실시간 API 사용 안내](https://developers.hanaw.com/apis/websocket-guide) · [국내주식 실시간 체결 구독 한국거래소(KRX)](https://developers.hanaw.com/apis/domestic-stock/websocket/trades/krx) · [국내주식 당일 체결 조회](https://developers.hanaw.com/apis/domestic-stock/quotes/get-trade) · [KRX 정규장과 동시호가](https://developers.hanaw.com/guides/order-policy)
