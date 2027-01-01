# trading-openapi-secure · REST 요청과 웹소켓 시세 구독

하나증권 트레이딩 Open API의 상품별 앱 키와 액세스 토큰을 운영체제 보관함에서 관리합니다. REST 요청에 서명을 적용하고 공개 시세를 구독합니다.

국내파생 [야간 예탁금·잔고 조회](https://developers.hanaw.com/apis/domestic-derivatives/accounts/get-night-balance)는 `/v1/domestic/derivatives/night-balance`로 요청합니다. ETF 시세는 KRX를 지정하세요. 웹소켓에서 `EWS10005`가 반환되면 채널명을 확인해야 합니다.

Rust CLI의 `trading-openapi-secure engine start`로 [상주 주문 엔진](https://github.com/uizuKim/hana-openapi-mcp-lab/blob/main/cli/secure-request/ENGINE.md)을 실행합니다. 기본 모드는 상태 조회와 미리보기만 허용합니다. 프로그램별 권한은 `engine start --grants-stdin`에서 부여하고 `--auth-stdin`으로 인증합니다. `fills` 요청이 있을 때만 체결을 구독합니다. 체결의 계좌 식별 필드는 `account` 권한이 있을 때만 전달합니다.

엔진에서 주문을 허용한 뒤 키를 교체하거나 삭제하면 해당 상품의 승인이 해제되고 체결 수신도 종료됩니다. 같은 키를 다시 등록해도 엔진을 재시작해 주문을 다시 승인해야 합니다. 체결 수신은 `fills`로 별도 요청합니다.

## 설치

Python 3.10 이상과 [uv](https://docs.astral.sh/uv/)를 사용하거나 Rust 1.91 이상과 Cargo를 사용하세요. 두 구현은 명령 이름이 같으므로 한 가지만 설치하세요. 상주 엔진과 내 계좌 체결 수신은 Rust에서 지원합니다.

0.5.0부터 패키지와 명령 이름이 `hana-secure`에서 `trading-openapi-secure`로 바뀌었습니다. 기존 스크립트의 명령을 바꾸세요. 같은 사용자와 프로필의 설정, 앱 키와 토큰을 그대로 사용합니다.

정식 버전 소스의 `cli/` 폴더에서 실행하세요.

```sh
# Python
uv tool install ./secure-request
```

```sh
# Rust
cargo install --locked --path ./secure-request
```

## PowerShell과 Bash에서 실행하기

```sh
trading-openapi-secure --profile main config show --json
trading-openapi-secure stream --channel domestic.stocks.trades.krx --symbols 005930 --dry-run
echo '{"symbol":"005930","exchange":"KRX"}' | trading-openapi-secure request --url /v1/domestic/stocks/quotes/full --body - --dry-run
```

예제는 앱 키 없이 실행할 수 있습니다. `--dry-run`은 요청 조건을 확인하고 전송 전에 종료합니다. 실제 인증에는 Windows 자격 증명 관리자, macOS 키체인 또는 Linux Secret Service와 `/usr/bin/secret-tool`이 필요합니다.

## 이용 조건

**상업적 이용과 유·무상 재배포를 금지합니다.** 개인은 본인 명의 계좌에서 자기 자산을 직접 투자·관리해 수익을 얻을 수 있습니다. 그 밖에는 비상업적 연구에 필요한 범위에서만 사용할 수 있습니다.

Trading OpenAPI CLI Source-Available License 2.0은 원본과 수정본의 소스 코드, 실행 파일, 패키지, 문서에 적용됩니다. 기존 MIT 또는 1.0 라이선스로 제공된 사본에는 당시 허락된 권리가 유지됩니다. 배포 파일의 `LICENSE`와 `LICENSE-MIT`를 확인하세요.

[전체 사용법](https://github.com/uizuKim/hana-openapi-mcp-lab/tree/main/cli/secure-request) · [설정과 설치](https://github.com/uizuKim/hana-openapi-mcp-lab/blob/main/cli/docs/cli.md) · [라이선스 전문](https://github.com/uizuKim/hana-openapi-mcp-lab/blob/main/cli/secure-request/LICENSE)
