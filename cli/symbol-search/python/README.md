# Python · 종목 검색과 미리보기

Python 3.10 이상이 필요합니다. 소스를 직접 실행할 때는 `python -m pip install "apsw>=3.54.0.0,<4"`로 SQLite 드라이버를 설치합니다. 패키지를 설치하면 함께 설치됩니다. 설치 없이 실행하려면 [uvx 사용법](../../docs/cli.md)을 참고하세요. 아래 명령은 `symbol-search/python` 폴더에서 실행합니다. [검색 옵션](../README.md#검색-방법) · [Rust 실행](../rust/README.md)

## 패키지 설치

0.3.0부터 [패키지와 실행 명령](../../docs/cli.md#패키지-설치)이 바뀝니다. [이용 조건](../README.md#이용-조건)을 확인하세요.

Rust 버전도 설치했다면 `trading-openapi-symbol` 명령이 어느 쪽을 실행하는지 먼저 확인하세요.

~~~sh
uv tool install ..
trading-openapi-symbol config show --json
~~~

## 터미널 환경설정

`python trading_openapi_symbol.py config`로 [이 도구의 설정](../README.md#터미널-환경설정)을 엽니다. 자산군과 시장을 지정하면 검색과 미리보기에 함께 적용됩니다. 미리보기는 최대 네 종목을 표시합니다.

`python trading_openapi_symbol.py config show --json`으로 현재 값을 읽을 수 있습니다. 같은 사용자의 Python과 Rust가 [설정 파일](../../docs/cli.md#터미널-환경설정)을 공유합니다.

## 첫 검색

~~~sh
python trading_openapi_symbol.py search 삼성전쟈 --asset kr-stock
python trading_openapi_symbol.py preview --market KRX
python trading_openapi_symbol.py search ㅅㅅㅈㅈ
python trading_openapi_symbol.py search AAPL --market NS --json
~~~

`preview`는 키를 누를 때마다 상위 네 종목을 표시합니다. Enter나 Esc로 닫습니다. 첫 검색 때는 종목 마스터를 받고 색인을 만드는 시간이 추가로 걸립니다. 이후에는 Rust와 같은 캐시를 읽습니다.

프로그램에서 여러 종목을 연속으로 찾을 때는 `preview --json`에 검색어를 한 줄씩 쓰고 응답도 한 줄씩 읽으세요. 다음 예시는 미리 받은 캐시를 사용합니다.

~~~python
import json
import subprocess
import sys

cmd = [sys.executable, "trading_openapi_symbol.py", "preview", "--json", "--offline"]
with subprocess.Popen(
    cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8"
) as proc:
    for query in ("삼성전쟈", "ㅅㅅㅈㅈ", "AAPL"):
        print(query, file=proc.stdin, flush=True)
        reply = json.loads(proc.stdout.readline())
        for row in reply["results"]:
            print(row["name"], row["market_code"], row["quote_symbol"])
    proc.stdin.close()
~~~

## 파일과 검색 순위

- [cache.py](cache.py)는 파일별 마지막 확인 시각을 보관합니다. 24시간이 지나면 메타데이터와 ZIP 헤더를 차례로 대조하고 바뀐 파일만 내려받습니다.
- [instruments.py](instruments.py)는 [공식 종목 마스터](https://developers.hanaw.com/apis/symbol-master)의 바이트 위치에 맞춰 한글명과 코드를 읽습니다. 주문용 코드가 없으면 값을 만들지 않습니다.
- [search.py](search.py)는 티커와 한글 초성, 별칭을 함께 검색합니다. SQLite에 FTS5와 trigram 토크나이저가 있으면 세 글자 이상인 부분 문자열의 검색 범위를 좁힙니다. 해당 기능이 없으면 기본 색인으로 검색합니다.

~~~sh
python trading_openapi_symbol.py status --json
python trading_openapi_symbol.py update --json
python trading_openapi_symbol.py search ESH27 --offline --exact
~~~

`update`에도 24시간 기준이 적용됩니다. `downloads`는 전체 파일을 받은 횟수입니다. `head_requests`와 `header_probes`는 각각 메타데이터와 30바이트 헤더를 확인한 횟수입니다. [캐시 관리와 복구](../README.md#마스터-갱신)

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
python -B ../checks/test_python.py
python -B ../checks/run.py --bench
~~~

첫 명령은 실제 종목 파일을 내려받지 않고 갱신 주기, 검색 순위, 파일 손상과 복구를 검사합니다. 두 번째 명령은 Rust 1.91 이상과 기존 마스터 캐시가 필요합니다.
