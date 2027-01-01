# 07 · 지수는 올랐지만 하락 종목이 더 많았던 구간

업종지수가 올라도 구성 종목 중에는 내린 종목이 더 많을 수 있습니다. 이런 구간을 찾아 상승·하락 종목 수의 격차가 가장 컸던 시각을 짚습니다.

**국내 업종지수 · 정규장 시간대별 등락 종목 수**

[Python 실행](python/README.md) · [Rust 실행](rust/README.md) · [입력 명세](contract.json) · [검사 사례](tests/cases.json) · [전체 모듈](../README.md)

## 계산 기준

지수 등락 방향이 `RISE` 또는 `UPPER_LIMIT`일 때 하락 종목 수가 상승 종목 수보다 많아야 합니다. 조건을 연이어 충족한 두 관측치의 시차가 `max_gap` 이내면 같은 구간으로 묶습니다.

```text
Bₜ = declining_countₜ − advancing_countₜ
구간 편입 = 지수 상승 AND Bₜ > 0
peak = 구간 내 max(Bₜ)
```

### 합성 데이터로 검산하기

09시 01분에는 상승 100종목, 하락 103종목으로 하락 종목이 3종목 더 많았습니다. 첫 구간에서 격차가 가장 컸던 시각입니다. 09시 03분의 격차 5종목은 다음 구간에 속합니다.

### 결과 해석

종목 수만으로는 개별 종목의 수익률이나 시가총액에 따른 지수 기여도를 알 수 없습니다. 상한가·하한가 종목 수는 별도 항목으로 표시하며 격차를 계산할 때 다시 더하지 않습니다.

## 입력과 출력

`data[업종코드][]`의 `time`, `change_direction`, `advancing_count`, `declining_count`를 읽습니다. 서버에서는 `time_type=REGULAR`로 한 업종을 조회합니다.

`888888`과 `999999`는 시각으로 해석하지 않고 `ignored_times`에 집계합니다. 두 값에 특정 시장 상태를 임의로 부여하지 않습니다. 그 밖의 잘못된 시각이나 중복 시각은 `invalid_time`으로 처리합니다.

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `rows[].count` | integer · 건 | 유효한 시각의 관측 수 |
| `rows[].ignored_times` | integer · 행 | 시각으로 해석하지 않은 행 수 |
| `rows[].intervals[].start` | string · KST | 구간 첫 관측 시각. 마지막은 `end` |
| `rows[].intervals[].peak` | integer · 종목 | 구간 내 하락 종목 수와 상승 종목 수의 최대 차이 |
| `rows[].intervals[].peak_time` | string · KST | 최대 차이가 처음 나타난 시각 |
| `rows[].intervals[].observations` | integer · 건 | 해당 구간에 포함한 관측 수 |

<details>
<summary>기본값으로 실행한 JSON 응답</summary>

~~~json
{
  "source": "sample",
  "rows": [
    {
      "code": "001",
      "count": 5,
      "ignored_times": 0,
      "intervals": [
        {
          "start": "090000",
          "observations": 2,
          "peak": 3,
          "peak_time": "090100",
          "end": "090100",
          "advancing_count": 100,
          "declining_count": 103,
          "upper_limit_count": 1,
          "lower_limit_count": 0
        },
        {
          "start": "090300",
          "observations": 1,
          "peak": 5,
          "peak_time": "090300",
          "end": "090300",
          "advancing_count": 100,
          "declining_count": 105,
          "upper_limit_count": 1,
          "lower_limit_count": 0
        },
        {
          "start": "090500",
          "observations": 1,
          "peak": 6,
          "peak_time": "090500",
          "end": "090500",
          "advancing_count": 100,
          "declining_count": 106,
          "upper_limit_count": 1,
          "lower_limit_count": 0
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

관측 간격을 120초까지 허용하면 09시 03분과 05분의 관측치가 한 구간으로 묶입니다.

```sh
python python/main.py
python python/main.py --input example.json
```

[MCP 클라이언트](../docs/mcp-clients.md)에 서버를 등록하면 `hana_index_breadth` 도구를 호출할 수 있습니다. 아래 질문은 기본 인수 `{}`에 해당합니다. [Rust 버전](rust/README.md)도 같은 도구 이름과 인수를 씁니다.

> 지수가 올랐는데도 하락 종목이 더 많았던 구간은 언제인가요? 격차가 가장 컸던 시각도 알려 주세요.

## 로컬 성능

30개 지수 × 390시점 · 합성 데이터 1,638,340바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](bench/result.json) · [측정 방법](../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 313.132 | 31.53 | 82.891 | 170.964 | 300.172 | 5.1 | 36.65 | 402,418 |
| Rust | 116.471 | 19.39 | 2.064 | 86.332 | 180.608 | 10.0 | 22.39 | 402,418 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.50배, 최대 RSS는 0.61배였습니다.

로컬 벤치마크에는 외부 시세 조회 시간과 AI 모델의 응답 시간을 포함하지 않았습니다.

## 응답 검증

60행 가운데 시각을 해석할 수 없는 2행을 제외했습니다. 나머지 58행에서는 지수가 오르는 동안 하락 종목 수가 상승 종목 수를 웃돈 구간이 없었습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](live.example.json) · [전체 검증 결과](../docs/results.md#응답-검증)

## 공식 문서

[국내 업종지수 시간대별 등락종목수 조회](https://developers.hanaw.com/apis/domestic-market/indices/get-index-advance-decline)
