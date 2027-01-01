# 14 · 코스피200 옵션의 등가격 주변 콜·풋 비교 · Rust

등가격(ATM) 주변에서 같은 행사가의 콜과 풋을 짝지어 내재변동성(IV)과 미결제약정(OI)을 비교합니다.

[계산식과 해석](../README.md) · [실행 코드](src/main.rs) · [계산 로직과 공식 필드 설명](src/logic.rs) · [Python 구현](../python/README.md)

## CLI

`14-option-pairs` 폴더에서 Rust 1.91 이상과 Cargo로 빌드하세요. 컴파일할 때 [입력 스키마](../contract.json)와 [합성 데이터](../sample.json)를 바이너리에 포함하므로 두 파일 중 하나라도 수정했다면 다시 빌드해야 합니다.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml
./rust/target/release/hana-option-pairs
./rust/target/release/hana-option-pairs --input example.json
```

Windows에서는 실행 파일 이름에 `.exe`를 붙이세요. `CARGO_TARGET_DIR`을 지정했다면 해당 경로 아래 `release` 폴더에 바이너리가 생성됩니다.

입력 파일을 생략하면 기본값으로 계산합니다.

**[예시 입력](../example.json)으로 실행한 결과**

비교 범위를 등가격으로 좁히면 500포인트 콜·풋 한 쌍만 남습니다.

`--input -`를 지정하면 표준 입력에서 JSON 객체 하나를 읽습니다. 기본 데이터로 계산한 응답에는 `source=sample`, 직접 전달한 `data`로 계산한 응답에는 `source=replay`가 표시됩니다.

## 로컬 MCP

```sh
./rust/target/release/hana-option-pairs --mcp
```

[클라이언트 등록](../../docs/mcp-clients.md)과 초기화를 마친 뒤 `hana_option_pairs` 도구를 호출하세요. stdio로 JSON-RPC 요청 한 줄을 보냅니다. `arguments`에는 [예시 입력](../example.json)을 그대로 넣었습니다.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"hana_option_pairs","arguments":{"radius":0}}}
```

호출에 성공하면 `result.isError=false`이고 `result.structuredContent`에 CLI와 같은 JSON 객체가 담깁니다. [호출 순서와 오류 처리](../../docs/interfaces.md)

## 요청 파라미터

| 파라미터 | JSON 타입 | 기본값 | 허용 범위와 의미 |
| --- | --- | --- |
| `exchange` | string | `"KOSPI200_OPTION"` | `KOSPI200_OPTION` · `KOSPI200_WEEKLY_OPTION`. 주간 상품군 |
| `month` | integer | `1` | `1` 이상 `11` 이하. 월물 순번. 1은 최근월 |
| `radius` | integer | `2` | `0` 이상 `20` 이하. 등가격 상하 행사가 개수 |

`data.CALL[]`과 `data.PUT[]`에서 `atm_code=FUTURES` 행을 뺍니다. `strike_price`를 0.01포인트 단위의 정수로 변환해 짝을 맞추고 `implied_volatility`와 `open_interest_quantity`를 읽습니다.

등가격 행사가가 없거나 둘 이상이면 `incomplete_session`을 반환합니다. 콜 또는 풋 한쪽에서 같은 행사가가 중복되면 `invalid_data`로 처리합니다. 위클리 옵션은 상품별로 조회 가능한 월물 순번을 확인하세요.

## 응답 필드

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `month` | integer · 순번 | 최근월을 1로 시작하는 `contract_month_index` |
| `atm` | number · 포인트 | API가 등가격으로 표시한 행사가 |
| `pairs[].strike` | number · 포인트 | 비교 대상 행사가 |
| `pairs[].call` | object 또는 null | 콜의 `symbol`, `iv`, `oi`. 풋은 `put`에 같은 구조로 기록 |
| `pairs[].call.iv` | number · API 수치 | 콜 내재변동성. 별도 단위 변환 없음 |
| `pairs[].call.oi` | integer · 계약 | 콜 미결제약정 수량 |

### 결과 검산

기본값으로 실행하면 마지막 행의 `put`은 `null`입니다. `radius=0`으로 좁히면 등가격 500포인트 한 행만 남습니다.

공식 필드 설명에 IV 단위가 명시돼 있지 않아 응답의 원래 척도를 유지합니다. 결측값을 0으로 채우면 행사가별 비교가 왜곡됩니다. 콜과 풋의 조회 시각이 다를 수 있고 OI만으로는 투자자별 포지션을 추정할 수 없습니다.

## 시세 조회

국내파생용 액세스 토큰은 조회할 프로세스의 환경 변수 `HANA_ACCESS_TOKEN`으로만 전달하세요. 모듈 폴더에서 CLI 또는 MCP 서버를 실행합니다. 기본 설정에서는 외부 API를 호출하지 않습니다.

```sh
./rust/target/release/hana-option-pairs --allow-live --input live.example.json
./rust/target/release/hana-option-pairs --allow-live --mcp
```

MCP 서버를 조회 모드로 시작해도 [요청 인수](../live.example.json)에 `live=true`를 지정해야 시세를 조회합니다. 성공하면 응답에 `source=live`가 표시됩니다. 토큰은 JSON 인수나 프롬프트에 넣지 마세요. [조회 조건과 오류 처리](../../docs/interfaces.md#시세-조회)

## 응답 검증

등가격을 포함한 5개 행사가에서 콜과 풋을 대조했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](../live.example.json) · [전체 검증 결과](../../docs/results.md#응답-검증)

## Python과 Rust 성능 비교

콜 5,000행과 풋 5,000행 · 합성 데이터 1,210,593바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](../bench/result.json) · [측정 방법](../../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 163.088 | 29.33 | 72.752 | 62.774 | 78.725 | 16.6 | 31.91 | 631 |
| Rust | 57.488 | 23.21 | 2.053 | 38.141 | 53.542 | 26.7 | 25.59 | 631 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.61배, 최대 RSS는 0.80배였습니다.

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

[국내옵션 월물별 종목 시세 조회](https://developers.hanaw.com/apis/domestic-derivatives/quotes/get-option-chain)
