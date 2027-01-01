# Rust · 매매 요청 입력값 검사

Rust 1.91 이상과 C 컴파일러가 필요합니다. 로컬 마스터를 읽는 SQLite를 함께 빌드합니다. 상위 폴더의 [Cargo.lock](../Cargo.lock)을 사용해 빌드합니다. [요청 명세](../catalog.json)와 [주문 정책](../policy.json), [오류 메시지](../messages.json)는 빌드할 때 포함합니다. 기본 입력 검사와 `--snapshot`은 네트워크 없이 실행됩니다.

[Cargo로 설치](../../docs/cli.md#rust) · [입력 규격과 검사 기준](../README.md) · [Python 구현](../python/README.md)

## 패키지 설치

0.3.0부터 [패키지와 실행 명령](../../docs/cli.md#패키지-설치)이 바뀝니다. [이용 조건](../README.md#이용-조건)을 확인하세요.

Python 버전도 설치했다면 `trading-openapi-order-check` 명령이 어느 쪽을 실행하는지 먼저 확인하세요.

~~~sh
cargo install --locked --path ..
trading-openapi-order-check config show --json
~~~

## 터미널 환경설정

`cargo run --release --locked -- config`로 [이 도구의 설정](../README.md#터미널-환경설정)을 엽니다. 상품 코드, 엄격 검사, 출력 형식을 고릅니다. 주문 내역과 원주문 정보는 저장하지 않습니다.

`cargo run --release --locked -- config show --json`으로 현재 값을 읽을 수 있습니다. 같은 사용자의 Python과 Rust가 [설정 파일](../../docs/cli.md#터미널-환경설정)을 공유합니다.

## 주문 전 사전 검사

이 폴더에서 [주문 파일](../example.json)과 [가상 응답](../snapshot.example.json)을 대조합니다. `--show-limits`를 빼면 금액과 수량은 표시하지 않습니다.

~~~sh
cargo run --release --locked -- --no-config check --url /v1/domestic/stocks/orders/create --body ../example.json --snapshot ../snapshot.example.json --show-limits
~~~

[두 CLI와 프로필을 준비](../README.md#시세와-계좌-조회하기)한 뒤 현재 시세와 주문 가능 금액을 조회하세요. 아래 명령은 `main` 프로필을 사용합니다.

~~~sh
trading-openapi-symbol update
cargo run --release --locked -- --no-config check --url /v1/domestic/stocks/orders/create --body ../example.json --live --profile main --json
~~~

[src/market_session.rs](src/market_session.rs)는 현재 장의 호가 유형과 유효 조건을 판정합니다. [src/read_only.rs](src/read_only.rs)는 종목 마스터에서 주문코드와 시세코드를 대조하고 `trading-openapi-secure`로 조회만 요청합니다. [src/preflight.rs](src/preflight.rs)는 가격제한폭, 거래정지와 주문 여력을 확인합니다. 국내주식은 `--market-alerts`로 추가 시장조치도 확인할 수 있습니다. 사전 검사 결과에 `review`가 한 건이라도 있으면 종료 코드는 `1`입니다.

## 원주문과 정정 수량 대조

~~~sh
cargo run --release --locked -- list --product 210
cargo run --release --locked -- describe --url "/v1/domestic/derivatives/orders/{order_id}/replace"
cargo run --release --locked -- check --url /v1/domestic/stocks/orders/create --body ../example.json --strict --json
cargo run --release --locked -- check --batch ../batch.example.json --context ../context.example.json --json
~~~

마지막 명령은 오류가 있는 일괄 예제로 종료 코드 `1`을 반환합니다. `results[2]`는 국내파생 2계약 부분 정정입니다. 원주문의 유효 조건이 FAS이고 체결 수량은 0계약, 미체결 잔량은 3계약이라 수량 검사를 통과합니다. `results[3]`은 해외파생 취소 수량과 잔량이 달라 `full_remaining`으로 판정합니다.

[src/input.rs](src/input.rs)는 소수부를 18자리까지 유지하며 JSON 숫자를 `i128`로 변환합니다. [src/check.rs](src/check.rs)는 정수 나머지 연산으로 호가 단위를 확인합니다. 예를 들어 코스피200 선물의 호가 단위가 0.05포인트일 때 360.05는 통과하고 360.051은 `tick` 오류를 반환합니다.

## 호가단위와 일괄 매수

[종목 마스터](../README.md#국내주식-호가단위-자동-판별)가 있으면 국내주식의 상품 유형과 주문 단가로 호가단위를 판별합니다. 일반주식은 199,900원에서 100원, 200,000원에서 500원 단위입니다. `pricing.tick_size`로 확인하세요.

~~~sh
cargo run --release --locked -- --no-config check --batch ../cash-batch.example.json --snapshot ../snapshot.example.json --show-limits --json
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
cargo test --release --locked
cargo clippy --locked --all-targets -- -D warnings
python -B ../checks/run.py
~~~

Rust 단위 검사는 월말과 윤일, NXT 거래 중단 시각, 부분 체결 후 정정, 원주문번호와 가격 자릿수를 다룹니다. 마지막 명령은 Python 3.10 이상이 필요하며 같은 요청으로 두 CLI의 JSON과 종료 코드를 비교합니다.
