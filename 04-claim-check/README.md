# 04 · 수정 종가로 검증하는 연속 상승과 보합·하락일

최근 N거래일 동안 매일 주가가 올랐는지 수정 종가로 검증합니다. 보합이나 하락으로 연속 상승이 끊긴 날은 전일 종가와 당일 종가를 함께 보여 줍니다.

**국내주식 · KRX 수정 종가 · 단일 종목**

[Python 실행](python/README.md) · [Rust 실행](rust/README.md) · [입력 명세](contract.json) · [검사 사례](tests/cases.json) · [전체 모듈](../README.md)

## 계산 기준

전일 대비 등락을 N번 비교하려면 수정 종가가 N+1개 필요합니다. 당일 종가가 직전 거래일 종가보다 높을 때만 상승으로 셉니다.

```text
상승일 조건 = Pₜ > Pₜ₋₁
연속 상승 = N개 비교 구간에서 모두 상승
판정 보류 = 관측 종가 수 < N + 1
```

### 합성 데이터로 검산하기

수정 종가 6개로 전일 대비 등락을 5번 비교했습니다. 12월 21일 종가는 10,100원으로 직전 거래일과 같았습니다. 하루라도 보합이면 ‘5거래일 연속 상승’은 `false`입니다.

### 결과 해석

기간 등락률이 플러스여도 중간에 보합이나 하락이 있으면 연속 상승이 끊깁니다. 종가가 부족하면 판단을 보류합니다.

## 입력과 출력

`data.daily[]`에서 `date`와 `close_price`를 읽습니다. 자연어에서 종목과 기간을 추출하는 단계는 호출하는 앱이 맡습니다.

`verdict`는 불리언 값과 문자열 `insufficient`를 구분해 처리하세요. 문자열을 불리언으로 일괄 변환하면 자료 부족을 상승으로 잘못 판정할 수 있습니다.

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `observations` | integer · 개 | 검산에 사용한 수정 종가 수 |
| `verdict` | boolean 또는 string | 참, 거짓 또는 자료 부족 |
| `counterexamples[].date` | string · 거래일 | 상승 조건에 어긋난 날짜 |
| `counterexamples[].previous` | integer · 원 | 직전 거래일 수정 종가 |
| `counterexamples[].close` | integer · 원 | 해당일 수정 종가 |
| `counterexamples[].kind` | string | 보합 또는 하락 구분 |

<details>
<summary>기본값으로 실행한 JSON 응답</summary>

~~~json
{
  "source": "sample",
  "symbol": "005930",
  "days": 5,
  "observations": 6,
  "verdict": false,
  "counterexamples": [
    {
      "date": "20261221",
      "previous": 10100,
      "close": 10100,
      "kind": "flat"
    }
  ],
  "baseline": "20261217",
  "end": "20261224"
}
~~~

</details>

## CLI와 MCP 실행

모듈 폴더에서 실행하세요. 첫 명령은 [합성 데이터](sample.json)에 기본값을 적용합니다.

**[예시 입력](example.json)으로 실행한 결과**

기간을 3거래일로 줄이면 보합일이 비교 대상에서 빠집니다. 수정 종가 4개로 세 구간을 대조한 결과는 `verdict=true`입니다.

```sh
python python/main.py
python python/main.py --input example.json
```

[MCP 클라이언트](../docs/mcp-clients.md)에 서버를 등록하면 `hana_claim_check` 도구를 호출할 수 있습니다. 아래 질문은 기본 인수 `{}`에 해당합니다. [Rust 버전](rust/README.md)도 같은 도구 이름과 인수를 씁니다.

> 최근 5거래일 연속 상승했다는 설명이 맞나요? 보합이나 하락한 날은 전일 종가와 함께 보여 주세요.

## 로컬 성능

5거래일 연속 상승 주장 1건 · 합성 데이터 2,326바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](bench/result.json) · [측정 방법](../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 100.874 | 19.62 | 98.005 | 0.254 | 0.898 | 2,498.3 | 19.94 | 203 |
| Rust | 2.323 | 2.62 | 1.796 | 0.168 | 0.317 | 4,548.9 | 2.88 | 203 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.66배, 최대 RSS는 0.14배였습니다.

로컬 벤치마크에는 외부 시세 조회 시간과 AI 모델의 응답 시간을 포함하지 않았습니다.

## 응답 검증

수정 종가 6개로 5거래일의 전일 대비 등락을 대조했습니다. 이 중 2개 구간에서 연속 상승 조건이 깨졌습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](live.example.json) · [전체 검증 결과](../docs/results.md#응답-검증)

## 공식 문서

[국내주식 일봉 조회](https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-daily)
