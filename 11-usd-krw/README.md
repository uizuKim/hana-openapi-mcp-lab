# 11 · 미국 주식의 달러·원화 기준 등락률과 방향 비교

미국 주식이 달러로는 올랐는데 원화로 환산하면 내린 경우를 찾습니다. 달러로 내리고 원화로 오른 종목도 함께 추립니다.

**미국 주식 · 동일 티커와 시장 코드 · 전일 대비**

[Python 실행](python/README.md) · [Rust 실행](rust/README.md) · [입력 명세](contract.json) · [검사 사례](tests/cases.json) · [전체 모듈](../README.md)

## 계산 기준

달러 현재가와 원화 환산 현재가의 전일 대비 등락률을 비교합니다. 원화 기준 등락률에서 달러 기준 등락률을 뺀 값을 퍼센트포인트(%p)로 표시합니다. 한쪽이 0%면 방향이 엇갈린 것으로 보지 않습니다.

```text
D = 달러 등락률(%)
W = 원화 환산 등락률(%)
gap_pp = W − D
reversed = D × W < 0
```

### 합성 데이터로 검산하기

AAPL은 달러 기준 +1.2%, 원화 환산 기준 −0.3%입니다. 두 등락률의 차이는 −0.3 − 1.2 = −1.5%p입니다. 등락 방향이 엇갈려 `reversed=true`가 됩니다. NVDA는 두 값이 모두 음수여서 `false`입니다.

### 결과 해석

두 시세를 순차 조회하므로 수신 시각이 다를 수 있습니다. `delayed`와 `read_utc`도 함께 확인하세요. 등락률 차이만으로 환율 기여분을 분리하거나 개인의 환차손익을 계산할 수 없습니다.

## 입력과 출력

`data[티커].local.change_rate`와 `krw.converted_current_price_change_rate`를 비교합니다. 환율은 `krw.exchange_rate`에서 읽고 시장 코드와 현지 통화를 확인합니다.

요청한 `market_code`와 응답의 시장 코드가 다르거나 현지 통화가 USD가 아니면 `inconsistent_symbol`로 분류해 제외합니다. D로 시작하는 시장 코드는 지연 시세로 표시합니다.

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `rows[].usd_pct` | number · % | 달러 기준 전일 대비 등락률 |
| `rows[].krw_pct` | number · % | 원화 환산 전일 대비 등락률 |
| `rows[].gap_pp` | number · %p | 원화 등락률에서 달러 등락률을 뺀 값 |
| `rows[].reversed` | boolean | 상승·하락 방향이 서로 다르면 참 |
| `rows[].fx` | number · 원/달러 | 원화 환산 응답에 포함된 환율 |
| `rows[].session` | string | 달러 시세의 장 운영 구간 코드 |
| `rows[].read_utc` | array · UTC | 달러·원화 순으로 기록한 수신 시각. 자료에 없으면 각 원소는 `null` |
| `delayed` | boolean | 시장 코드가 지연 시세에 해당하는지 표시 |

<details>
<summary>기본값으로 실행한 JSON 응답</summary>

~~~json
{
  "source": "sample",
  "rows": [
    {
      "symbol": "AAPL",
      "usd_pct": 1.2,
      "krw_pct": -0.3,
      "gap_pp": -1.5,
      "reversed": true,
      "fx": 1365.6,
      "session": "0",
      "read_utc": [
        null,
        null
      ]
    },
    {
      "symbol": "NVDA",
      "usd_pct": -2.0,
      "krw_pct": -3.3,
      "gap_pp": -1.3,
      "reversed": false,
      "fx": 1365.6,
      "session": "0",
      "read_utc": [
        null,
        null
      ]
    }
  ],
  "excluded": [],
  "market_code": "DN",
  "delayed": true
}
~~~

</details>

## CLI와 MCP 실행

모듈 폴더에서 실행하세요. 첫 명령은 [합성 데이터](sample.json)에 기본값을 적용합니다.

**[예시 입력](example.json)으로 실행한 결과**

지연 시세 시장 코드 `DN`에서 AAPL만 비교하면 `gap_pp=-1.5`, `reversed=true`가 나옵니다.

```sh
python python/main.py
python python/main.py --input example.json
```

[MCP 클라이언트](../docs/mcp-clients.md)에 서버를 등록하면 `hana_usd_krw` 도구를 호출할 수 있습니다. 아래 질문은 기본 인수 `{}`에 해당합니다. [Rust 버전](rust/README.md)도 같은 도구 이름과 인수를 씁니다.

> 달러와 원화 기준 등락 방향이 다른 종목은 무엇인가요? 두 등락률의 차이를 %p로 표시해 주세요.

## 로컬 성능

미국 주식 100종목 · 합성 데이터 23,602바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](bench/result.json) · [측정 방법](../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 83.870 | 19.88 | 59.654 | 1.831 | 2.855 | 484.8 | 20.14 | 12,766 |
| Rust | 3.310 | 3.12 | 1.561 | 1.005 | 1.644 | 900.5 | 3.27 | 12,766 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.55배, 최대 RSS는 0.16배였습니다.

로컬 벤치마크에는 외부 시세 조회 시간과 AI 모델의 응답 시간을 포함하지 않았습니다.

## 응답 검증

한 종목의 달러 기준 등락률과 원화 환산 등락률을 대조했습니다. 요청마다 달라지는 수신 시각 `read_utc`는 구현 간 비교에서 제외했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](live.example.json) · [전체 검증 결과](../docs/results.md#응답-검증)

## 공식 문서

[해외주식 현재가 조회](https://developers.hanaw.com/apis/overseas-stock/quotes/get-quote) · [해외주식 원화환산 시세 조회](https://developers.hanaw.com/apis/overseas-stock/quotes/get-quote-krw)
