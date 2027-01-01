# Python · 매매 요청 입력값 검사

Python 3.10 이상이 필요합니다. 소스를 직접 실행할 때는 `python -m pip install "apsw>=3.54.0.0,<4"`로 SQLite 드라이버를 설치합니다. 패키지를 설치하면 함께 설치됩니다. 이 폴더에서 `trading_openapi_order_check.py`를 실행하거나 저장소 루트에서 `python order-check`를 실행하세요.

[uvx로 바로 실행](../../docs/cli.md#powershell) · [입력 규격과 검사 기준](../README.md) · [Rust 구현](../rust/README.md)

## 패키지 설치

0.3.0부터 [패키지와 실행 명령](../../docs/cli.md#패키지-설치)이 바뀝니다. [이용 조건](../README.md#이용-조건)을 확인하세요.

Rust 버전도 설치했다면 `trading-openapi-order-check` 명령이 어느 쪽을 실행하는지 먼저 확인하세요.

~~~sh
uv tool install ..
trading-openapi-order-check config show --json
~~~

## 터미널 환경설정

`python trading_openapi_order_check.py config`로 [이 도구의 설정](../README.md#터미널-환경설정)을 엽니다. 상품 코드, 엄격 검사, 출력 형식을 고릅니다. 주문 내역과 원주문 정보는 저장하지 않습니다.

`python trading_openapi_order_check.py config show --json`으로 현재 값을 읽을 수 있습니다. 같은 사용자의 Python과 Rust가 [설정 파일](../../docs/cli.md#터미널-환경설정)을 공유합니다.

## 지정가 주문 점검

~~~sh
python trading_openapi_order_check.py list --product 010
python trading_openapi_order_check.py describe --url /v1/domestic/stocks/orders/create
python trading_openapi_order_check.py check --url /v1/domestic/stocks/orders/create --body ../example.json --strict --json
~~~

`describe`를 실행하면 필수 필드와 허용값, 조건부 입력 기준이 나옵니다. `check`는 본문의 가격을 자동 보정하지 않습니다. `price`가 70,050원이고 `instrument`가 `STOCK`이면 이 가격대의 호가 단위인 100원을 `expected`에 표시합니다.

## 주문 전 사전 검사

[가상 응답](../snapshot.example.json)으로 70,000원에 2주를 사는 주문을 검사합니다. 총 주문금액은 140,000원입니다. 계좌에서 미수 없이 매수할 수 있는 수량은 5주, 최대 매수 가능 수량은 10주로 가정했습니다.

~~~sh
python -B trading_openapi_order_check.py --no-config check --url /v1/domestic/stocks/orders/create --body ../example.json --snapshot ../snapshot.example.json --show-limits
~~~

시세와 계좌를 조회하려면 [두 CLI와 프로필을 준비](../README.md#시세와-계좌-조회하기)하세요. 아래 명령은 `main` 프로필로 장 구간, 허용 호가, 거래정지와 가격제한폭, 매수 가능 금액과 수량을 확인합니다.

~~~sh
trading-openapi-symbol update
python -B trading_openapi_order_check.py --no-config check --url /v1/domestic/stocks/orders/create --body ../example.json --live --profile main --json
~~~

[장 운영 시간](market_session.py)은 한국 시각으로 계산합니다. [시세와 계좌 조회](read_only.py)는 허용한 조회 경로만 보안 CLI에 전달합니다. [판정 코드](preflight.py)는 결과를 `preflight.market`, `instrument`, `capacity`로 구분합니다. 추가 시장조치는 `--market-alerts`, 계좌 금액과 수량 표시는 `--show-limits`로 선택합니다. 사전 검사에서 경고가 남으면 종료 코드는 `1`입니다.

## 프로그램에서 일괄 검사하기

아래 코드는 [일괄 예제](../batch.example.json)에서 필드별 오류를 뽑습니다. 표준 출력에 원문을 남기지 않고 입력 순번과 오류 코드만 출력합니다. 종료 코드 `2`는 파일이나 JSON부터 점검해야 한다는 뜻입니다.

~~~python
import json
import subprocess
import sys

proc = subprocess.run(
    [
        sys.executable,
        "trading_openapi_order_check.py",
        "check",
        "--batch",
        "../batch.example.json",
        "--context",
        "../context.example.json",
        "--strict",
        "--json",
    ],
    capture_output=True,
)
if proc.returncode == 2:
    raise SystemExit(json.loads(proc.stderr)["message"])
result = json.loads(proc.stdout)
for row in result["results"]:
    for issue in row["errors"] + row["warnings"]:
        print(row["index"], issue["field"], issue["code"])
~~~

[order_input.py](order_input.py)는 숫자를 `Decimal`로 읽고 중복 키를 거부합니다. [order_rules.py](order_rules.py)는 거래소, 주문 유형, 수량, 호가 단위와 원주문을 대조합니다. [개발자센터 명세](https://developers.hanaw.com/openapi.json)에 있는 필드를 [요청 목록](../catalog.json)에 담아 두어 기본 검사와 `--snapshot`은 네트워크 없이 실행됩니다.

## 호가단위와 일괄 매수

[종목 마스터](../README.md#국내주식-호가단위-자동-판별)가 있으면 국내주식의 상품 유형과 주문 단가로 호가단위를 판별합니다. 일반주식은 199,900원에서 100원, 200,000원에서 500원 단위입니다. `pricing.tick_size`로 확인하세요.

~~~sh
python -B trading_openapi_order_check.py --no-config check --batch ../cash-batch.example.json --snapshot ../snapshot.example.json --show-limits --json
~~~

[세 주문](../cash-batch.example.json)을 차례로 검사합니다. 35만 원에서 첫 주문 14만 원을 빼면 21만 원이 남습니다. 두 번째 주문은 7만 원이 부족해 `batch_cash_exceeded`로 거절되고, 세 번째 주문은 21만 원을 모두 씁니다. 종료 코드는 `1`입니다.

`preflight.capacity.batch`에 [잔액 차감 결과](../README.md#일괄-매수와-잔액-차감)가 담깁니다. `--show-limits`를 생략하면 금액은 숨기고 판정만 표시합니다.

## 성능 비교

| 입력 | Python P50 / P95 (ms) | Rust P50 / P95 (ms) |
| --- | ---: | ---: |
| 단건 | 53.897 / 65.498 | 2.445 / 2.738 |
| 일괄 100건 | 59.082 / 66.814 | 4.007 / 4.546 |
| 일괄 500건 | 81.261 / 121.176 | 10.309 / 14.951 |
| 사전 검사 1건 | 61.788 / 87.510 | 2.892 / 3.227 |
| 사전 검사 100건 | 79.867 / 86.496 | 8.836 / 10.748 |

기본 검사는 개인 설정과 PC의 종목 캐시를 제외했습니다. 사전 검사는 `--snapshot --show-limits`로 마스터와 계좌 응답을 읽었습니다. 100건은 주당 70,000원에 2주씩 매수하는 가상 주문입니다. 첫 잔액 1,400만 원에서 마지막 주문까지 차감한 뒤 잔액이 0원인지 확인했습니다. 네트워크 대기 시간은 포함하지 않았습니다.

Linux x86_64에서 Python 3.11.2와 Rust 1.91.1 릴리스 빌드를 각각 3회 예열한 뒤 31회씩 실행했습니다. P50은 중앙값, P95는 95백분위수입니다. 같은 국내주식 지정가 주문을 표준 입력으로 읽고 검사한 뒤 JSON을 출력하고 종료할 때까지 쟀습니다. 일괄 처리 시간은 배열 전체를 한 번에 검사한 값입니다. [측정 원본](../checks/performance.json)

## 검증

~~~sh
python -B ../checks/run.py --python-only
~~~

이 명령은 국내외 주식과 파생상품의 주문·계좌 API 57개를 점검합니다. `--python-only`를 빼면 Rust 릴리스 빌드와 검사 결과, 종료 코드까지 비교합니다.
