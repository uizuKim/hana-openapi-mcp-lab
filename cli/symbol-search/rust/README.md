# Rust · 종목 검색과 미리보기

Rust 1.91 이상과 Cargo를 사용합니다. [Cargo로 설치](../../docs/cli.md#rust)하면 다른 폴더에서도 `trading-openapi-symbol`을 쓸 수 있습니다. 아래 명령은 `symbol-search/rust`에서 실행하세요. [검색 옵션](../README.md#검색-방법) · [Python 실행](../python/README.md)

## 패키지 설치

0.3.0부터 [패키지와 실행 명령](../../docs/cli.md#패키지-설치)이 바뀝니다. [이용 조건](../README.md#이용-조건)을 확인하세요.

Python 버전도 설치했다면 `trading-openapi-symbol` 명령이 어느 쪽을 실행하는지 먼저 확인하세요.

~~~sh
cargo install --locked --path ..
trading-openapi-symbol config show --json
~~~

## 터미널 환경설정

`cargo run --release --locked -- config`로 [이 도구의 설정](../README.md#터미널-환경설정)을 엽니다. 자산군과 시장을 지정하면 검색과 미리보기에 함께 적용됩니다. 미리보기는 최대 네 종목을 표시합니다.

`cargo run --release --locked -- config show --json`으로 현재 값을 읽을 수 있습니다. 같은 사용자의 Python과 Rust가 [설정 파일](../../docs/cli.md#터미널-환경설정)을 공유합니다.

## Cargo로 검색하기

`cargo run`이 첫 실행 때 필요한 패키지를 받고 소스를 빌드합니다. `--` 뒤에 검색 명령과 옵션을 넣으세요.

~~~sh
cargo run --release --locked -- preview --asset kr-stock
cargo run --release --locked -- search 삼성전쟈 --asset kr-stock
cargo run --release --locked -- search AAPL --market NS --json
~~~

첫 실행 때 내려받은 마스터는 사용자 홈의 `.hana-symbol/v1.sqlite3`에 저장됩니다. Python에서 만든 캐시도 그대로 읽습니다. `status`로 다음 확인 시각을 조회하고 `--offline`으로 저장해 둔 종목만 검색할 수 있습니다.

~~~sh
cargo run --quiet --release --locked -- status --json
cargo run --quiet --release --locked -- search 005930 --exact --offline
~~~

`preview`에 종목명이나 초성을 입력하면 후보가 최대 네 개까지 표시됩니다. Enter나 Esc를 누르면 종료합니다. 표준 입력으로 검색어를 보내는 프로그램에서는 `preview --json`을 사용하세요. 응답은 입력한 순서대로 한 줄씩 나옵니다.

## 종목코드와 갱신

[종목 마스터](https://developers.hanaw.com/apis/symbol-master)의 해외선물 시세용 코드는 주문용 코드와 자릿수가 다를 수 있습니다. `ESH27`을 검색해 `quote_symbol`과 `order_symbol`을 비교해 보세요. 해당 월물이 만기 후 파일에서 빠지면 검색 결과도 달라집니다.

- [instruments.rs](src/instruments.rs)는 CP949 필드를 바이트 단위로 자릅니다. 국내주식은 거래 시장을 한 줄에 모으고, 해외주식은 같은 티커라도 시장별로 구분합니다.
- [cache.rs](src/cache.rs)는 마지막 확인 시각부터 24시간이 지나야 갱신합니다. 파일별 변경 여부를 대조한 뒤 바뀐 ZIP만 받아 새 색인을 저장합니다. [갱신 기준](../README.md#마스터-갱신)
- [search.rs](src/search.rs)는 SQLite로 후보를 찾고, 인접 글자 교환과 한글 자모 차이를 반영해 순위를 정합니다. 점수가 같으면 두 구현이 같은 기준으로 정렬합니다.

## 성능 비교

| 작업 | Python P50 / P95 (ms) | Rust P50 / P95 (ms) |
| --- | ---: | ---: |
| CLI 실행과 `삼성전` 검색 | 68.398 / 85.481 | 2.824 / 3.272 |
| 미리보기 · `삼성전` | 0.513 / 0.672 | 0.368 / 0.454 |
| 미리보기 · `ㅅㅅㅈㅈ` | 0.442 / 0.521 | 0.309 / 0.332 |
| 미리보기 · `삼성전쟈` | 5.976 / 6.495 | 2.758 / 3.280 |
| 미리보기 · `AAPL` | 0.421 / 0.514 | 0.386 / 0.598 |

개인 설정의 영향을 제외하기 위해 CLI에는 `--no-config`를 적용했습니다.

Linux x86_64에서 Python 3.11.2와 Rust 1.91.1 릴리스 빌드로 종목·지표 60,284개를 검색했습니다. 같은 SQLite 캐시로 3회 예열 후 31회씩 측정했습니다. P50은 중앙값, P95는 95백분위수입니다. 첫 행에는 프로세스 시작과 종료가 포함됩니다. 나머지는 실행 중인 프로세스에 검색어를 보낸 시점부터 JSON 한 줄을 받기까지 걸린 시간입니다. 마스터 수신과 색인 생성, 터미널 화면 표시는 제외했습니다. [측정 원본](../checks/performance.json)

## 검증

~~~sh
cargo test --release --locked
python -B ../checks/run.py
python -B ../checks/run.py --bench
~~~

두 번째 명령은 단위 검사에서 건너뛴 파일 적재 검사도 실행합니다. 두 구현에서 예제 ZIP을 각각 읽고 결과를 비교한 다음 서로 만든 캐시를 교차 조회합니다. `--bench`는 기존 마스터 캐시에서만 측정합니다.
