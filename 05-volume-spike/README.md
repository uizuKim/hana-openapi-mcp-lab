# 05 · 직전 구간 대비 거래량 배수와 급증 여부

장중 거래량이 급증했는지 살필 때 최근 N분간 거래량을 바로 앞 N분과 비교합니다. 두 구간의 거래량과 배수를 함께 반환합니다.

**국내주식 · KRX 당일 1분봉 · 서로 겹치지 않는 두 구간**

[Python 실행](python/README.md) · [Rust 실행](rust/README.md) · [입력 명세](contract.json) · [검사 사례](tests/cases.json) · [전체 모듈](../README.md)

## 계산 기준

같은 거래일에 연속으로 형성된 1분봉 2N개를 시간순으로 나눕니다. 최근 N개 봉의 거래량 합계를 직전 N개 봉의 거래량 합계로 나눕니다.

```text
previous = Σ 직전 N개 분봉 거래량
recent = Σ 최근 N개 분봉 거래량
ratio = recent / previous
spike = ratio ≥ multiple
```

### 합성 데이터로 검산하기

09시 00분부터 04분까지 50주, 05분부터 09분까지 125주가 거래됐습니다. 최근 구간의 거래량은 직전 구간의 2.5배입니다. 급증 기준을 2배로 두면 조건을 충족하지만 3배로 높이면 충족하지 않습니다.

### 결과 해석

직전 구간의 거래량이 적으면 몇 건의 체결만으로도 배수가 커질 수 있습니다. 두 구간의 절대 거래량도 함께 확인해야 합니다. 거래량만으로 매매 주체나 주가 방향을 추론할 수 없습니다.

## 입력과 출력

`data[종목코드].bars[]`의 `date`, `time`, `volume`을 사용합니다. 서버에서는 KRX 원주가 1분봉 중 봉에 표시된 시각에서 60초 이상 지난 봉을 선택합니다.

분봉 간격이 60초에서 벗어나거나 거래일이 바뀌면 `missing_interval`을 반환합니다. 직전 구간의 거래량이 0이면 배수를 계산할 수 없어 `zero_baseline`으로 처리합니다. `spike`는 반올림 전 배수로 판정합니다.

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `rows[].previous` | integer · 주 | 직전 구간 거래량 합계 |
| `rows[].recent` | integer · 주 | 최근 구간 거래량 합계 |
| `rows[].ratio` | number · 배 | 표시용 비율. 소수점 이하 여섯 자리로 반올림 |
| `rows[].spike` | boolean | 기준 배율 이상 여부 |
| `rows[].previous_start` | string · KST | 직전 구간 첫 봉 시각. 끝은 `previous_end` |
| `rows[].recent_start` | string · KST | 최근 구간 첫 봉 시각. 끝은 `end` |

<details>
<summary>기본값으로 실행한 JSON 응답</summary>

~~~json
{
  "source": "sample",
  "rows": [
    {
      "symbol": "005930",
      "date": "20261224",
      "end": "090900",
      "previous_start": "090000",
      "previous_end": "090400",
      "recent_start": "090500",
      "previous": 50,
      "recent": 125,
      "ratio": 2.5,
      "spike": true
    }
  ],
  "excluded": []
}
~~~

</details>

## CLI와 MCP 실행

모듈 폴더에서 실행하세요. 첫 명령은 [합성 데이터](sample.json)에 기본값을 적용합니다.

**[예시 입력](example.json)으로 실행한 결과**

급증 기준을 3배로 높이면 거래량 배수는 `ratio=2.5`로 유지되고 판정만 `spike=false`로 바뀝니다.

```sh
python python/main.py
python python/main.py --input example.json
```

[MCP 클라이언트](../docs/mcp-clients.md)에 서버를 등록하면 `hana_volume_spike` 도구를 호출할 수 있습니다. 아래 질문은 기본 인수 `{}`에 해당합니다. [Rust 버전](rust/README.md)도 같은 도구 이름과 인수를 씁니다.

> 마지막 5분의 거래량이 직전 5분의 두 배 이상인가요? 두 구간의 거래량도 함께 표시해 주세요.

## 로컬 성능

100종목 × 390분 · 합성 데이터 1,991,922바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](bench/result.json) · [측정 방법](../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 191.884 | 38.00 | 92.213 | 60.360 | 113.712 | 13.7 | 42.12 | 18,842 |
| Rust | 91.262 | 37.12 | 2.114 | 62.126 | 95.979 | 14.6 | 37.66 | 18,842 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 1.03배, 최대 RSS는 0.89배였습니다.

로컬 벤치마크에는 외부 시세 조회 시간과 AI 모델의 응답 시간을 포함하지 않았습니다.

## 응답 검증

당일 1분봉 중 연속된 10개를 골라 직전 5분과 최근 5분의 거래량을 비교했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](live.example.json) · [전체 검증 결과](../docs/results.md#응답-검증)

## 공식 문서

[국내주식 분봉 조회](https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-minute)
