# trading-openapi-secure 상주 주문 엔진

Rust CLI 하나로 엔진을 실행하고 제어합니다. `trading-openapi-secure engine start`를 실행한 프로세스가 상주합니다. 엔진 시작이나 주문 전송만으로는 체결을 구독하지 않습니다. 외부 프로그램이 `fills`를 요청한 동안에만 해당 계좌의 체결을 전달합니다.

## 실행

Windows에서는 압축을 푼 폴더에서 PowerShell을 엽니다. Linux와 macOS에서는 아래 명령의 `.\`를 `./`로 바꾸고 `.exe`를 뺍니다. 소스에서 빌드할 때는 `secure-request`에서 `cargo build --release --locked`를 실행합니다. 생성된 `target/release/trading-openapi-secure`를 사용할 때 예제 경로는 현재 작업 폴더에 맞게 지정하세요.

첫 번째 터미널에서 프로필별로 한 번 시작합니다. 기본값은 **주문 전송 차단**입니다.

~~~powershell
.\trading-openapi-secure.exe --profile main engine start
~~~

첫 번째 터미널을 열어 둔 상태로 두 번째 터미널에서 점검합니다. 여기까지는 앱 키와 증권사 연결이 필요 없습니다.

~~~powershell
.\trading-openapi-secure.exe --profile main engine status
.\trading-openapi-secure.exe --profile main request --engine --url /v1/domestic/stocks/quotes/full --body example.json --dry-run
.\trading-openapi-secure.exe --profile main fills --list
.\trading-openapi-secure.exe --profile main fills --channel domestic.stocks.orders --dry-run
~~~

기본 실행에서는 상태 조회와 미리보기만 가능합니다. 종료할 때는 엔진 터미널에서 Ctrl+C를 누르세요.

## 프로그램별 권한

외부 프로그램이 실제 조회·주문·체결 수신·종료를 요청하려면 엔진을 시작하는 프로그램이 세션별 권한을 부여합니다. 같은 OS 사용자와 프로필에서 실행해야 하며, 인증값은 프로그램마다 새로 만듭니다.

| 권한 | 허용 범위 |
| --- | --- |
| `read` | 주문 이외의 REST 요청. 계좌·잔고 조회도 포함하므로 신뢰하는 프로그램에만 부여합니다. |
| `order` | 별도 주문 승인을 받은 엔진에서 주문·정정·취소 요청 |
| `fills` | 요청한 채널의 실시간 체결 수신 |
| `account` | `fills`와 함께 지정하면 체결 데이터의 `account_number`와 `account_product_code`도 전달 |
| `stop` | 엔진 종료 |

엔진을 시작할 때 `--grants-stdin`을 지정하고 표준 입력으로 한 줄의 JSON과 줄바꿈을 보냅니다. `clients` 배열에는 1~64개의 항목을 넣습니다. 각 항목은 고유한 `name`(영문·숫자·밑줄·하이픈, 1~48자), `token_sha256` 및 `permissions` 배열로 구성합니다. 인증값은 안전한 난수 32바이트를 소문자 16진수 64자로 변환한 문자열입니다. 이 문자열의 ASCII 바이트에 대한 SHA-256 해시를 소문자 16진수로 넣습니다. 엔진을 재시작할 때마다 새 권한 목록과 인증값을 생성하세요. 같은 엔진에 다시 연결할 때에는 해당 프로그램의 인증값으로 다시 인증합니다.

클라이언트 CLI는 `--auth-stdin`을 지정하고 표준 입력 첫 줄에 해당 프로그램의 인증값을 받습니다. `--body -` 또는 `--batch -`를 쓰면 다음 줄부터 요청 본문을 그대로 보냅니다. 인증값을 명령 인자, 환경 변수, 로그나 설정 파일에 기록하지 마세요. 인증값을 소지한 프로그램이 해당 권한을 행사합니다. 같은 계정의 다른 프로세스가 메모리나 파이프를 읽을 수 있는 환경에서는 프로그램별 OS 계정도 분리하세요.

다음 예제는 Rust 실행 파일의 절대 경로를 인자로 받아 체결 수신 권한과 종료 권한을 분리합니다. `secure-request` 디렉터리에서 실행합니다. 실제 계좌가 없어도 상태 조회와 종료를 확인할 수 있습니다.

~~~python
import json
import subprocess
import sys
from pathlib import Path
from python.engine_access import EngineGrants

cli = [str(Path(sys.argv[1]).resolve(strict=True)), "--profile", "main"]
grants = EngineGrants({"viewer": ["fills"], "operator": ["stop"]})
engine = subprocess.Popen([*cli, "engine", "start", "--grants-stdin"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE)
try:
    engine.stdin.write(grants.start_input)
    engine.stdin.close()
    if json.loads(engine.stdout.readline())["event"] != "engine_started":
        raise RuntimeError("engine unavailable")
    subprocess.run([*cli, "engine", "status"], check=True)
    # 체결 수신이 필요하면 아래 호출의 주석을 해제합니다.
    # subprocess.run([*cli, "fills", "--channel", "domestic.stocks.orders",
    #                 "--seconds", "60", "--auth-stdin"],
    #                input=grants.cli_input("viewer"), check=True)
    subprocess.run([*cli, "engine", "stop", "--auth-stdin"],
                   input=grants.cli_input("operator"), check=True)
    engine.wait(timeout=10)
finally:
    if engine.poll() is None:
        engine.terminate()
        engine.wait(timeout=10)
~~~

`EngineGrants`는 [Python 보조 모듈](python/engine_access.py)입니다. Python 패키지를 설치했다면 `from trading_openapi_secure.python.engine_access import EngineGrants`로 가져옵니다. 상주 엔진은 Rust 실행 파일 하나에서만 동작합니다. 시작 프로그램이 권한 목록을 보관하고 각 수신자에게는 해당 수신자의 인증값만 안전한 파이프로 전달하세요.

실제 수신에는 해당 프로필의 상품별 앱 키가 필요합니다. 처음에는 `trading-openapi-secure --profile main configure --product 010`처럼 필요한 상품만 등록합니다. 외부 프로그램은 `fills` 표준 출력의 JSON 한 줄을 체결 한 건으로 읽습니다. 안내·오류는 표준 오류로 나갑니다. 두 출력을 함께 읽거나 표준 오류를 터미널로 보내세요.

- `--seconds 60` 또는 `--max-events 10`을 지정하면 시간이나 수신 건수에 도달할 때 종료합니다. 둘 다 지정하면 먼저 도달한 기준을 적용합니다.
- 수신 프로그램을 닫으면 해당 구독을 해제합니다. 엔진은 `stop` 권한으로 종료하거나 엔진 터미널에서 Ctrl+C를 누르세요.

## 주문 전송

- `request --engine --auth-stdin`은 해당 프로그램의 권한으로 상주 엔진에 전송합니다. 엔진에 연결하지 못하면 오류로 끝납니다. 기존 `request`의 직접 전송 방식은 그대로 사용할 수 있습니다.
- 실주문·정정·취소를 허용하려면 `engine start --grants-stdin --allow-order`로 시작하고 터미널에서 확인합니다. 권한 목록에 `order`가 있어야 합니다. 주문과 조회가 섞인 배열에는 두 권한이 모두 필요합니다. 하나라도 없으면 전체 요청을 보내지 않습니다.
- 시작할 때 등록된 상품만 승인 대상입니다. 앱 키나 시크릿을 교체하거나 등록을 삭제하면 해당 상품의 승인이 해제됩니다. 같은 키를 다시 등록해도 승인되지 않습니다. 신규·변경 상품의 주문을 허용하려면 엔진을 종료하고 `engine start --grants-stdin --allow-order`로 다시 승인하세요. 다른 상품과 같은 키의 토큰 갱신에는 영향이 없습니다.
- CLI 주문은 요청에도 `--allow-order`가 필요하며 기존 주문 내역 확인 절차를 거칩니다. 직접 IPC를 사용할 때는 요청마다 `"allow_order":true`가 필요합니다. 주문을 포함한 배열에는 동일한 기준을 적용합니다.
- `--dry-run`과 IPC의 `preview`는 서버로 보내지 않습니다. `order-check`는 필요할 때 따로 실행하는 로컬 검사입니다. 엔진은 매매 조건 평가, 예수금 조회, 주문금액 한도 검사를 수행하지 않습니다.
- HTTP 응답과 체결 알림은 별개입니다. 주문은 자동 재전송하지 않습니다. 전송 도중 연결이 끊기면 접수 여부가 불명확할 수 있으므로 재주문 전에 증권사에서 확인하세요. 연결 종료는 이미 전송한 주문을 취소하지 않습니다.

## 내 계좌 체결 채널

| 상품 | 채널 | 공식 명세 |
| --- | --- | --- |
| 010 | `domestic.stocks.orders` | [국내주식](https://developers.hanaw.com/apis/domestic-stock/websocket/orders) |
| 010 | `overseas.stocks.orders` | [해외주식](https://developers.hanaw.com/apis/overseas-stock/websocket/orders) |
| 210 | `domestic.derivatives.orders.day` | [국내파생 주간](https://developers.hanaw.com/apis/domestic-derivatives/websocket/orders/day) |
| 210 | `domestic.derivatives.orders.night` | [국내파생 야간](https://developers.hanaw.com/apis/domestic-derivatives/websocket/orders/night) |
| 220 | `overseas.derivatives.orders.fills` | [해외파생](https://developers.hanaw.com/apis/overseas-derivatives/websocket/orders/fills) |

구독에는 채널명만 보냅니다. 토큰에 연결된 계좌가 대상이며 다른 매체에서 낸 주문의 체결도 포함될 수 있습니다. 공개 시세용 `stream`과 별도로 동작합니다.

첫 수신자가 요청하면 연결합니다. 같은 프로필·상품은 웹소켓 한 개를 공유하고 같은 채널에는 한 번만 구독을 전송합니다. 마지막 수신자가 떠나면 채널을 해제합니다. 해당 상품에 수신자가 없으면 연결을 닫고 재접속도 중단합니다. [웹소켓 이용 안내](https://developers.hanaw.com/apis/websocket-guide)와 [호출 한도](https://developers.hanaw.com/apis/rate-limit)에 따라 기존 시세 구독과 연결 한도를 공유합니다.

키를 교체하면 `profile_changed`, 삭제하면 `product_not_configured`로 해당 상품의 체결 수신을 종료합니다. 엔진에서 전달을 기다리던 이전 체결도 폐기합니다. 이전 구독이 끝난 뒤 `fills`로 다시 요청하세요. 이미 외부 프로그램으로 전송한 내용은 회수할 수 없습니다.

**전달 대상은 `ORDER_FILLED`뿐입니다.** [국내주식 체결](https://developers.hanaw.com/apis/domestic-stock/websocket/orders)의 이번 체결 수량과 가격은 `event_quantity`와 `event_price`에서 읽으세요. 체결 시 `quantity`와 `price`는 0으로 채워집니다. 접수·거부·정정·취소 알림은 걸러냅니다. 문서에 정의된 체결 필드의 문자열과 선행 0을 보존합니다. 아래는 일부 필드만 표시한 가상 예시입니다.

~~~json
{"type":"message","channel":"domestic.stocks.orders","event_type":"ORDER_FILLED","data":{"order_id":"000123","event_quantity":"000001","event_price":"00071500"}}
~~~

체결을 받으려면 주문 전에 수신을 시작하세요. `registered`는 로컬 수신자 등록, `subscription_sent`는 증권사로 구독 메시지를 보냈다는 뜻입니다. 서버의 구독 확정을 보장하지 않습니다. 재연결 시 현재 수신자가 있는 채널만 다시 구독합니다. 구독 전·단절 중의 체결은 복구하지 않습니다. 서버에서 `EWS10005`를 받으면 해당 연결의 수신자에게 오류 코드를 전달하고 구독을 종료합니다.

엔진은 주문별 상태와 체결 이력을 저장하지 않습니다. 부분 체결 합산, 주문 응답과의 대조, 중복 제거, 누락 조회도 수행하지 않습니다. 서버가 보낸 잔량이나 주문 상태 필드가 있으면 그대로 전달합니다.

## 외부 프로그램의 직접 연결

반복 요청은 IPC 연결을 유지하면 매번 CLI를 실행하는 시간을 줄일 수 있습니다. REST 요청과 체결 수신에는 별도 연결을 사용합니다. 민감한 명령 전에 `{"op":"auth","token":"<인증값>"}` 한 줄을 보내고 `{"ok":true,"event":"authorized"}` 응답을 확인하세요. 연결별로 한 번만 인증할 수 있고 연결을 닫으면 인증도 끝납니다. 권한 목록은 엔진 프로세스가 종료될 때 폐기됩니다.

| 운영체제 | 주소 |
| --- | --- |
| Windows | `\\.\pipe\hana-engine-v1-<SID>-<profile>` |
| Linux·macOS | `~/.hana-secure-v1/engine-<profile>.sock` |

Windows의 SID는 PowerShell에서 `[System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value`로 확인합니다. 프로필을 생략하면 `default`입니다.

한 명령을 UTF-8 JSON 한 줄로 보내고 줄바꿈(LF)을 붙입니다. 응답을 다 읽은 뒤 같은 연결에서 다음 명령을 보냅니다. 다음 두 명령은 서버를 호출하지 않습니다.

~~~jsonl
{"op":"status"}
{"op":"preview","url":"/v1/domestic/stocks/quotes/full","body":{"symbol":"005930","exchange":"KRX"}}
~~~

| 명령 | 동작 |
| --- | --- |
| `status` | 프로필, 주문 허용 여부(`orders_enabled`), 채널별 수신자 수와 구독 전송 여부를 반환합니다. 주문을 허용한 상품이 있으면 `order_products`에 상품 코드 목록을 표시합니다. |
| `preview` / `request` | 로컬 검증 / 실제 REST 전송. 단건은 `url`과 `body`, 여러 건은 `batch` 배열을 사용합니다. |
| `fills` | `channel`을 지정합니다. 연결은 체결 수신 전용으로 전환됩니다. |
| `unsubscribe` | 수신 중인 연결에서 전송합니다. `unsubscribed` 이후 같은 연결을 재사용할 수 있습니다. |
| `stop` | 해당 프로필의 엔진을 종료합니다. |

~~~jsonl
{"op":"fills","channel":"domestic.stocks.orders"}
~~~

직접 연결은 제어 이벤트와 체결을 함께 받습니다. `type=message`, `event_type=ORDER_FILLED`인 행이 체결입니다. 기존 구독을 공유하면 첫 `registered`에 `subscription_sent=true`가 포함될 수 있습니다. 구독 실패 시 `ok=false`와 오류 코드가 반환됩니다.

~~~jsonl
{"op":"unsubscribe"}
~~~

REST 본문의 공백·소수 자릿수·줄바꿈을 유지하려면 `body` 또는 `batch` 대신 원문을 JSON 문자열 `input`으로 보냅니다. 단건에는 `url`을 함께 지정합니다. 건별 결과를 한 줄씩 반환하며 검증 오류는 배열 전송 전에 한 줄로 반환합니다. 기본값은 `jobs=1`, `ordered=true`, `sign="all"`입니다. 병렬 처리 수는 1~10이고, `ordered=false`는 완료 순으로 출력합니다.

## 처리 범위와 장애 대응

| 항목 | 동작 |
| --- | --- |
| 공통 Rust 코드 | `protocol` 경로·본문 검증과 서명, `auth`·`vault` 인증, `limits` 호출 제한, `client` HTTP 전송, `socket`·`stream` 연결 관리 |
| 엔진 | 일반 연결 64개와 인증·상태 조회·종료용 여유 연결 4개, REST 작업자 4개, 대기 명령 16개. 처리 대기열이 차면 `engine_busy`를 반환합니다. 여유 연결은 매 명령의 첫 입력까지 2초, 그 뒤 한 줄 완성까지 2초를 허용합니다. 상태 조회 또는 종료를 한 건 처리한 뒤 연결을 닫습니다. 상태 조회는 인증 없이도 가능하고, 종료에는 먼저 `stop` 권한으로 인증해야 합니다. |
| 입력 기한 | 일반 연결은 첫 입력까지 60초, 이후 한 줄 완성까지 5초입니다. 초과하면 `ipc_idle_timeout` 또는 `ipc_input_timeout`으로 연결을 닫습니다. 체결 대기 중에는 첫 입력 기한을 적용하지 않습니다. |
| 체결 전달 | 수신자별 임시 대기열 64개. 가득 차면 해당 수신자만 제거합니다. 출력이 5초 이상 막히면 해당 연결을 종료합니다. |
| 오류 | `engine_unavailable`은 엔진과 프로필을, `permission_denied`는 프로그램별 권한을, `order_blocked`는 엔진과 요청의 주문 승인을, `product_not_configured`는 상품별 키 등록을 확인합니다. |
