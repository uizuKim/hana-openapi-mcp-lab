# Rust · 토큰 관리와 서명 요청, 실시간 시세

Rust 1.91 이상과 Cargo를 사용합니다. 아래 명령은 `secure-request/rust`에서 실행하세요. [공통 옵션과 응답 규격](../README.md) · [Python 구현](../python/README.md)

## 상주 주문 엔진

현재 소스에서 `cargo build --release --locked`를 실행하면 `trading-openapi-secure` 하나가 생성됩니다. `engine start`를 실행한 CLI 프로세스가 상주하므로 해당 터미널을 열어 두세요.

~~~sh
cargo run --release --locked -- --profile main engine start
~~~

다른 터미널에서 `cargo run --release --locked -- --profile main engine status`로 확인합니다. 기본 모드에서는 미리보기와 상태 조회만 가능합니다. 실제 요청·체결·종료는 `--grants-stdin`과 `--auth-stdin`으로 권한을 지정합니다. 체결은 `fills` 요청이 있을 때만 구독합니다. [실행·권한·외부 프로그램 연결](../ENGINE.md)

## 패키지 설치

0.5.0부터 [패키지와 실행 명령](../../docs/cli.md#패키지-설치)이 바뀝니다. [이용 조건](../README.md#이용-조건)을 확인하세요.

Python 버전도 설치했다면 `trading-openapi-secure` 명령이 어느 쪽을 실행하는지 먼저 확인하세요.

~~~sh
cargo install --locked --path ..
trading-openapi-secure config show --json
~~~

## 터미널 환경설정

`cargo run --release --locked -- --profile main config`로 [이 도구의 설정](../README.md#터미널-환경설정)을 엽니다. 요청 방식과 시세 구독 기본값은 프로필별로 관리합니다. 앱 키와 토큰은 운영체제 보관함을 사용합니다.

`cargo run --release --locked -- --profile main config show --json`으로 현재 값을 읽을 수 있습니다. 같은 사용자의 Python과 Rust가 [설정 파일](../../docs/cli.md#터미널-환경설정)을 공유합니다.

## Cargo로 요청 점검하기

`cargo run`이 소스를 빌드하고 CLI를 실행합니다. `--` 뒤에 명령과 옵션을 넣으세요. 두 예시는 자격 증명 없이 실행할 수 있습니다.

~~~sh
cargo run --release --locked -- request --url /v1/domestic/stocks/quotes/full --body ../example.json --dry-run
cargo run --release --locked -- request --batch ../mixed.example.json --mode async --jobs 4 --dry-run
~~~

[경로 목록](../routes.json)은 빌드할 때 포함됩니다. `--dry-run` 결과의 `signed`는 실제 전송 시 서명을 적용할지 나타냅니다.

## 시세 조회

조회할 상품만 등록하세요. 같은 OS 사용자 계정으로 Python에서 이미 등록한 상품은 건너뛰어도 됩니다. 두 구현이 자격 증명 저장소를 공유합니다.

~~~sh
cargo run --release --locked -- --profile main configure --product 010
cargo run --release --locked -- --profile main configure --product 210
cargo run --release --locked -- --profile main configure --product 220
cargo run --release --locked -- --profile main status
cargo run --release --locked -- --profile main request --url /v1/domestic/stocks/quotes/full --body ../example.json --mode sync
cargo run --release --locked -- --profile main request --batch ../mixed.example.json --mode async --jobs 4 --format jsonl
~~~

[혼합 예시](../mixed.example.json)에서는 국내주식, 해외주식, 국내선물, 해외선물 순으로 요청합니다. 상품 코드는 차례로 `010`, `010`, `210`, `220`입니다. 국내·해외주식은 토큰과 초당 10회 한도를 공유하고 두 파생상품 계좌는 토큰과 한도를 따로 관리합니다. 선물 만기가 지났다면 조회할 월물의 시세용 코드를 넣으세요.

조회만 요청하면 앱 키가 없는 상품은 건너뜁니다. 해당 항목에 `product_not_configured`와 `attempts=0`을 반환합니다. 주문이 섞여 있고 필요한 키가 하나라도 없으면 배열 전체를 중단합니다. [상품별 경로](../README.md#계좌별-앱-키-선택) · [단일 키 이전](../README.md#이전-버전에서-옮기기)

`token`과 `request`는 기존 토큰을 재사용합니다. 만료까지 10분 이하로 남으면 새로 발급합니다. `token --product 210 --force`를 실행하면 유효한 기존 토큰도 무효가 될 수 있습니다. [공식 인증 안내](https://developers.hanaw.com/guides/authentication)

일괄 조회의 기본 출력은 입력 순서를 유지한 JSON 배열입니다. `--format jsonl`로 실행하면 완료된 건부터 출력하므로 `id`나 `index`로 원래 요청을 찾으세요. 한 건이라도 실패하면 종료 코드는 1입니다. 주문은 터미널에서 별도 확인이 필요하며 자동으로 재전송하지 않습니다. [응답과 오류 처리](../README.md#실행-결과)

## 웹소켓으로 체결과 호가 받기

~~~sh
cargo run --release --locked -- stream --list --product 010
cargo run --release --locked -- stream --batch ../streams.example.json --dry-run
cargo run --release --locked -- --profile main stream --channel overseas.stocks.trades --symbols NSAAPL --seconds 30
~~~

시세와 연결 이력을 파일 두 개에 나눠 저장하려면 `--quiet`로 Cargo의 빌드 메시지를 숨기세요.

~~~powershell
cargo run --quiet --release --locked -- --profile main stream --batch ../streams.example.json --seconds 60 --max-events 100 > ticks.jsonl 2> events.jsonl
~~~

[subscriptions.rs](src/subscriptions.rs)는 바이너리에 포함된 [채널 목록](../channels.json)을 사용합니다. [socket.rs](src/socket.rs)가 TLS 연결과 Ping·Pong을 처리하고, [stream.rs](src/stream.rs)가 토큰 교체와 재구독을 맡습니다. 같은 OS 사용자가 실행한 Python과 Rust는 앱 키당 두 연결을 공유합니다.

`subscription_sent`는 구독 메시지를 보냈다는 뜻입니다. 해당 종목의 첫 시세가 들어와야 `first_message`가 표시됩니다. `resumed`에는 직전 수신 시각과 연결이 끊긴 시각이 함께 나옵니다. [시세와 연결 상태 해석](../README.md#실시간-시세-구독)

## 구현과 성능

- [auth.rs](src/auth.rs)와 [vault.rs](src/vault.rs)는 Windows 자격 증명 관리자, macOS 키체인, Linux Secret Service를 사용합니다. Linux에서는 `/usr/bin/secret-tool`이 필요합니다.
- [protocol.rs](src/protocol.rs)는 `RawValue`로 배열 안의 요청 본문을 원문 그대로 유지합니다. [client.rs](src/client.rs)는 작업 스레드와 결과 큐로 동시 요청 수를 제한합니다.
- [limits.rs](src/limits.rs)는 Python과 파일 잠금을 공유합니다. 두 CLI에서 같은 앱 키로 보낸 조회·주문·토큰 발급·재시도를 합쳐 최근 1초에 최대 10회까지 허용합니다.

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

비동기 모드에서는 한 요청의 응답을 기다리는 동안 다른 요청을 처리할 수 있습니다. 입력 검증만 측정했을 때는 스레드 관리 비용 때문에 시간이 더 걸렸습니다. [전체 측정 조건](../README.md#성능-비교)

## 검증

~~~sh
cargo test --release --locked
python -B ../checks/run.py
python -B ../checks/run.py --bench
~~~

첫 명령은 Rust 단위 테스트를 실행합니다. 두 번째 명령은 Python과 Rust의 결과, 프로세스 간 REST 한도와 웹소켓 연결 한도를 대조합니다. 세 번째 명령은 서명과 구독 목록 검증 시간도 측정합니다. 처음 빌드할 때는 의존성 다운로드가 필요할 수 있습니다.

`python -B ../checks/run.py --native-store`는 OS 저장소에 임시 값을 썼다가 검증 후 삭제합니다. [공식 명세](https://developers.hanaw.com/openapi.json)를 로컬에 저장했다면 `python -B ../tools/routes.py 경로/openapi.json`으로 168개 경로와 필드 주석을 대조할 수 있습니다. 명세가 바뀌면 주문 경로와 서명 필수 여부를 검토하고 두 구현의 경로 목록 해시를 함께 갱신하세요.
