# trading-openapi-symbol · 하나증권 종목 검색

종목명, 초성, 티커, 시세용 코드와 주문용 코드로 검색합니다. `preview`를 열고 `삼성전쟈`를 입력하면 오타를 감안해 후보를 최대 4개 보여줍니다. 앱 키 없이 사용할 수 있습니다.

[Python 사용법](python/README.md) · [Rust 사용법](rust/README.md) · [마스터 갱신](#마스터-갱신) · [성능 비교](#성능-비교) · [실시간 시세 구독](../secure-request/README.md#실시간-시세-구독)

## 패키지 설치

0.3.0부터 패키지와 실행 명령이 `hana-symbol`에서 `trading-openapi-symbol`로 바뀝니다. 기존 설정 `~/.hana-cli/hana-symbol.json`과 종목 색인 `~/.hana-symbol/v1.sqlite3`을 그대로 사용합니다. 이 폴더에서 한 가지 구현만 설치하세요.

| Python | Rust |
| --- | --- |
| `uv tool install .` | `cargo install --locked --path .` |

설치 후 `trading-openapi-symbol config show --json`으로 설정을 확인하세요. [선택형 별칭](../docs/cli.md#터미널-별칭)을 불러오면 `t-symbol`로 실행할 수 있습니다.

## 이용 조건

**상업적 이용과 유·무상 재배포를 금지합니다.** 개인은 본인 명의 계좌에서 자기 자산을 직접 투자·관리해 수익을 얻을 수 있습니다. 그 밖에는 비상업적 연구에 필요한 범위에서만 사용할 수 있습니다.

[CLI 라이선스 2.0](LICENSE)은 원본과 수정본의 소스 코드, 실행 파일, 패키지, 문서에 적용됩니다. 기존 `hana-symbol` 등 [MIT](LICENSE-MIT) 또는 1.0 라이선스로 제공된 사본에는 당시 허락된 권리가 유지됩니다.

## 설치 없이 실행하기

[uvx](../docs/cli.md#패키지-설치)로 이 폴더에서 실행하세요.

~~~sh
uvx --from . trading-openapi-symbol preview --asset kr-stock
~~~

## 터미널 환경설정

<details>
<summary>국내주식으로 검색 범위를 좁힌 화면</summary>

~~~text
trading-openapi-symbol  ·  종목 검색 환경설정
[검색 조건]    마스터·출력    변경 1건
─────────────────────────────────────────────────────────────────────────────
› 자산군                                                          * 국내주식
  시장                                                                  전체
  검색 결과 수                                                             4
  검색 방식                                                        유사 검색

─────────────────────────────────────────────────────────────────────────────
검색과 미리보기에 적용합니다. 한 번만 바꾸려면 --asset을 지정하세요.
↑↓ 이동  ←→ 변경  Enter 선택  Tab 탭  S 저장  R 기본값  Esc 취소
~~~

</details>

`trading-openapi-symbol config`를 실행하세요. Python 소스를 받았다면 이 폴더에서 `python . config`를 실행하면 됩니다. 방향키로 조건을 고르고 `S`로 변경 전후를 확인한 뒤 `Enter`로 저장하세요.

- **검색 조건**에서 자산군과 시장을 고릅니다. 두 조건을 모두 충족하는 종목만 검색하므로, 국내주식에서 미국주식으로 바꿀 때는 시장도 확인하세요. `search`의 결과 수와 일치 방식도 정할 수 있습니다.
- **마스터·출력**에서 오프라인 검색과 JSON 출력을 설정합니다. `Tab`으로 이동하세요. 오프라인 검색은 이미 받은 마스터를 읽습니다. `update`에는 기존 갱신 주기가 적용됩니다.

`preview`는 검색 결과 수나 정확히 일치 설정과 관계없이 유사한 종목을 네 개까지 표시합니다. 저장한 조건을 모두 건너뛰려면 `trading-openapi-symbol --no-config search 애플`을 실행하세요. [설정 조회와 초기화](../docs/cli.md#터미널-환경설정)

## 종목 네 개 미리보기

`symbol-search` 폴더에서 Python과 Rust 중 하나를 골라 실행하세요. 첫 검색 때 [하나증권 종목 마스터](https://developers.hanaw.com/apis/symbol-master)를 내려받습니다. 다음 검색부터는 두 구현이 같은 캐시를 읽습니다.

**Python 3.10 이상**

소스에서 실행하기 전에 `python -m pip install "apsw>=3.54.0.0,<4"`로 SQLite 드라이버를 설치하세요.

~~~sh
python . preview --asset kr-stock
python . search 삼성전쟈 --asset kr-stock
python . search ㅅㅅㅈㅈ
python . search 애플 --market NS --json
~~~

**Rust 1.91 이상**

~~~sh
cargo run --release --locked --manifest-path Cargo.toml -- preview --asset kr-stock
cargo run --release --locked --manifest-path Cargo.toml -- search 삼성전쟈 --asset kr-stock
~~~

`preview`는 글자를 입력하거나 지울 때마다 결과를 갱신합니다. 창이 좁으면 주문용 코드를 생략하고 종목명을 줄여서 시세용 코드가 잘리지 않게 표시합니다. Enter나 Esc를 누르면 종료합니다. 국내주식으로 범위를 좁혀 `삼성전쟈`를 검색한 예입니다.

~~~text
1. 삼성전자    · 국내주식 KRX/NXT · 시세 005930 · 주문 KR7005930003 · 유사
2. 삼성전자우  · 국내주식 KRX     · 시세 005935 · 주문 KR7005931001 · 유사
3. 삼성전기    · 국내주식 KRX/NXT · 시세 009150 · 주문 KR7009150004 · 유사
4. 삼성전기우  · 국내주식 KRX     · 시세 009155 · 주문 KR7009151002 · 유사
~~~

종목명이 같아도 거래소가 다를 수 있습니다. 예를 들어 `삼성전기`라는 이름은 한국과 중국 시장에 모두 나옵니다. 계좌 시스템과 연동할 때는 **시장과 종목코드를 함께 확인**하세요. CLI는 후보를 자동 선택하거나 주문을 전송하지 않습니다.

## 검색 방법

| 입력 | 동작 |
| --- | --- |
| `search 검색어` | 기본 4건. `--limit 1`부터 `--limit 100`까지 지정 가능 |
| `preview` | 입력 중 상위 4건 표시. 파이프에서는 검색어 한 줄마다 JSON 한 줄 반환 |
| `--exact` | 공백·기호·영문 대소문자를 정리한 뒤 일치하는 항목만 반환 |
| `--market NS` | 나스닥 종목만 조회. `KRX`, `NXT`, `YS`, `CME` 등도 지정 가능 |
| `--asset kr-stock` | 자산군 하나로 제한. 아래 표에 전체 값 수록 |
| `--offline` | 캐시만 사용. 확인 후 24시간이 지나면 경고 표시 |
| `--json` | 검색 근거, 코드, 거래 시장, 캐시 상태를 JSON으로 출력 |
| `--cache-dir PATH` | 캐시 위치 지정. 두 언어에 같은 경로를 지정하면 갱신 시각도 공유 |

검색 순서는 일치, 앞부분 일치, 부분 일치, 유사 일치입니다. 유사 검색에서는 검색어 길이에 따라 글자 삽입·삭제·치환·인접 글자 교환을 한두 번까지 허용합니다. 한글은 초성·중성·종성 차이도 비교합니다. `삼성전쟈`와 `삼성전자`는 중성 하나만 달라 `삼성전기`보다 가까운 이름으로 봅니다.

`matched_by`를 보면 검색어가 종목명과 일치했는지, 티커와 일치했는지 알 수 있습니다. `match`는 일치 방식이고 `score`는 정렬에 쓰는 점수입니다. 후보가 네 개보다 적으면 조건을 충족한 종목만 표시합니다. `삼전`과 `하닉` 같은 [별칭](aliases.json)은 CLI에서 따로 관리합니다.

### 자산군과 코드

| `--asset` | 대상 | 입력 예시 |
| --- | --- | --- |
| `kr-stock` | 국내주식 및 ETF 외 국내 상장 종목 | `005930`, `KR7005930003` |
| `kr-etf` | 국내 ETF | `KODEX 200` |
| `kr-index` | 국내 업종지수 | `001` |
| `kr-future`, `kr-option` | 국내선물, 국내옵션 | `K200`, `A016C000` |
| `global-stock` | 해외주식과 해외 상장 ETF | `애플`, `AAPL`, `NSAAPL` |
| `global-future` | 해외선물 | `미니 S&P 500`, `ESH7`, `ESH27` |
| `fx` | 환율 | `USDKRWSMBS` |
| `indicator` | 해외지수와 참고 시세 | `DJI@DJI` |

국내주식은 KRX·NXT 명부에 같은 단축코드가 있으면 한 줄로 합쳐 `venues`에 두 시장을 표시합니다. ETF 명부에만 있는 종목은 `order_symbol`을 비워 둡니다. 국내파생은 주간·야간 파일에 공통으로 있는 표준종목코드를 한 번만 표시합니다.

해외주식은 시장 코드와 티커를 함께 사용합니다. 애플의 현재가를 REST로 조회할 때는 `market_code=NS`와 `symbol=AAPL`을 따로 보냅니다. 웹소켓에서는 두 값을 붙인 `stream_key=NSAAPL`을 사용합니다. 해외선물은 마스터의 `quote_symbol`과 `order_symbol`을 그대로 씁니다. 예시 월물의 만기와 거래 가능 여부는 조회일에 다시 확인하세요.

`stream_key`는 구독 메시지에 쓸 후보 값입니다. 구독할 채널과 실시간 시세 이용 권한은 별도로 확인해야 합니다. 업종지수는 `industry_codes`에, 종목과 환율은 `symbols`에 넣습니다. [보안 CLI](../secure-request/)에서 다음과 같이 구독 전에 입력을 검증할 수 있습니다.

~~~sh
python ../secure-request/python/trading_openapi_secure.py stream --channel overseas.stocks.trades --symbols NSAAPL --dry-run
~~~

## 마스터 갱신

종목 캐시는 본인만 수정할 수 있는 폴더에 두세요. 캐시 경로의 링크, 다중 연결 파일, 다른 일반 사용자가 수정할 수 있는 폴더나 파일을 거부합니다. DB와 `-journal`·`-wal`·`-shm`을 함께 확인합니다. Python은 APSW, Rust는 패키지에 포함된 SQLite를 사용합니다. 두 구현 모두 SQLite 3.54.0 이상이 필요합니다. 안전하지 않은 캐시는 `unsafe_cache`로 알립니다.

**같은 캐시에서 마지막 확인 후 24시간 동안은 서버에 접속하지 않습니다.** `update`를 여러 번 호출해도 같은 기준이 적용됩니다. 다음 확인 시각이 지나면 첫 검색이나 `update`가 갱신을 시작합니다. 사용하지 않는 동안 백그라운드 작업은 없습니다.

~~~sh
python . status --json
python . update --json
python . search 005930 --exact --offline
~~~

1. 최초 실행 시 [파일 목록](sources.json)에 있는 35개 ZIP을 받습니다. 회원사와 장 운영 시간표는 종목 검색 범위에서 제외했습니다.
2. 24시간 뒤에는 파일별로 `HEAD` 요청을 보내 ETag와 크기를 확인합니다. ETag가 없으면 최종 수정 시각과 크기를 비교합니다.
3. 변경 표시가 있으면 `Range` 요청으로 ZIP 헤더 30바이트를 읽습니다. 압축 전 크기와 CRC32가 같으면 기존 파일을 유지합니다. 이 비교값은 변경 감지에만 사용합니다.
4. 원본이 바뀐 파일만 다시 받습니다. 파일명과 크기, 압축 데이터, CP949 고정폭 필드를 검증한 뒤 완성된 색인을 SQLite 트랜잭션으로 교체합니다.

`status --json`은 로컬 캐시만 읽습니다. `cache.sources`에서 서버가 알린 파일별 최종 수정 시각(`last_modified`)과 CLI의 확인 시각을 구분할 수 있습니다. `checked_at`과 `next_check_at`은 유닉스 시각(초)입니다. 오늘 확인한 파일에도 이전 월물이 남아 있을 수 있으니 선물·옵션은 최종거래일을 확인하세요.

갱신에 실패하면 마지막으로 완성된 검색 결과를 제공하고 `cache.stale=true`와 경고를 남깁니다. 먼저 받은 정상 파일은 다음 시도 때 다시 내려받지 않습니다. 첫 색인이 완성되지 않았다면 오류로 종료합니다. 기본 캐시는 사용자 홈의 `.hana-symbol/v1.sqlite3`입니다.

`ovrsfutcode` 파일에 없는 EUREX·HKEX·SGX 종목이나 해외옵션은 이 목록만으로 조회할 수 없습니다. [거래소별 종목 조회](https://developers.hanaw.com/apis/overseas-derivatives/products/get-symbol-by-exchange)에서 확인하세요.

## 성능 비교

| 작업 | Python P50 / P95 (ms) | Rust P50 / P95 (ms) |
| --- | ---: | ---: |
| CLI 실행과 `삼성전` 검색 | 68.398 / 85.481 | 2.824 / 3.272 |
| 미리보기 · `삼성전` | 0.513 / 0.672 | 0.368 / 0.454 |
| 미리보기 · `ㅅㅅㅈㅈ` | 0.442 / 0.521 | 0.309 / 0.332 |
| 미리보기 · `삼성전쟈` | 5.976 / 6.495 | 2.758 / 3.280 |
| 미리보기 · `AAPL` | 0.421 / 0.514 | 0.386 / 0.598 |

개인 설정의 영향을 제외하기 위해 CLI에는 `--no-config`를 적용했습니다.

Linux x86_64에서 Python 3.11.2와 Rust 1.91.1 릴리스 빌드로 종목·지표 60,284개를 검색했습니다. 같은 SQLite 캐시로 3회 예열 후 31회씩 측정했습니다. P50은 중앙값, P95는 95백분위수입니다. 첫 행에는 프로세스 시작과 종료가 포함됩니다. 나머지는 실행 중인 프로세스에 검색어를 보낸 시점부터 JSON 한 줄을 받기까지 걸린 시간입니다. 마스터 수신과 색인 생성, 터미널 화면 표시는 제외했습니다. [측정 원본](checks/performance.json) · [재현 스크립트](checks/benchmark.py)

## 검증

Windows와 Linux에서 [고정폭 예제](checks/test_python.py)를 이용해 갱신 시각, 단일 파일 변경, 중복 갱신, 장애 복구를 점검했습니다. Windows에서는 공식 파일 35개를 두 언어로 각각 읽었습니다. 종목·지표 60,284개와 검색어 253,120개가 일치했고, 서로 만든 캐시로 검색한 148개 질의의 결과와 순위도 같았습니다. 상장과 만기에 따라 실제 건수는 달라집니다.

~~~sh
python -B checks/run.py
python -B checks/run.py --bench
~~~

첫 명령은 두 구현을 빌드하고 로컬 예제로 비교합니다. 두 번째 명령은 기존 캐시로 검색 시간도 측정합니다. 처음 빌드할 때는 Cargo가 의존성을 내려받을 수 있습니다.
