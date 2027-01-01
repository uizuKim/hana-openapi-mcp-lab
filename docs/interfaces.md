# CLI와 로컬 MCP 인터페이스

[모듈 목록](../README.md) · [AI 앱 연결](mcp-clients.md) · [검증 결과](results.md) · [금융 데이터 해석](analysis.md)

모듈마다 MCP 도구가 하나씩 있습니다. 같은 모듈은 Python과 Rust에서 도구 이름, 인수, 응답 필드와 오류 코드가 같습니다. 아래 예시는 `01-flow-price` 모듈을 사용합니다. 저장소 루트에서 실행하세요.

## 파일 구성

| 파일 | 용도 |
| --- | --- |
| [contract.json](../01-flow-price/contract.json) | `tool.name`, `tool.inputSchema`, 허용된 조회 경로와 오류 코드 |
| [sample.json](../01-flow-price/sample.json) | 기본 계산에 쓰는 합성 자료. 직접 재생할 때는 이 구조를 `data`의 값으로 사용 |
| [example.json](../01-flow-price/example.json) | CLI 입력 또는 MCP `arguments`에 그대로 전달할 JSON 객체 |
| [live.example.json](../01-flow-price/live.example.json) | 시세 조회 인수. 17번은 오프라인 계산 전용 |
| [python/logic.py](../01-flow-price/python/logic.py) 및 [rust/src/logic.rs](../01-flow-price/rust/src/logic.rs) | 시세 수집, 필드 변환, 계산 규칙과 예외 처리 |
| [tests/cases.json](../01-flow-price/tests/cases.json) | 재현 입력, 기대값과 예상 오류 코드 |
| [bench/result.json](../01-flow-price/bench/result.json) | 측정 환경, 입력 크기, 반복 횟수, 시간과 메모리 |

## 입력과 자료 출처

입력은 UTF-8로 인코딩한 JSON 객체 하나입니다. 종목코드는 앞자리 0이 사라지지 않도록 문자열로 전달합니다. 인수를 생략하면 모듈의 기본값을 적용합니다. 인수별 자료형과 허용 범위는 `contract.json`에서 확인하세요.

| 성공 응답의 `source` | 입력 조건 | 실행 조건 |
| --- | --- | --- |
| `sample` | `data` 없이 기본값 또는 계산 조건만 전달 | 네트워크 연결 없음 |
| `replay` | `data`에 재생할 객체 전달 | 네트워크 연결 없음 |
| `live` | `live=true` | `--allow-live`와 상품별 액세스 토큰 필요 |

`data`와 `live=true`를 함께 지정할 수 없습니다. 17번은 로컬 계산만 지원합니다.

### CLI

```sh
python 01-flow-price/python/main.py --input 01-flow-price/example.json
cargo build --locked --release --manifest-path 01-flow-price/rust/Cargo.toml
./01-flow-price/rust/target/release/hana-flow-price --input 01-flow-price/example.json
```

위 경로는 모듈을 직접 빌드했을 때의 기본값입니다. 공통 검사 도구로 빌드했다면 `target/release`를 사용합니다. `CARGO_TARGET_DIR`을 지정했다면 그 경로의 `release` 폴더를 확인하세요. Windows에서는 파일 이름에 `.exe`를 붙입니다.

`--input -`를 지정하면 표준 입력에서 JSON을 읽습니다. 아래 명령은 PowerShell과 POSIX 셸에서 실행할 수 있습니다.

```sh
echo '{"symbols":["005930","000660"],"days":5}' | python 01-flow-price/python/main.py --input -
```

성공하면 표준 출력에 JSON 결과를 쓰고 종료 코드 0을 반환합니다. 입력 파일을 열지 못하거나 계산이 실패하면 오류 객체와 종료 코드 1을 반환합니다. `--input`과 `--mcp`를 함께 쓰면 종료 코드는 2입니다.

### 재생 예시

아래 코드는 [합성 자료](../01-flow-price/sample.json)에서 한 종목만 골라 다시 계산합니다. 표준 입력으로 보낸 JSON 객체는 MCP의 `arguments`에도 그대로 쓸 수 있습니다.

```python
import json
from pathlib import Path
import subprocess
import sys

root = Path("01-flow-price")
sample = json.loads((root / "sample.json").read_text(encoding="utf-8"))
args = {"symbols": ["005930"], "days": 5, "data": {"005930": sample["005930"]}}
run = subprocess.run(
    [sys.executable, str(root / "python/main.py"), "--input", "-"],
    input=json.dumps(args).encode("utf-8"),
    capture_output=True,
    check=True,
)
out = json.loads(run.stdout)
assert out["source"] == "replay"
assert out["matches"][0]["return_pct"] == -5.0
```

## 시세 조회

시세를 조회하려면 [하나증권 개발자센터](https://developers.hanaw.com/)에서 안내하는 상품별 액세스 토큰이 필요합니다. 해당 토큰은 조회 권한을 부여한 프로세스에만 `HANA_ACCESS_TOKEN`으로 전달하세요. 인증 정보는 JSON, 프롬프트, Git에 넣지 마세요. 01~20번 모듈은 토큰 발급, 주문 전송, 계좌 조회를 지원하지 않습니다.

| 구분 | 모듈 | 시세를 조회하는 방식 |
| --- | --- | --- |
| 국내외 주식·지수 | 01~12, 16, 20 | REST |
| 국내 선물·옵션 | 13, 14 | REST |
| 해외선물 | 15 | REST |
| 국내주식 실시간 호가 | 18 | WebSocket |
| 국내주식 실시간 체결과 분봉 | 19 | WebSocket과 REST |

프로세스를 `--allow-live`로 시작하고 입력에 `live=true`를 지정해야 외부 API를 호출합니다. 첫 명령은 [01번의 조회 조건](../01-flow-price/live.example.json)으로 일봉과 수급을 대조합니다. 두 번째 명령은 MCP 서버를 시작하고 클라이언트의 요청을 기다립니다.

```sh
python 01-flow-price/python/main.py --allow-live --input 01-flow-price/live.example.json
python 01-flow-price/python/main.py --allow-live --mcp
```

- `--allow-live` 없이 `live=true`를 보내거나 `live=true`와 `data`를 함께 보내면 `live_disabled_or_mixed`를 반환합니다. 토큰이 없으면 `missing_token`을 반환합니다.
- REST 응답은 HTTP 상태와 본문의 업무 코드 `code`를 함께 확인합니다. 분석 모듈의 시세 조회에서 업무 코드가 `MC0000`과 다르면 `invalid_response`로 처리합니다. 여러 종목을 조회했다면 `excluded`에서 종목별 제외 사유도 확인하세요.
- 여러 프로세스가 같은 앱 키를 쓴다면 전체 요청 수를 합산해 [호출 한도](https://developers.hanaw.com/apis/rate-limit)를 관리해야 합니다. 실시간 시세를 구독하기 전에는 [17번 구독 한도 계산](../17-subscription-budget/)을 사용할 수 있습니다.

## MCP stdio 호출

```sh
python 01-flow-price/python/main.py --mcp
```

JSON-RPC 메시지를 표준 입력에 한 줄씩 보내고 표준 출력에서 같은 `id`의 응답을 찾습니다. `--input`과 `--mcp`는 함께 쓰지 않습니다. 아래는 `2025-11-25` 프로토콜로 초기화하는 예시입니다. 클라이언트가 초기화와 도구 목록 조회를 처리한다면 `tools/call`에 넣을 인수만 준비하세요.

```jsonl
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"local-example","version":"1.0"}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/list"}
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"hana_flow_price","arguments":{"symbols":["005930","000660"],"days":5}}}
```

1. `initialize` 응답에서 프로토콜 버전과 `capabilities.tools`를 확인합니다.
2. `notifications/initialized`는 알림이므로 응답을 기다리지 않습니다.
3. `tools/list`의 `result.tools[0].inputSchema`에서 인수와 허용 범위를 확인합니다.
4. `tools/call` 응답의 `result.structuredContent`에는 CLI와 같은 JSON 객체가 담깁니다. `result.content[0].text`는 같은 결과를 직렬화한 JSON 문자열입니다.

기본 데이터로 실행하면 출처는 `sample`입니다. 005930은 `matches`, 000660은 `other`에 포함됩니다. 두 응답 필드를 모두 합산하면 중복 집계되므로 한쪽만 읽으세요.

`2026-07-28` 방식의 `server/discover` 요청과 `_meta` 사용 예는 [통합 검사](../01-flow-price/tests/check.py)에 있습니다. [SDK 검사 절차](verification.md#mcp와-로컬-통신)에서 연결과 오류 응답을 재현할 수 있습니다.

## 오류를 읽는 순서

| 확인 위치 | 의미 | 처리 예 |
| --- | --- | --- |
| JSON-RPC 최상위 `error` | 메시지 형식, 메서드 또는 도구 이름 오류 | 도구 이름이 다르면 `-32602`. `tools/list`로 이름 확인 |
| `result.isError=true` | 해당 도구 실행 실패 | `structuredContent.error`에서 `unknown_argument`, `out_of_range`, `no_frames` 등 확인 |
| `result.isError=false` | 계산 함수가 정상 종료 | `source`와 모듈별 제외·누락·보류 항목 확인 |

01번에 `days=0`을 보내면 `out_of_range`로 호출이 실패합니다. 기본 데이터에서 035420의 수급이 하루 빠졌을 때는 호출이 성공합니다. 이 종목의 제외 사유는 `excluded`에 `missing_flows`로 남습니다.

| 모듈 | 결과를 확정하기 전에 읽을 필드 |
| --- | --- |
| [04 연속 상승 검증](../04-claim-check/) | `verdict`가 문자열 `insufficient`이면 관측 부족. 불리언과 구분 |
| [16 연속조회 무결성](../16-page-audit/) | `stop=more`이면 다음 페이지가 남아 있음. `conflicts`와 `cycles`도 확인 |
| [18 호가 비교](../18-venue-asks/) | `latest.status`와 `last_comparable`을 구분. 마지막 비교 성공 시각은 최신 수신 시각보다 이를 수 있음 |
| [19 체결·분봉 대조](../19-minute-reconcile/) | `time_label`과 `compared`를 먼저 확인한 뒤 `differences` 해석 |
| [20 재접속 검증](../20-reconnect-audit/) | `needs_gap_log`와 `unverified`를 확인한 뒤 구간별 `reports[].status` 해석 |
