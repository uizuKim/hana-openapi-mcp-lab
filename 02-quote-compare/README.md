# 02 · 종목별 시세 기준 시각과 지연 여부 비교

같은 거래소에서 조회한 종목이라도 마지막 시세 시각은 다를 수 있습니다. 가장 최근 시세를 기준으로 종목별 시차를 구합니다.

**국내주식 · 동일 거래소의 종목별 현재가 · KST**

[Python 실행](python/README.md) · [Rust 실행](rust/README.md) · [입력 명세](contract.json) · [검사 사례](tests/cases.json) · [전체 모듈](../README.md)

## 계산 기준

당일 체결이 있는 종목 중 가장 늦은 유효 시세 시각을 기준으로 잡습니다. 시차가 허용값을 초과할 때만 지연으로 분류합니다.

```text
T = max(유효 시세 일시)
lag_seconds = T − 종목별 시세 일시
stale = lag_seconds > tolerance
```

### 합성 데이터로 검산하기

005930의 시세 기준 시각은 14시 45분, 000660은 14시 43분입니다. 000660의 시차는 120초로 기본 허용값 60초를 넘습니다. 허용값을 120초로 올리면 경계값에 걸려 `stale=false`가 됩니다.

### 결과 해석

모든 종목의 시세가 함께 늦어지면 상대 시차는 0초일 수 있습니다. 종목별 거래 빈도나 시세 생성 시각도 시차에 영향을 주므로 이 값만으로 네트워크 지연을 판단할 수 없습니다.

## 입력과 출력

`data[종목코드].quote`에서 `date`와 `time`을 결합합니다. `is_intraday_traded`가 `Y`인 행만 비교합니다.

당일 체결이 없으면 `no_trades`, 비교할 시세가 없으면 `unavailable`로 표시합니다. 조회 오류가 난 종목은 기준 시각을 정할 때 제외합니다.

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `latest_kst` | string 또는 null · KST | 유효 시세 중 가장 늦은 일시 |
| `rows[].as_of_kst` | string · KST | 종목별 시세 일시(YYYYMMDDHHMMSS) |
| `rows[].lag_seconds` | integer · 초 | 가장 늦은 시세와의 차이 |
| `rows[].stale` | boolean | 허용 시차 초과 여부 |
| `rows[].turnover_krw` | integer · 원 | 누적 거래대금 |
| `excluded[].reason` | string | 당일 체결 없음, 자료 부족, 조회 실패 등 제외 사유 |

<details>
<summary>기본값으로 실행한 JSON 응답</summary>

~~~json
{
  "source": "sample",
  "exchange": "KRX",
  "latest_kst": "20261224144500",
  "rows": [
    {
      "symbol": "005930",
      "as_of_kst": "20261224144500",
      "price_krw": 10000,
      "change_pct": 1.2,
      "turnover_krw": 9500000,
      "lag_seconds": 0,
      "stale": false
    },
    {
      "symbol": "000660",
      "as_of_kst": "20261224144300",
      "price_krw": 10000,
      "change_pct": -0.5,
      "turnover_krw": 9500000,
      "lag_seconds": 120,
      "stale": true
    }
  ],
  "excluded": [
    {
      "symbol": "035420",
      "reason": "no_trades"
    },
    {
      "symbol": "035720",
      "reason": "unavailable"
    }
  ]
}
~~~

</details>

## CLI와 MCP 실행

모듈 폴더에서 실행하세요. 첫 명령은 [합성 데이터](sample.json)에 기본값을 적용합니다.

**[예시 입력](example.json)으로 실행한 결과**

허용 시차를 120초로 늘리면 000660은 `lag_seconds=120`이어도 `stale=false`로 바뀝니다.

```sh
python python/main.py
python python/main.py --input example.json
```

[MCP 클라이언트](../docs/mcp-clients.md)에 서버를 등록하면 `hana_quote_compare` 도구를 호출할 수 있습니다. 아래 질문은 기본 인수 `{}`에 해당합니다. [Rust 버전](rust/README.md)도 같은 도구 이름과 인수를 씁니다.

> 가장 최근 시세와 60초 넘게 차이 나는 종목은 무엇인가요? 당일 체결이 없는 종목은 구분해 주세요.

## 로컬 성능

100종목, 조회 실패 5건 포함 · 합성 데이터 18,092바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](bench/result.json) · [측정 방법](../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 155.292 | 19.82 | 97.435 | 3.017 | 10.453 | 243.4 | 20.17 | 13,490 |
| Rust | 3.421 | 3.00 | 2.065 | 1.162 | 5.416 | 541.7 | 3.20 | 13,490 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.39배, 최대 RSS는 0.16배였습니다.

로컬 벤치마크에는 외부 시세 조회 시간과 AI 모델의 응답 시간을 포함하지 않았습니다.

## 응답 검증

두 종목 모두 당일 체결과 유효한 시세 시각이 있어 시차를 계산했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](live.example.json) · [전체 검증 결과](../docs/results.md#응답-검증)

## 공식 문서

[국내주식 현재가 상세 조회](https://developers.hanaw.com/apis/domestic-stock/quotes/get-quote-full)
