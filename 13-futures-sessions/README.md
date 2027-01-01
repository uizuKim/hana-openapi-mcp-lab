# 13 · 코스피200 선물 주간·야간 거래량과 미결제약정 증감

같은 월물의 선물을 주간과 야간으로 나눠 거래량과 미결제약정 증감을 비교합니다.

**코스피200 선물 · 동일 월물 · 주간·야간 1분봉**

[Python 실행](python/README.md) · [Rust 실행](rust/README.md) · [입력 명세](contract.json) · [검사 사례](tests/cases.json) · [전체 모듈](../README.md)

## 계산 기준

각 구간의 거래량은 분봉 거래량을 더해 구합니다. 미결제약정(OI)은 시점별 잔량이므로 마지막 값에서 첫 값을 뺍니다. 기본 설정인 `separate`에서는 응답 날짜와 오전 6시를 경계로 야간 분봉을 나눕니다.

```text
거래량 = Σ 분봉 거래량
ΔOI = 마지막 관측 OI − 첫 관측 OI
관측 시각이 하나이면 ΔOI = null
```

### 합성 데이터로 검산하기

주간 거래량은 500계약이고 미결제약정은 501계약에서 510계약으로 9계약 늘었습니다. 기본 설정에서는 23시 59분 봉과 다음 날 00시 00분 봉이 다른 구간에 속합니다. `calendar`로 두 봉을 이으면 야간 거래량은 30 + 25 = 55계약, ΔOI는 485 − 490 = −5계약입니다.

### 결과 해석

첫 분봉의 미결제약정은 개장 직전 잔량과 다를 수 있습니다. 미결제약정 증감만으로 매매 주체나 포지션 방향을 판정할 수 없습니다. 월물이 바뀌면 서로 다른 계약의 잔량을 이어 붙이지 마세요.

## 입력과 출력

`data.day[]`와 `data.night[]`를 분리합니다. 각 봉의 `date`, `time`, `volume`, `open_interest_quantity`를 읽습니다. `symbol`은 조회 시점에 거래 가능한 월물의 단축코드로 지정합니다.

`calendar`는 야간 00시부터 06시 정각까지의 분봉을 달력상 전날에 배정합니다. 휴장일을 따로 계산하지 않으므로 응답 날짜가 한국 달력 기준임을 확인한 경우에만 사용하세요. 같은 세션에서 시각이 중복되면 `invalid_time`을 반환합니다.

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `day[]` | object | 주간 관측 구간. 야간도 `night[]`에 같은 형식으로 반환 |
| `night[].session_key` | string | 기본값은 날짜에 `-am` 또는 `-pm`을 붙인 구간 키 |
| `day[].first` | string · 일시 | 첫 관측 일시. 마지막 일시는 `last` |
| `day[].volume` | integer · 계약 | 해당 구간의 거래량 합계 |
| `day[].opening_oi` | integer · 계약 | 첫 관측 시점의 미결제약정 |
| `day[].oi_delta` | integer 또는 null · 계약 | 구간의 미결제약정 증감. 관측치가 하나면 `null` |

<details>
<summary>기본값으로 실행한 JSON 응답</summary>

~~~json
{
  "source": "sample",
  "symbol": "A0173000",
  "date_mode": "separate",
  "day": [
    {
      "session_key": "20261224",
      "first": "20261224090000",
      "volume": 500,
      "opening_oi": 501,
      "last": "20261224090100",
      "oi_delta": 9
    }
  ],
  "night": [
    {
      "session_key": "20261223-pm",
      "first": "20261223235900",
      "volume": 30,
      "opening_oi": 490,
      "last": "20261223235900",
      "oi_delta": null
    },
    {
      "session_key": "20261224-am",
      "first": "20261224000000",
      "volume": 25,
      "opening_oi": 485,
      "last": "20261224000000",
      "oi_delta": null
    }
  ]
}
~~~

</details>

## CLI와 MCP 실행

모듈 폴더에서 실행하세요. 첫 명령은 [합성 데이터](sample.json)에 기본값을 적용합니다.

**[예시 입력](example.json)으로 실행한 결과**

한국 달력 날짜를 기준으로 자정 전후의 야간 분봉을 이으면 거래량은 55계약이고 미결제약정 증감은 `oi_delta=-5`입니다.

```sh
python python/main.py
python python/main.py --input example.json
```

[MCP 클라이언트](../docs/mcp-clients.md)에 서버를 등록하면 `hana_futures_sessions` 도구를 호출할 수 있습니다. 아래 질문은 기본 인수 `{}`에 해당합니다. [Rust 버전](rust/README.md)도 같은 도구 이름과 인수를 씁니다.

> 주간과 야간의 거래량과 미결제약정 증감은 각각 몇 계약인가요? 관측치가 한 개뿐인 구간은 따로 표시해 주세요.

## 로컬 성능

주간·야간 각 50,000건 · 합성 데이터 8,200,028바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](bench/result.json) · [측정 방법](../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 483.883 | 79.12 | 51.833 | 391.078 | 568.366 | 2.3 | 89.90 | 41,661 |
| Rust | 253.476 | 98.88 | 1.585 | 211.952 | 277.363 | 4.4 | 101.28 | 41,661 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.54배, 최대 RSS는 1.13배였습니다.

로컬 벤치마크에는 외부 시세 조회 시간과 AI 모델의 응답 시간을 포함하지 않았습니다.

## 응답 검증

주간과 야간 1분봉을 각각 120개씩 조회해 세션별 거래량과 미결제약정 증감을 계산했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](live.example.json) · [전체 검증 결과](../docs/results.md#응답-검증)

## 공식 문서

[국내선물옵션 분봉 조회](https://developers.hanaw.com/apis/domestic-derivatives/quotes/get-candle-minute) · [주문 정책](https://developers.hanaw.com/guides/order-policy)
