# 08 · ETF의 순자산가치 대비 할증 구간과 최대 괴리율

ETF가 순자산가치(NAV)보다 얼마나 비싸게 거래됐는지 확인합니다. 괴리율이 설정한 할증 기준에 도달한 구간과 구간별 최고치를 찾습니다.

**국내 ETF · 당일 시간대별 순자산가치와 괴리율**

[Python 실행](python/README.md) · [Rust 실행](rust/README.md) · [입력 명세](contract.json) · [검사 사례](tests/cases.json) · [전체 모듈](../README.md)

## 계산 기준

API가 반환한 `premium_discount_rate`를 할증 기준과 직접 비교합니다. 기준을 충족한 관측치를 시간순으로 묶습니다. 괴리율이 기준을 밑돌거나 관측 간격이 허용 범위를 넘으면 구간을 나눕니다.

```text
구간 편입 = premium_discount_rate ≥ threshold
peak = 구간 내 max(premium_discount_rate)
단위 예시  0.5 = 0.5%
```

### 합성 데이터로 검산하기

기본 할증 기준은 0.5%입니다. 첫 구간에서 괴리율이 가장 높았던 시각은 09시 01분으로 할증률은 0.78%였습니다. 괴리율 −0.80%는 할인 거래이므로 절댓값이 커도 제외합니다.

### 결과 해석

관측 간격이 길면 그 사이에도 할증 거래가 이어졌는지 알기 어렵습니다. 괴리율에는 호가 잔량이나 실제 거래비용이 반영되지 않습니다.

## 입력과 출력

`data[종목코드][]`의 `time`과 `premium_discount_rate`를 사용합니다. NAV와 시장가격으로 원문 수치를 재계산하지 않습니다.

`888888`과 `999999`는 `ignored_times`에 집계합니다. 그 밖의 잘못된 시각이나 중복 시각은 `invalid_time`으로 처리합니다. 할증 기준에 도달한 시점이 없으면 `intervals`는 빈 배열입니다.

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `rows[].count` | integer · 건 | 시각이 유효한 관측 수 |
| `rows[].ignored_times` | integer · 행 | 시각으로 읽을 수 없어 제외한 행 수 |
| `rows[].intervals[].start` | string · KST | 구간 첫 관측 시각. 마지막은 `end` |
| `rows[].intervals[].peak` | number · % | 해당 구간의 최대 할증률 |
| `rows[].intervals[].peak_time` | string · KST | 최대 할증률이 처음 나타난 시각 |

<details>
<summary>기본값으로 실행한 JSON 응답</summary>

~~~json
{
  "source": "sample",
  "rows": [
    {
      "code": "069500",
      "count": 5,
      "ignored_times": 0,
      "intervals": [
        {
          "start": "090000",
          "observations": 2,
          "peak": 0.78,
          "peak_time": "090100",
          "end": "090100"
        },
        {
          "start": "090300",
          "observations": 1,
          "peak": 1.0,
          "peak_time": "090300",
          "end": "090300"
        },
        {
          "start": "090500",
          "observations": 1,
          "peak": 0.6,
          "peak_time": "090500",
          "end": "090500"
        }
      ]
    }
  ]
}
~~~

</details>

## CLI와 MCP 실행

모듈 폴더에서 실행하세요. 첫 명령은 [합성 데이터](sample.json)에 기본값을 적용합니다.

**[예시 입력](example.json)으로 실행한 결과**

할증 기준을 0.7%로 높이면 첫 구간에는 09시 01분 관측치 한 건만 남습니다. 이때 최대 할증률은 0.78%입니다.

```sh
python python/main.py
python python/main.py --input example.json
```

[MCP 클라이언트](../docs/mcp-clients.md)에 서버를 등록하면 `hana_etf_premium` 도구를 호출할 수 있습니다. 아래 질문은 기본 인수 `{}`에 해당합니다. [Rust 버전](rust/README.md)도 같은 도구 이름과 인수를 씁니다.

> ETF가 순자산가치보다 0.5% 이상 비싸게 거래된 구간과 최대 괴리율을 알려 주세요.

## 로컬 성능

50개 ETF × 390시점 · 합성 데이터 1,693,160바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](bench/result.json) · [측정 방법](../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 294.056 | 33.91 | 128.408 | 180.761 | 317.168 | 5.0 | 39.56 | 331,028 |
| Rust | 123.964 | 27.20 | 2.143 | 100.472 | 159.844 | 9.2 | 30.17 | 331,028 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.56배, 최대 RSS는 0.76배였습니다.

로컬 벤치마크에는 외부 시세 조회 시간과 AI 모델의 응답 시간을 포함하지 않았습니다.

## 응답 검증

60행 중 시각을 해석할 수 없는 1행을 제외했습니다. 나머지 59행에서는 괴리율이 할증 기준에 도달하지 않았습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](live.example.json) · [전체 검증 결과](../docs/results.md#응답-검증)

## 공식 문서

[국내 ETF NAV 추이 조회 (시간대별)](https://developers.hanaw.com/apis/domestic-stock/etf-etn-elw/get-etf-nav-intraday)
