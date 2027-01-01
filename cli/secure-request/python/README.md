# Python · 토큰 관리와 서명 요청, 실시간 시세

Python 3.10 이상을 사용합니다. Windows에서는 표준 라이브러리로 자격 증명 관리자에 접근합니다. Linux에는 Secret Service와 `/usr/bin/secret-tool`이 필요합니다. macOS에서는 `python -m pip install -r requirements.txt`로 키체인 연동 패키지를 설치하세요. 기존 항목은 삭제하지 않고 값을 갱신합니다. 다른 실행 파일에서 같은 항목을 읽을 때는 값 교체 후에도 macOS가 접근 승인을 다시 요청할 수 있습니다.

아래 명령은 `secure-request/python` 폴더에서 실행합니다. [공통 옵션과 응답 규격](../README.md) · [Rust 구현](../rust/README.md)

## 패키지 설치

0.5.0부터 [패키지와 실행 명령](../../docs/cli.md#패키지-설치)이 바뀝니다. [이용 조건](../README.md#이용-조건)을 확인하세요.

Rust 버전도 설치했다면 `trading-openapi-secure` 명령이 어느 쪽을 실행하는지 먼저 확인하세요.

~~~sh
uv tool install ..
trading-openapi-secure config show --json
~~~

## 터미널 환경설정

`python trading_openapi_secure.py --profile main config`로 [이 도구의 설정](../README.md#터미널-환경설정)을 엽니다. 요청 방식과 시세 구독 기본값은 프로필별로 관리합니다. 앱 키와 토큰은 운영체제 보관함을 사용합니다.

`python trading_openapi_secure.py --profile main config show --json`으로 현재 값을 읽을 수 있습니다. 같은 사용자의 Python과 Rust가 [설정 파일](../../docs/cli.md#터미널-환경설정)을 공유합니다.

## 첫 실행

`--dry-run`으로 단건과 일괄 요청을 점검하세요. 응답의 `signed`는 실제 전송 시 요청에 서명할지를 나타냅니다.

~~~sh
python trading_openapi_secure.py request --url /v1/domestic/stocks/quotes/full --body ../example.json --dry-run
python trading_openapi_secure.py request --batch ../mixed.example.json --mode async --jobs 4 --dry-run
~~~

조회할 상품만 등록하세요. 터미널에 App Key와 App Secret을 입력하면 됩니다. 같은 프로필에 해당 상품이 등록돼 있으면 `configure`가 중단됩니다.

~~~sh
python trading_openapi_secure.py --profile main configure --product 010
python trading_openapi_secure.py --profile main configure --product 210
python trading_openapi_secure.py --profile main configure --product 220
python trading_openapi_secure.py --profile main status
python trading_openapi_secure.py --profile main request --url /v1/domestic/stocks/quotes/full --body ../example.json --mode sync
python trading_openapi_secure.py --profile main request --batch ../mixed.example.json --mode async --jobs 4 --format jsonl
~~~

[혼합 예시](../mixed.example.json)에서는 국내주식, 해외주식, 국내선물, 해외선물 순으로 요청합니다. 상품 코드는 차례로 `010`, `010`, `210`, `220`입니다. 국내·해외주식은 토큰과 초당 10회 한도를 공유하고 두 파생상품 계좌는 토큰과 한도를 따로 관리합니다. 선물 만기가 지났다면 조회할 월물의 시세용 코드를 넣으세요.

조회만 요청하면 앱 키가 없는 상품은 건너뜁니다. 해당 항목에 `product_not_configured`와 `attempts=0`을 반환합니다. 주문이 섞여 있고 필요한 키가 하나라도 없으면 배열 전체를 중단합니다. [상품별 경로](../README.md#계좌별-앱-키-선택) · [단일 키 이전](../README.md#이전-버전에서-옮기기)

첫 조회 때 토큰을 발급합니다. 이후에는 캐시된 토큰이 없거나 만료까지 10분 이하로 남으면 발급합니다. 조회 중 서버가 토큰을 거절하면 `401 / EGW00121`일 때만 최신 토큰을 확인하고 필요하면 재발급한 뒤 한 번 재시도합니다. 토큰 원문은 출력하지 않습니다. 같은 앱 키로 새 토큰을 발급하면 다른 프로그램이 보관한 이전 토큰도 무효가 됩니다. [인증 안내](https://developers.hanaw.com/guides/authentication)

## 웹소켓으로 체결과 호가 받기

실시간 시세를 받으려면 `websockets` 16이 필요합니다. `--list`와 `--dry-run`은 패키지 설치나 토큰 없이 실행할 수 있습니다.

~~~sh
python -m pip install -r requirements.txt
python trading_openapi_secure.py stream --list --product 010
python trading_openapi_secure.py stream --batch ../streams.example.json --dry-run
python trading_openapi_secure.py --profile main stream --channel domestic.stocks.trades.krx --symbols 005930,000660 --seconds 30
python trading_openapi_secure.py --profile main stream --batch ../streams.example.json --max-events 100 --seconds 60 > ticks.jsonl 2> events.jsonl
~~~

[subscriptions.py](subscriptions.py)가 채널과 종목코드를 검증하고 앱 키별로 30건씩 연결을 나눕니다. [stream.py](stream.py)는 연결마다 수신 스레드를 하나씩 둡니다. 각 연결은 초당 최대 두 건을 발신하고 30초마다 공유 토큰을 확인합니다. 연결이 끊기면 구독 목록을 복원합니다.

시세 파일에 가격과 수량은 문자열로 저장됩니다. 수익률이나 거래대금을 계산할 때 `decimal.Decimal`로 변환하세요. `events.jsonl`의 `first_message`로 종목별 첫 수신을, `resumed`로 재접속 이후 수신 재개를 확인합니다. [채널별 입력 키와 오류 처리](../README.md#실시간-시세-구독)

## 다른 프로그램에서 호출하기

요청마다 `id`를 지정하고 두 건을 JSON 배열로 묶어 표준 입력으로 넘깁니다. 이 예시는 입력만 검증합니다. 등록한 프로필로 시세를 조회하려면 `--dry-run`을 빼세요. 응답 본문을 로그에 남기지 않도록 요청 ID와 상품 코드, 처리 결과만 출력합니다.

~~~python
import json
import subprocess
import sys

requests = [
    {
        "id": code,
        "url": "/v1/domestic/stocks/quotes/full",
        "body": {"symbol": code, "exchange": "KRX"},
    }
    for code in ("005930", "000660")
]
cmd = [
    sys.executable,
    "trading_openapi_secure.py",
    "--profile",
    "main",
    "request",
    "--batch",
    "-",
    "--mode",
    "async",
    "--jobs",
    "4",
    "--dry-run",
]
proc = subprocess.run(
    cmd, input=json.dumps(requests).encode("utf-8"), stdout=subprocess.PIPE
)
result = json.loads(proc.stdout)
if isinstance(result, dict):
    raise SystemExit(result["error"])
for row in result:
    print(
        row["id"],
        row["product"],
        row.get("code"),
        row.get("error"),
        row.get("dry_run", False),
    )
raise SystemExit(proc.returncode)
~~~

`json`은 입력 순서대로, `jsonl`은 완료 순서대로 반환합니다. 일부 항목만 실패해도 프로세스 종료 코드는 1입니다. 응답부터 읽고 어떤 항목을 재조회할지 정하세요. **주문은 자동으로 재전송하지 않습니다.** [실행 결과 해석](../README.md#실행-결과)

## 구현과 성능

- [auth.py](auth.py)와 [vault.py](vault.py)는 프로필과 토큰을 관리합니다. [limits.py](limits.py)는 Rust와 파일 잠금을 공유해 토큰 발급·조회·주문·재시도 횟수를 합산합니다.
- [protocol.py](protocol.py)는 URL과 요청 필드를 검증하고 원문 바이트로 서명합니다. [client.py](client.py)는 `ThreadPoolExecutor`로 독립적인 요청을 동시에 처리합니다. 비동기로 실행해도 앱 키당 초당 10회 한도는 같습니다.

| 작업 | Python P50 / P95 | Rust P50 / P95 |
| --- | ---: | ---: |
| 단건 입력 검증 (ms) | 87.740 / 94.445 | 2.633 / 3.474 |
| 100건 동기 검증 (ms) | 103.067 / 141.652 | 3.633 / 4.928 |
| 100건 비동기 검증 · 동시 4건 (ms) | 110.084 / 116.276 | 6.797 / 7.726 |
| 혼합 100건 비동기 검증 · 동시 4건 (ms) | 108.816 / 112.660 | 7.198 / 8.496 |
| 웹소켓 구독 60건 검증 (ms) | 90.984 / 126.431 | 1.958 / 3.402 |
| 서명 1건 (μs) | 4.175 / 4.507 | 0.929 / 1.057 |

개인 설정의 영향을 제외하기 위해 CLI에는 `--no-config`를 적용했습니다.

Linux x86_64에서 Python 3.11.2와 Rust 1.91.1 릴리스 빌드를 각각 3회 예열한 뒤 31회 측정했습니다. 웹소켓 항목은 60건을 두 연결에 배분하는 작업입니다. 입력 검증 시간은 `--dry-run` 프로세스가 시작한 시점부터 JSON을 출력하고 종료할 때까지 측정했습니다. 서명은 회차마다 공식 예시를 2,000번 계산한 뒤 건당 평균 시간의 분포를 구했습니다. [측정값](../checks/performance.json)

서명 벤치마크에서는 네트워크와 OS 저장소 접근 시간을 제외했습니다. [전체 측정 조건](../README.md#성능-비교)

## 검증

~~~sh
python -B ../checks/test_python.py
python -B ../checks/test_stream.py
~~~

실제 계좌나 외부 API 없이 토큰 만료 직전의 갱신과 동시 재발급, [공식 서명 예시](../checks/signature.json), 전송 바이트, 오류별 재시도, 민감 정보 마스킹과 최근 1초의 요청 건수를 검사합니다.

두 구현을 교차 검증하려면 Rust 1.91 이상이 필요합니다. `python -B ../checks/run.py`로 두 CLI의 결과를 대조합니다. `--bench`를 추가하면 로컬 처리 시간도 측정합니다. `--native-store`를 지정한 경우에만 OS 저장소에 임시 자격 증명을 만들고 두 구현에서 읽을 수 있는지 확인한 뒤 삭제합니다.

## 상주 엔진 권한

[EngineGrants](engine_access.py)는 외부 프로그램이 Rust 엔진을 실행할 때 쓰는 보조 모듈입니다. 세션마다 프로그램별 인증값을 새로 만들고 전용 파이프로 전달합니다. [실행 예제와 권한 목록](../ENGINE.md#프로그램별-권한)을 참고하세요. Python 단독 요청은 기존 확인 절차를 유지합니다.
