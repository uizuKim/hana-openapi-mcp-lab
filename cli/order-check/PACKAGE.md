# trading-openapi-order-check · 매매 요청 입력값 검사

주문을 보내기 전에 URL과 JSON 본문을 입력해 필수 필드, 자료형, 주문 조건을 확인합니다. 기본 검사는 계좌에 접속하지 않습니다. `--live`로 시세와 계좌를 조회해도 주문은 전송하지 않습니다.

국내주식은 `trading-openapi-symbol update`로 갱신한 마스터에서 상품 유형을 확인하고 주문 단가에 맞는 호가단위를 적용합니다. `--snapshot`은 지정한 파일의 종목 정보를 씁니다. ETF 주문은 입력한 거래소를 유지하고 [상세 시세](https://developers.hanaw.com/apis/domestic-stock/quotes/get-quote-full)만 KRX로 조회합니다.

기존 종목 캐시를 읽지 못하면 `cache_unavailable` 경고와 함께 국내주식 검사를 보류합니다. 경고만 있을 때 기본 종료 코드는 0이고 `--strict`를 지정하면 1입니다. 자동 처리할 때는 `status`가 `pass`인지 확인하세요.

계좌 거래내역·주문 목록 등 `start_date`와 `end_date`를 쓰는 6개 [기간 조회](https://developers.hanaw.com/apis/error-handling)는 양 끝 날짜를 포함해 최대 30일까지 허용합니다. 초과 시 오류 코드는 `month`입니다.

`--batch`와 `--live` 또는 `--snapshot`을 함께 쓰면 통과한 지정가 매수만 입력 순서대로 가용금액에서 차감합니다. 잔액이 부족하면 `batch_cash_exceeded`가 표시되고 다음 주문에는 차감 전 잔액을 적용합니다. `--show-limits`를 지정하면 `preflight.capacity.batch`에서 잔액과 부족액을 확인할 수 있습니다. 이 계산은 실제 계좌 잔액을 바꾸지 않습니다.

## 설치

종목 캐시는 본인만 수정할 수 있는 폴더에 두세요. 캐시 경로의 링크, 다중 연결 파일, 다른 일반 사용자가 수정할 수 있는 폴더나 파일을 거부합니다. DB와 `-journal`·`-wal`·`-shm`을 함께 확인합니다. Python은 APSW, Rust는 패키지에 포함된 SQLite를 사용합니다. 두 구현 모두 SQLite 3.54.0 이상이 필요합니다.

주문 검사기는 보조 프로그램을 `PATH`에서 찾지 않습니다. Rust는 실행 파일이 있는 폴더, Python은 현재 인터프리터의 스크립트 설치 폴더를 사용합니다. 설치 위치가 다르면 `TRADING_OPENAPI_HELPER_DIR`에 두 정식 실행 파일이 들어 있는 신뢰할 수 있는 폴더의 절대 경로를 지정하세요. 현재 작업 폴더, 링크, 타인이 수정할 수 있는 경로는 거부합니다. 보조 프로그램마다 표준 출력을 2 MiB로 제한하고 45초 안에 응답을 마치지 않으면 종료합니다.

0.3.0부터 패키지와 명령이 `hana-order-check`에서 `trading-openapi-order-check`로 바뀌었습니다. 기존 설정 `~/.hana-cli/hana-order-check.json`을 그대로 사용합니다. 자동화에는 새 명령을 쓰세요.

Python 3.10 이상과 [uv](https://docs.astral.sh/uv/)를 사용하거나 Rust 1.91 이상과 Cargo, SQLite 빌드용 C 컴파일러를 준비하세요. 두 구현은 명령 이름이 같으므로 한 가지만 설치하세요.

정식 버전 소스의 `cli/` 폴더에서 실행하세요.

```sh
# Python
uv tool install ./order-check
```

```sh
# Rust
cargo install --locked --path ./order-check
```

## PowerShell과 Bash에서 실행하기

```sh
trading-openapi-order-check describe --url /v1/domestic/stocks/orders/create
echo '{"symbol":"KR7005930003","side":"BUY","order_type":"LIMIT","quantity":2,"price":70000,"exchange":"KRX"}' | trading-openapi-order-check check --url /v1/domestic/stocks/orders/create --body - --strict --json
```

## 주문 전 사전 검사

`--snapshot`은 가상 응답으로 장 구간과 허용 호가, 종목 상태와 가격제한폭, 주문 여력을 점검합니다. 소스 폴더의 예제 파일을 사용하세요.

~~~sh
trading-openapi-order-check --no-config check --url /v1/domestic/stocks/orders/create --body example.json --snapshot snapshot.example.json --show-limits
~~~

`--live`는 보안 CLI에 등록한 본인 계좌로 조회합니다. `trading-openapi-secure`와 `trading-openapi-symbol`을 설치한 뒤 상품별 앱 키를 등록하세요. 아래 명령은 `main` 프로필을 사용합니다.

~~~sh
trading-openapi-symbol update
trading-openapi-order-check --no-config check --url /v1/domestic/stocks/orders/create --body example.json --live --profile main --json
~~~

국내주식 거래정지는 기본으로 확인합니다. 관리종목이나 단기과열 등은 `--market-alerts`로 조회합니다. 계좌 금액과 수량은 `--show-limits`를 지정할 때만 표시합니다. 사전 검사에서 `review`나 `invalid`가 남으면 종료 코드는 `1`입니다.

`pass`는 조회 시점의 검사 기준을 통과했다는 뜻입니다. [평상시 장 운영 시간](https://developers.hanaw.com/guides/order-policy)과 실제 접수 시간이 다를 수 있으며 휴장일, 증거금 변동, 미체결 주문에 따라 거래소 접수 결과가 달라질 수 있습니다.

## 이용 조건

**상업적 이용과 유·무상 재배포를 금지합니다.** 개인은 본인 명의 계좌에서 자기 자산을 직접 투자·관리해 수익을 얻을 수 있습니다. 그 밖에는 비상업적 연구에 필요한 범위에서만 사용할 수 있습니다.

Trading OpenAPI CLI Source-Available License 2.0은 원본과 수정본의 소스 코드, 실행 파일, 패키지, 문서에 적용됩니다. 기존 MIT 또는 1.0 라이선스로 제공된 사본에는 당시 허락된 권리가 유지됩니다. 배포 파일의 `LICENSE`와 `LICENSE-MIT`를 확인하세요.

[전체 사용법](https://github.com/uizuKim/hana-openapi-mcp-lab/tree/main/cli/order-check) · [설정과 설치](https://github.com/uizuKim/hana-openapi-mcp-lab/blob/main/cli/docs/cli.md) · [라이선스 전문](https://github.com/uizuKim/hana-openapi-mcp-lab/blob/main/cli/order-check/LICENSE)
