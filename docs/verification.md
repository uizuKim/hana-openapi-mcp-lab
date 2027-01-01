# 기능 검사와 벤치마크 재현

[모듈별 결과](results.md) · [CLI와 MCP 명세](interfaces.md) · [모듈 목록](../README.md)

| 검증 대상 | 입력 | 통과 기준 |
| --- | --- | --- |
| 계산 규칙 | 모듈별 합성 자료와 오류 사례 | 두 언어의 CLI·MCP 결과가 기대값과 일치 |
| 입력 처리 | 필드 누락, 자료형 변경, 경계값 | 두 MCP 구현의 결과 또는 오류 코드가 일치 |
| 서버 요청 | 공개 명세와 모의 응답 | 경로, 필수 필드, 자료형, 허용값과 채널 일치 |
| 응답 검증 | 조회 응답의 집계값 | 유효 행, 비교 건수, 제외 사유를 모듈별로 확인 |
| 성능 | 두 구현에 같은 합성 JSON 전달 | 계산값 일치 확인 후 시간과 메모리를 기록 |

## 로컬에서 확인하기

저장소 루트에서 Python 3.10 이상과 Rust 1.91 이상으로 실행하세요. 처음 빌드할 때는 Cargo가 의존성을 내려받을 수 있습니다. 아래 검사는 하나증권 서버에 접속하지 않습니다.

```sh
python tools/check_all.py
python tools/check_all.py 1 7 16 --offline
python tools/check_inputs.py
```

- [전체 검사](../tools/check_all.py)는 모듈마다 `tests/check.py`를 실행합니다. 같은 합성 데이터와 오류 사례를 Python CLI, Rust CLI, Python MCP, Rust MCP에 넣어 결과를 기대값과 대조합니다. 조회 권한이나 토큰이 없는 시세 요청을 거부하는지도 검사합니다.
- [입력 비교](../tools/check_inputs.py)는 필드를 하나씩 지우거나 `null`과 빈 문자열을 넣어 봅니다. 인수의 자료형과 경계값을 바꿨을 때 두 MCP 서버의 응답과 오류 코드가 일치하는지도 확인합니다.

공통 검사 도구의 기본 빌드 경로는 저장소의 `target`입니다. 모듈을 직접 빌드하면 해당 모듈의 `rust/target`을 사용합니다. `CARGO_TARGET_DIR`을 설정했다면 그 경로가 우선합니다. Python의 `-O` 옵션은 검증용 단언문을 생략하므로 끄고 실행하세요.

### MCP와 로컬 통신

전체 검사로 Rust 바이너리를 먼저 빌드하세요. 다음 명령은 별도의 Python 가상 환경에서 실행할 수 있습니다.

```sh
python -m pip install "mcp==1.30.0"
python tools/check_all.py --skip-build --sdk
```

`--sdk`로 실행하면 공식 MCP Python 클라이언트가 서버 초기화, 도구 목록 조회, 합성 데이터 호출과 오류 처리를 검사합니다. 실제 앱 키나 시세 조회 권한은 필요 없습니다.

## 공식 명세와 요청 대조

[하나증권 OpenAPI 명세](https://developers.hanaw.com/openapi.json)를 내려받아 로컬에서 검사합니다. Windows PowerShell에서는 `curl.exe`를 쓰세요.

```sh
curl --fail --location https://developers.hanaw.com/openapi.json --output openapi.local.json
python tools/check_requests.py openapi.local.json --rust
```

[요청 검사](../tools/check_requests.py)는 `live.example.json`을 읽고 한국 시각을 고정한 상태에서 요청을 생성합니다. 명세의 응답 예시를 이용해 필수 필드 누락, 미정의 필드, 자료형, 허용값과 연속조회 키를 검사합니다. 실제 요청은 전송하지 않습니다.

`--rust`를 지정하면 모듈의 `logic.rs`와 [모의 통신 코드](../tools/request_probe.rs)를 임시 폴더에서 빌드합니다. 두 구현이 생성한 요청 경로와 본문, 실시간 채널, 종목, 수집 시간을 비교합니다. Cargo 의존성은 미리 받아 두세요.

## 주석 검증

[주석 검사](../tools/check_comments.py)는 Python과 Rust 코드에 인용한 공식 필드 설명이 일치하는지 확인합니다. 원문은 [개발자센터 문서 색인](https://developers.hanaw.com/llms.txt)에서 찾을 수 있습니다.

| 태그 | 읽는 법 |
| --- | --- |
| `@source` | 출처 URL과 API 이름을 확인합니다. |
| `@field` | 응답이나 요청의 필드 경로와 자료형을 표시합니다. |
| `@official` | 개발자센터 필드 설명에서 짧게 인용한 원문입니다. |
| `@rule` | 이 모듈에서 정한 계산 기준입니다. |
| `@edge` | 자료가 부족하거나 값이 모호할 때의 처리 방식입니다. |

```sh
python tools/check_comments.py --fetch
python tools/check_comments.py
```

첫 명령은 공개 Markdown 문서를 `target/official-docs`에 저장합니다. 두 번째 명령은 저장한 문서만 읽습니다. `--cache 폴더명`으로 저장 위치를 바꿀 수 있습니다. 각 `@field`의 설명을 바로 앞 `@source`가 가리키는 문서의 표와 대조합니다. 차이가 있으면 필드와 출처 URL을 출력하며 원문을 자동으로 덮어쓰지 않습니다.

## 성능

### 측정값의 의미

| 항목 | 단위 | 측정 범위 |
| --- | --- | --- |
| CLI P50 | ms | 프로세스 시작부터 JSON 출력과 종료까지의 중앙값 |
| MCP 시작 P50 | ms | 초기화와 첫 도구 목록을 받을 때까지의 중앙값 |
| MCP P50·P95 | ms | 예열 후 실행 중인 서버의 요청별 응답 시간 |
| 호출/초 | 회/초 | 순차 호출 수를 응답 시간 합계로 나눈 값 |
| 최대 RSS | MiB | 프로세스가 사용한 최대 상주 메모리 |
| 본문 | 바이트 | MCP 텍스트 응답의 UTF-8 크기 |

### 절차

1. 두 구현에 같은 합성 JSON을 넣고 계산 결과부터 대조합니다. Rust는 릴리스 빌드를 사용합니다. 측정 회차마다 두 구현의 실행 순서를 바꿉니다.
2. CLI 실행 시간은 프로세스 시작부터 종료까지 측정합니다. MCP 시작 시간은 서버 초기화와 첫 도구 목록을 받을 때까지 걸린 시간을 포함합니다.
3. 실행 중인 MCP 서버에 요청을 한 건씩 보냅니다. 요청 본문을 직렬화한 직후부터 응답 한 줄을 받을 때까지 측정합니다. AI 모델과 외부 API는 호출하지 않습니다.
4. P95는 응답 시간을 오름차순으로 정렬한 뒤 전체 건수의 95%를 올림해 얻은 순번의 값입니다. 처리량은 전체 호출 수를 응답 시간 합계로 나눠 초당 호출 수로 표시합니다. 응답 본문은 MCP 텍스트의 UTF-8 바이트 수만 세고 구조화 응답과 전송 헤더는 제외합니다.
5. Linux에서 MCP 서버의 최대 상주 메모리는 프로세스별 VmHWM으로 확인합니다. CLI는 GNU time으로 최대 RSS를 별도 측정합니다. 입력과 실행 환경이 바뀌면 측정값도 달라집니다.

### 01번 재현 예시

저장소 루트에서 시작하세요. 전체 검사를 마친 상태에서 아래 명령을 실행하면 모듈 폴더 안에 릴리스 바이너리를 별도로 빌드합니다. `CARGO_TARGET_DIR`을 지정했다면 그 설정이 우선합니다.

```sh
cd 01-flow-price
cargo build --release --locked --manifest-path rust/Cargo.toml
python tests/check.py
python bench/compare.py --calls 200 --rounds 5 --warmup 20
```

[입력 생성 코드](../01-flow-price/bench/workload.py)와 [원본 측정값](../01-flow-price/bench/result.json)을 함께 확인하세요. Linux에서 CLI 메모리를 측정하려면 GNU time이, Windows에서 MCP 메모리를 측정하려면 psutil이 필요합니다. 모듈마다 입력 크기와 반복 횟수가 다릅니다. 응답 시간 차이가 작다면 같은 환경에서 여러 차례 측정해 분포를 비교하세요.
