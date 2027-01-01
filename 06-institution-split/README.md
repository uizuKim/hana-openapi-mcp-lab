# 06 · 기관계 순매수일의 연기금·금융투자 매매 방향

기관계가 순매수한 날에도 연기금과 금융투자의 매매 방향은 엇갈릴 수 있습니다. 두 주체가 동반 순매수한 날과 한쪽이라도 순매도한 날을 구분합니다.

**국내주식 · 투자자별 일별 수급 · 동일 종목·거래소**

[Python 실행](python/README.md) · [Rust 실행](rust/README.md) · [입력 명세](contract.json) · [검사 사례](tests/cases.json) · [전체 모듈](../README.md)

## 계산 기준

기관계 순매수량이 양수인 날만 추립니다. 연기금과 금융투자가 모두 순매수한 일수와 한쪽이라도 순매도한 일수를 따로 집계합니다.

```text
비교 대상 = 기관계 순매수량 > 0
동반 순매수 = 연기금 > 0 AND 금융투자 > 0
방향 불일치 = 연기금 < 0 OR 금융투자 < 0
```

### 합성 데이터로 검산하기

5거래일 중 기관계는 4일간 순매수했습니다. 이 가운데 연기금과 금융투자가 함께 순매수한 날은 2일입니다. 12월 23일에는 기관계가 100주 순매수했지만 금융투자는 25주 순매도했습니다.

### 결과 해석

연기금과 금융투자 수급은 이미 기관계 합계에 포함됩니다. 한쪽의 순매수량이 0이고 다른 쪽이 양수라면 동반 순매수와 방향 불일치 어느 쪽에도 해당하지 않습니다.

## 입력과 출력

`data[종목코드].flows[]`에서 `institution_net_buy_quantity`, `pension_fund_net_buy_quantity`, `financial_investment_net_buy_quantity`를 날짜별로 읽습니다.

기준일 이후의 수급을 제외한 뒤 최근 N일을 집계합니다. 자료가 부족하면 `short_history`를 반환합니다. 기본 거래소는 KRX이고 조회 예시에서는 SOR를 지정했습니다.

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `exchange` | string | 선택한 거래소 코드 |
| `rows[].institution_buy_days` | integer · 일 | 기관계 순매수 일수 |
| `rows[].both_buy_days` | integer · 일 | 기관계·연기금·금융투자가 모두 순매수한 일수 |
| `rows[].divergence[].date` | string · 거래일 | 세부 주체 중 한쪽 이상이 순매도한 날 |
| `rows[].divergence[].total` | integer · 주 | 기관계 순매수량. `pension`은 연기금, `financial`은 금융투자 |

<details>
<summary>기본값으로 실행한 JSON 응답</summary>

~~~json
{
  "source": "sample",
  "exchange": "KRX",
  "rows": [
    {
      "symbol": "005930",
      "start": "20261218",
      "end": "20261224",
      "institution_buy_days": 4,
      "both_buy_days": 2,
      "divergence": [
        {
          "date": "20261223",
          "total": 100,
          "pension": 20,
          "financial": -25
        },
        {
          "date": "20261224",
          "total": 100,
          "pension": -10,
          "financial": 35
        }
      ]
    }
  ],
  "excluded": []
}
~~~

</details>

## CLI와 MCP 실행

모듈 폴더에서 실행하세요. 첫 명령은 [합성 데이터](sample.json)에 기본값을 적용합니다.

**[예시 입력](example.json)으로 실행한 결과**

최근 3거래일 중 기관계 순매수일은 2일입니다. 이 가운데 연기금과 금융투자가 동반 순매수한 날은 0일입니다.

```sh
python python/main.py
python python/main.py --input example.json
```

[MCP 클라이언트](../docs/mcp-clients.md)에 서버를 등록하면 `hana_institution_split` 도구를 호출할 수 있습니다. 아래 질문은 기본 인수 `{}`에 해당합니다. [Rust 버전](rust/README.md)도 같은 도구 이름과 인수를 씁니다.

> 기관계 순매수일 중 연기금이나 금융투자가 순매도한 날짜와 수량을 보여 주세요.

## 로컬 성능

100종목 × 60거래일 · 합성 데이터 840,632바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](bench/result.json) · [측정 방법](../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 178.539 | 25.59 | 85.703 | 47.668 | 76.699 | 19.6 | 28.28 | 158,059 |
| Rust | 35.771 | 12.31 | 2.197 | 32.560 | 56.946 | 28.6 | 13.72 | 158,059 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.68배, 최대 RSS는 0.49배였습니다.

로컬 벤치마크에는 외부 시세 조회 시간과 AI 모델의 응답 시간을 포함하지 않았습니다.

## 응답 검증

SOR 기준으로 최근 5거래일의 기관계 순매수량을 연기금과 금융투자의 순매수량과 대조했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](live.example.json) · [전체 검증 결과](../docs/results.md#응답-검증)

## 공식 문서

[국내주식 투자자별 매매동향 조회](https://developers.hanaw.com/apis/domestic-stock/investor-flows/get-investor-flow)
