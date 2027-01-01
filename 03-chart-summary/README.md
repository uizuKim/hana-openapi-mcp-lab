# 03 · 수정주가 기준 최고가·최저가와 최대 거래량 기록일

수정주가 일봉에서 기간 최고가와 최저가, 최대 일거래량을 기록한 날짜를 찾습니다. 같은 기록을 세운 날이 여럿이면 모두 반환합니다.

**국내주식 · KRX 수정주가 일봉 · 최근 N거래일**

[Python 실행](python/README.md) · [Rust 실행](rust/README.md) · [입력 명세](contract.json) · [검사 사례](tests/cases.json) · [전체 모듈](../README.md)

## 계산 기준

기준일까지의 일봉을 거래일 순으로 정렬해 최근 N개를 고릅니다. 일중 고가와 저가에서 가격의 극값을 찾고 일별 누적 거래량에서 최댓값을 구합니다.

```text
기간 고가 = max(high_price)
기간 저가 = min(low_price)
최대 일거래량 = max(accumulated_volume)
```

### 합성 데이터로 검산하기

20거래일 중 최고가는 11,000원으로 12월 23일과 24일에 두 번 나왔습니다. 거래량이 가장 많았던 날은 12월 17일로 이날 120,000주가 거래됐습니다.

### 결과 해석

장중 고가와 저가는 종가와 다를 수 있습니다. 가격을 비교할 때는 수정주가 적용 기준을 맞춰야 합니다. 기간 최고가와 최저가만으로는 가격 경로나 최대 낙폭을 알 수 없습니다.

## 입력과 출력

`data[종목코드].daily[]`의 `date`를 기준으로 `high_price`, `low_price`, `accumulated_volume`을 읽습니다. 서버 요청은 `price_adjustment_type=ADJUSTED`입니다.

아직 형성 중인 당일 일봉을 제외하려고 서버 조회 기준일을 한국 시간 전일까지로 제한합니다. 일봉 수가 부족한 종목은 `short_history`, 거래일이 중복된 종목은 `duplicate_date`로 분류해 제외합니다.

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `rows[].start` | string · 거래일 | 관측 구간의 첫 날짜 |
| `rows[].end` | string · 거래일 | 관측 구간의 마지막 날짜 |
| `rows[].high.value` | integer · 원 | 기간 중 최고가 |
| `rows[].low.value` | integer · 원 | 기간 중 최저가 |
| `rows[].volume.value` | integer · 주 | 최대 일거래량 |
| `rows[].high.dates[]` | string · 거래일 | 최고가 기록일. `low`와 `volume`도 같은 구조 |

<details>
<summary>기본값으로 실행한 JSON 응답</summary>

~~~json
{
  "source": "sample",
  "rows": [
    {
      "symbol": "005930",
      "start": "20261127",
      "end": "20261224",
      "high": {
        "value": 11000,
        "dates": [
          "20261223",
          "20261224"
        ]
      },
      "low": {
        "value": 8300,
        "dates": [
          "20261127"
        ]
      },
      "volume": {
        "value": 120000,
        "dates": [
          "20261217"
        ]
      }
    }
  ],
  "excluded": [],
  "price_basis": "ADJUSTED"
}
~~~

</details>

## CLI와 MCP 실행

모듈 폴더에서 실행하세요. 첫 명령은 [합성 데이터](sample.json)에 기본값을 적용합니다.

**[예시 입력](example.json)으로 실행한 결과**

최근 5개 일봉으로 기간을 좁히면 최고가는 11,000원으로 같지만 최대 일거래량은 10,004주로 줄어듭니다.

```sh
python python/main.py
python python/main.py --input example.json
```

[MCP 클라이언트](../docs/mcp-clients.md)에 서버를 등록하면 `hana_chart_summary` 도구를 호출할 수 있습니다. 아래 질문은 기본 인수 `{}`에 해당합니다. [Rust 버전](rust/README.md)도 같은 도구 이름과 인수를 씁니다.

> 최근 20거래일의 최고가와 최저가, 최대 거래량을 기록한 날짜를 모두 찾아 주세요.

## 로컬 성능

100종목 × 250일 · 합성 데이터 2,203,033바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](bench/result.json) · [측정 방법](../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 239.166 | 34.75 | 85.612 | 128.640 | 239.505 | 6.8 | 38.05 | 18,767 |
| Rust | 92.165 | 26.88 | 2.245 | 76.190 | 117.448 | 12.1 | 29.76 | 18,767 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.59배, 최대 RSS는 0.78배였습니다. 요약 결과의 텍스트 크기는 입력의 0.85%였습니다.

로컬 벤치마크에는 외부 시세 조회 시간과 AI 모델의 응답 시간을 포함하지 않았습니다.

## 응답 검증

수정주가 일봉 20개에서 기간 최고가, 최저가, 최대 일거래량을 기록한 거래일을 확인했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](live.example.json) · [전체 검증 결과](../docs/results.md#응답-검증)

## 공식 문서

[국내주식 일봉 조회](https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-daily)
