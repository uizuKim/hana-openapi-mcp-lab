# 12 · 미국 주식 분봉의 현지 영업일별 거래량 집계

한국 시각으로 자정을 넘긴 미국 주식 분봉을 어느 거래일에 합산할지 정합니다. 같은 현지 영업일에 속한 분봉은 한국 날짜가 달라도 함께 집계합니다.

**미국 주식 · 1분봉 · 현지 영업일과 한국 시각**

[Python 실행](python/README.md) · [Rust 실행](rust/README.md) · [입력 명세](contract.json) · [검사 사례](tests/cases.json) · [전체 모듈](../README.md)

## 계산 기준

API의 `local_trade_date`를 집계 기준으로 씁니다. 한국 날짜와 시각은 영업일별 첫 분봉과 마지막 분봉의 시각을 표시할 때 사용합니다. 시차를 고정해 현지 영업일을 역산하지 않습니다.

```text
B(d) = 현지 영업일이 d인 분봉의 집합
bars(d) = B(d)의 원소 수
volume(d) = Σ B(d)의 분봉 거래량
관측 범위 = min(한국 일시) ~ max(한국 일시)
```

### 합성 데이터로 검산하기

NVDA 분봉 세 개를 한국 시각으로 12월 22일 23시 59분부터 23일 00시 01분까지 관측했습니다. 모두 현지 영업일이 22일이므로 거래량 33주를 한데 합칩니다. 현지 영업일 23일에 거래된 13주는 따로 집계합니다.

### 결과 해석

조회 구간이 현지 영업일의 일부에 그칠 수 있습니다. 첫 분봉과 마지막 분봉 사이에 빠진 분봉이 있는지도 확인하세요. 일부 구간의 거래량을 일봉 거래량과 대조하면 차이가 날 수 있습니다.

## 입력과 출력

`data.bars[]`에 `local_trade_date`, `kst_date`, `kst_time`, `volume`을 넣습니다. 시각은 한국 시간대의 `HHMMSS`, 날짜는 `YYYYMMDD`입니다.

현지 영업일이 달라도 한국 날짜와 시각이 모두 같은 분봉이 중복되면 `invalid_time`으로 중단합니다. 음수 거래량은 `invalid_number`로 처리합니다. `AUTO`는 한국 날짜를 조회 기준일로 씁니다.

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `days[].local_trade_date` | string · YYYYMMDD | API가 지정한 현지 영업일 |
| `days[].bars` | integer · 개 | 해당 영업일의 관측 분봉 수 |
| `days[].volume` | integer · 주 | 관측한 분봉의 거래량 합계 |
| `days[].kst_first` | string · KST | 처음 관측한 한국 일시, YYYYMMDDHHMMSS |
| `days[].kst_last` | string · KST | 마지막으로 관측한 한국 일시, YYYYMMDDHHMMSS |

<details>
<summary>기본값으로 실행한 JSON 응답</summary>

~~~json
{
  "source": "sample",
  "symbol": "NVDA",
  "market_code": "DN",
  "days": [
    {
      "local_trade_date": "20261222",
      "bars": 3,
      "volume": 33,
      "kst_first": "20261222235900",
      "kst_last": "20261223000100"
    },
    {
      "local_trade_date": "20261223",
      "bars": 1,
      "volume": 13,
      "kst_first": "20261223235900",
      "kst_last": "20261223235900"
    }
  ]
}
~~~

</details>

## CLI와 MCP 실행

모듈 폴더에서 실행하세요. 첫 명령은 [합성 데이터](sample.json)에 기본값을 적용합니다.

**[예시 입력](example.json)으로 실행한 결과**

한국 시각으로 자정 전후에 걸친 분봉 두 개를 재생합니다. 현지 영업일 20261222에 분봉 2개가 함께 잡혀 거래량은 21주입니다.

```sh
python python/main.py
python python/main.py --input example.json
```

[MCP 클라이언트](../docs/mcp-clients.md)에 서버를 등록하면 `hana_us_trade_day` 도구를 호출할 수 있습니다. 아래 질문은 기본 인수 `{}`에 해당합니다. [Rust 버전](rust/README.md)도 같은 도구 이름과 인수를 씁니다.

> 한국 시각으로 자정을 넘긴 분봉을 미국 현지 영업일별로 묶고 거래량을 합산해 주세요.

## 로컬 성능

분봉 100,000건 · 합성 데이터 8,790,019바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](bench/result.json) · [측정 방법](../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 583.797 | 83.88 | 58.996 | 400.532 | 506.233 | 2.4 | 94.48 | 29,617 |
| Rust | 268.948 | 99.50 | 1.615 | 196.455 | 230.236 | 5.0 | 115.82 | 29,617 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.49배, 최대 RSS는 1.23배였습니다.

로컬 벤치마크에는 외부 시세 조회 시간과 AI 모델의 응답 시간을 포함하지 않았습니다.

## 응답 검증

조회한 미국 주식 분봉은 모두 같은 현지 영업일에 속했습니다. 해당 영업일 기준으로 거래량을 합산했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](live.example.json) · [전체 검증 결과](../docs/results.md#응답-검증)

## 공식 문서

[해외주식 분봉 조회](https://developers.hanaw.com/apis/overseas-stock/quotes/get-candle-minute)
