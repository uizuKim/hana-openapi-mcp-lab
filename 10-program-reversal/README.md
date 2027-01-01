# 10 · 프로그램매매가 누적 순매도에 진입한 시점

종목별 프로그램매매가 장중 누적 순매수에서 누적 순매도로 돌아선 시각을 찾습니다. 전환 직전과 직후의 순매수 대금도 함께 표시합니다.

**국내주식 · 장중 프로그램매매 · 종목별 누적 순매수 대금**

[Python 실행](python/README.md) · [Rust 실행](rust/README.md) · [입력 명세](contract.json) · [검사 사례](tests/cases.json) · [전체 모듈](../README.md)

## 계산 기준

누적 순매수 대금을 시각순으로 정렬한 뒤 0원인 관측치는 건너뜁니다. 직전 유효 값이 양수이고 현재 값이 음수일 때만 전환으로 셉니다. 이미 누적한 대금이므로 다시 합산하지 않습니다.

```text
Aₜ = total_net_buy_amountₜ
전환 조건 = 직전 유효 A > 0 AND 현재 A < 0
표시 건수 = min(전체 전환 수, limit)
```

### 합성 데이터로 검산하기

09시 00분에 +100원이던 누적 순매수 대금이 09시 02분에는 −20원으로 바뀌었습니다. 09시 04분 +50원에서 09시 05분 −35원으로 한 차례 더 순매도로 돌아섰습니다. `limit=1`로 첫 전환만 표시해도 전체 전환 횟수 `count`는 2입니다.

### 결과 해석

전환 시각은 조회한 시계열에서 부호가 바뀐 것을 처음 확인한 시각입니다. 실제 체결 순서나 정확한 전환 순간은 알 수 없습니다. 조회 범위보다 앞서 발생한 전환도 집계에서 빠집니다.

## 입력과 출력

`data[종목코드][]`의 `time`과 `total_net_buy_amount`를 읽습니다. `row_limit`은 서버에서 가져올 행 수이고 `limit`은 결과에 표시할 전환 수입니다.

`same_second=skip`이면 같은 초에 속한 중복 행을 모두 제외하고 직전 부호도 초기화합니다. 제외 구간을 건너뛰어 전환을 판정하지 않습니다. `reject`를 지정하면 중복 시각을 발견하는 즉시 `invalid_time`을 반환합니다.

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `rows[].count` | integer · 회 | 관측 범위의 전체 전환 수 |
| `rows[].events[].time` | string · KST | 음수로 바뀐 첫 관측 시각. 직전 시각은 `previous_time` |
| `rows[].events[].before_krw` | integer · 원 | 전환 직전 누적값. 전환 후는 `after_krw` |
| `rows[].usable_seconds` | integer · 개 | 한 건만 관측된 시각 수 |
| `rows[].ambiguous_seconds` | integer · 개 | 여러 행이 겹친 초의 수 |
| `rows[].skipped_rows` | integer · 행 | 시각 중복으로 제외한 전체 행 수 |

<details>
<summary>기본값으로 실행한 JSON 응답</summary>

~~~json
{
  "source": "sample",
  "rows": [
    {
      "symbol": "005930",
      "count": 2,
      "events": [
        {
          "previous_time": "090000",
          "before_krw": 100,
          "time": "090200",
          "after_krw": -20
        },
        {
          "previous_time": "090400",
          "before_krw": 50,
          "time": "090500",
          "after_krw": -35
        }
      ],
      "usable_seconds": 6,
      "ambiguous_seconds": 0,
      "skipped_rows": 0
    }
  ]
}
~~~

</details>

## CLI와 MCP 실행

모듈 폴더에서 실행하세요. 첫 명령은 [합성 데이터](sample.json)에 기본값을 적용합니다.

**[예시 입력](example.json)으로 실행한 결과**

표시 건수를 한 건으로 제한하면 `events`에는 첫 전환만 남습니다. 전체 전환 횟수는 `count=2`로 유지됩니다.

```sh
python python/main.py
python python/main.py --input example.json
```

[MCP 클라이언트](../docs/mcp-clients.md)에 서버를 등록하면 `hana_program_reversal` 도구를 호출할 수 있습니다. 아래 질문은 기본 인수 `{}`에 해당합니다. [Rust 버전](rust/README.md)도 같은 도구 이름과 인수를 씁니다.

> 프로그램 누적 순매수 대금이 양수에서 음수로 바뀐 시각과 전후 금액은 얼마인가요?

## 로컬 성능

100종목 × 1,000시점 · 합성 데이터 4,740,110바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](bench/result.json) · [측정 방법](../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 434.016 | 59.88 | 77.499 | 269.361 | 476.041 | 3.5 | 65.02 | 48,628 |
| Rust | 233.439 | 83.38 | 2.209 | 125.641 | 206.798 | 7.6 | 88.34 | 48,628 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.47배, 최대 RSS는 1.36배였습니다.

로컬 벤치마크에는 외부 시세 조회 시간과 AI 모델의 응답 시간을 포함하지 않았습니다.

## 응답 검증

60행 중 동일한 초에 여러 건이 기록된 36행을 제외했습니다. 순서를 확인할 수 있는 24개 시각에서는 누적 순매도 전환이 없었습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](live.example.json) · [전체 검증 결과](../docs/results.md#응답-검증)

## 공식 문서

[국내주식 프로그램매매 시간대별 조회](https://developers.hanaw.com/apis/domestic-stock/quotes/get-program-trade-intraday)
