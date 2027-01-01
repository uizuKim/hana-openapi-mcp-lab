# 01 · 외국인계와 기관계가 순매수했는데 주가가 내린 종목

외국인계와 기관계가 나란히 순매수했는데도 주가가 내린 종목을 찾습니다. 수급은 기간 누계로, 주가는 수정 종가 기준 등락률로 비교합니다.

**국내주식 · 일봉과 투자자별 수급 · 동일 종목·거래소**

[Python 실행](python/README.md) · [Rust 실행](rust/README.md) · [입력 명세](contract.json) · [검사 사례](tests/cases.json) · [전체 모듈](../README.md)

## 계산 기준

최근 N거래일의 등락률을 구하려면 첫 거래일 직전의 종가가 필요합니다. 직전 거래일의 수정 종가를 P₀, 기준일의 수정 종가를 Pₙ으로 둡니다. 외국인계와 기관계 순매수량은 비교 기간 N일분만 합산합니다.

```text
R = (Pₙ / P₀ − 1) × 100
F = Σ 외국인계 일별 순매수량
I = Σ 기관계 일별 순매수량
선별 조건 = F > 0 AND I > 0 AND R < 0
```

### 합성 데이터로 검산하기

005930은 5거래일 동안 외국인계가 1,000주, 기관계가 600주를 순매수했습니다. 같은 기간 수정 종가는 10,000원에서 9,500원으로 5.0% 하락해 선별 조건을 충족합니다. 000660도 두 주체가 순매수했지만 종가는 2.5% 올라 `other`로 분류합니다.

### 결과 해석

기간 누계가 순매수여도 중간에 순매도한 날이 있을 수 있습니다. 외국인계에는 기타 외국인이 포함되므로 다시 더하면 중복 집계됩니다. 이 결과만으로 매수 의도나 향후 수익률을 판단할 수 없습니다.

## 입력과 출력

`data[종목코드].daily`와 `flows`를 `date`로 연결합니다. 일봉의 `close_price`와 수급의 `foreign_net_buy_quantity`, `institution_net_buy_quantity`를 읽습니다.

기준일 이후 수급은 집계에서 뺍니다. 수정 종가가 N+1개에 못 미치면 `short_history`, 일봉은 있지만 같은 날 수급이 없으면 `missing_flows`로 표시합니다. 기본 거래소는 KRX이고 조회 예시는 SOR입니다. 조회 결과가 비어도 거래소를 자동으로 바꾸지 않습니다.

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `matches[]` | object | 두 주체가 모두 순매수하고 수정 종가가 하락한 종목과 비교 기간 |
| `other[]` | object | 계산은 가능하지만 조건을 충족하지 않은 종목 |
| `matches[].foreign_shares` | integer · 주 | 외국인계 누적 순매수량 |
| `matches[].institution_shares` | integer · 주 | 기관계 누적 순매수량 |
| `matches[].return_pct` | number · % | 기간 직전 수정 종가 대비 등락률 |
| `excluded[].reason` | string | 판정 보류 사유. 수급 누락일은 `dates`에 기록 |

<details>
<summary>기본값으로 실행한 JSON 응답</summary>

~~~json
{
  "source": "sample",
  "exchange": "KRX",
  "price_basis": "ADJUSTED",
  "days": 5,
  "matches": [
    {
      "symbol": "005930",
      "start": "20261218",
      "end": "20261224",
      "baseline": "20261217",
      "foreign_shares": 1000,
      "institution_shares": 600,
      "return_pct": -5.0
    }
  ],
  "other": [
    {
      "symbol": "000660",
      "start": "20261218",
      "end": "20261224",
      "baseline": "20261217",
      "foreign_shares": 1000,
      "institution_shares": 600,
      "return_pct": 2.5
    }
  ],
  "excluded": [
    {
      "symbol": "035420",
      "reason": "missing_flows",
      "dates": [
        "20261218"
      ]
    }
  ]
}
~~~

</details>

## CLI와 MCP 실행

모듈 폴더에서 실행하세요. 첫 명령은 [합성 데이터](sample.json)에 기본값을 적용합니다.

**[예시 입력](example.json)으로 실행한 결과**

두 종목의 5거래일 수급과 수정 종가를 비교합니다. 005930은 `matches`, 000660은 `other`에 들어갑니다. 두 종목 모두 수급 자료가 있어 `excluded`는 비어 있습니다.

```sh
python python/main.py
python python/main.py --input example.json
```

[MCP 클라이언트](../docs/mcp-clients.md)에 서버를 등록하면 `hana_flow_price` 도구를 호출할 수 있습니다. 아래 질문은 기본 인수 `{}`에 해당합니다. [Rust 버전](rust/README.md)도 같은 도구 이름과 인수를 씁니다.

> 최근 5거래일 동안 외국인계와 기관계가 모두 순매수했는데 주가는 내린 종목이 있나요? 자료가 부족한 종목과 빠진 날짜도 알려 주세요.

## 로컬 성능

100종목 × 일봉 6행·수급 5행 · 합성 데이터 73,822바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](bench/result.json) · [측정 방법](../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 105.696 | 20.38 | 82.836 | 5.103 | 12.158 | 169.4 | 20.63 | 14,407 |
| Rust | 5.126 | 3.62 | 2.051 | 2.179 | 11.126 | 294.7 | 4.13 | 14,407 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.43배, 최대 RSS는 0.20배였습니다.

로컬 벤치마크에는 외부 시세 조회 시간과 AI 모델의 응답 시간을 포함하지 않았습니다.

## 응답 검증

SOR 일봉과 투자자별 수급을 거래일별로 맞춰 한 종목의 5거래일 수급과 등락률을 계산했습니다. 선별 조건을 충족하지 않아 `matches`는 0건, `other`는 1건이었습니다. 데이터 누락은 없어 `excluded`도 0건이었습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](live.example.json) · [전체 검증 결과](../docs/results.md#응답-검증)

## 공식 문서

[국내주식 투자자별 매매동향 조회](https://developers.hanaw.com/apis/domestic-stock/investor-flows/get-investor-flow) · [국내주식 일봉 조회](https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-daily)
