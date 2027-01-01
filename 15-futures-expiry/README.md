# 15 · CME 선물 월물별 최종거래일과 틱 가치

CME 선물의 월물별 최종거래일과 한국 시각 기준 거래시간, 한 틱의 금액을 비교합니다.

**CME 선물 · 시세용 표준종목코드별 거래조건**

[Python 실행](python/README.md) · [Rust 실행](rust/README.md) · [입력 명세](contract.json) · [검사 사례](tests/cases.json) · [전체 모듈](../README.md)

## 계산 기준

CME 목록에서 상품 코드 접두어가 일치하는 시세용 표준종목코드를 중복 없이 추립니다. 목록 순서대로 `limit`개를 먼저 고릅니다. 이 중 거래조건을 확인한 월물만 최종거래일과 표준종목코드 순으로 정렬합니다.

```text
후보 = 접두어가 일치하는 고유 시세 코드 중 앞쪽 limit개
overnight = 한국 종료 시각 < 한국 시작 시각
omitted = max(0, 일치한 고유 코드 수 − limit)
```

### 합성 데이터로 검산하기

ESH7의 최종거래일은 2027년 3월 19일입니다. 한국 시각으로 08시부터 다음 날 07시까지 거래하며 틱 가치는 12.50달러입니다. ESM7의 최종거래일은 6월 18일입니다. 거래조건을 확인하지 못한 ESU7은 `missing`에 표시합니다.

### 결과 해석

조회 건수를 먼저 제한하면 만기가 가장 가까운 월물이 빠질 수 있습니다. 최종거래일과 증권사의 거래 제한 시각도 다를 수 있습니다. 틱 가치를 비교할 때는 통화와 계약 수를 함께 확인하세요.

## 입력과 출력

`data.symbols[].standard_symbol`을 키로 `data.contracts[코드]`를 조회합니다. 거래시간은 `start_time_2`와 `end_time_2`를 쓰며 잔존일 수는 `remaining_days`를 그대로 읽습니다.

`prefix=*`로 지정하면 전체 목록을 대상으로 삼습니다. `missing`에는 조회했지만 거래조건을 받지 못한 코드를 담고 `omitted`에는 한도를 넘어 조회하지 않은 후보 수를 기록합니다. 시세용 코드로 주문용 코드를 추정하지 않습니다.

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `contracts[].standard_symbol` | string | 시세 조회용 표준종목코드 |
| `contracts[].last_trading_date` | string · YYYYMMDD | 월물의 최종거래일 |
| `contracts[].days_left` | integer · 일 | 서버가 제공한 잔존일 수 |
| `contracts[].start_kst` | string · HHMMSS | 한국 거래 시작 시각. 종료 시각은 `end_kst` |
| `contracts[].overnight` | boolean | 종료 시각이 시작 시각보다 이른 경우 참 |
| `contracts[].tick_value` | string · 표시 통화 | `currency` 기준 틱 가치. 원문의 소수 자릿수를 유지 |
| `missing[]` | string | 거래조건을 확보하지 못한 코드 |
| `omitted` | integer · 개 | 조회 한도 때문에 선택하지 않은 후보 수 |

<details>
<summary>기본값으로 실행한 JSON 응답</summary>

~~~json
{
  "source": "sample",
  "contracts": [
    {
      "standard_symbol": "ESH7",
      "last_trading_date": "20270319",
      "start_kst": "080000",
      "end_kst": "070000",
      "overnight": true,
      "tick_value": "12.50",
      "currency": "USD",
      "days_left": 85
    },
    {
      "standard_symbol": "ESM7",
      "last_trading_date": "20270618",
      "start_kst": "080000",
      "end_kst": "070000",
      "overnight": true,
      "tick_value": "12.50",
      "currency": "USD",
      "days_left": 176
    }
  ],
  "missing": [
    "ESU7"
  ],
  "omitted": 0
}
~~~

</details>

## CLI와 MCP 실행

모듈 폴더에서 실행하세요. 첫 명령은 [합성 데이터](sample.json)에 기본값을 적용합니다.

**[예시 입력](example.json)으로 실행한 결과**

ES로 시작하는 목록의 첫 월물인 ESM7만 조회합니다. 만기가 더 가까운 ESH7은 목록에서 두 번째이므로 빠집니다. `contracts`는 1건, `omitted`는 2건입니다.

```sh
python python/main.py
python python/main.py --input example.json
```

[MCP 클라이언트](../docs/mcp-clients.md)에 서버를 등록하면 `hana_futures_expiry` 도구를 호출할 수 있습니다. 아래 질문은 기본 인수 `{}`에 해당합니다. [Rust 버전](rust/README.md)도 같은 도구 이름과 인수를 씁니다.

> CME 선물 후보를 최종거래일 순서로 정렬하고 한국 거래시간과 통화별 틱 가치를 보여 주세요.

## 로컬 성능

월물 후보 1,000개 · 합성 데이터 195,047바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](bench/result.json) · [측정 방법](../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 61.625 | 21.12 | 55.542 | 2.134 | 3.501 | 423.1 | 21.38 | 3,460 |
| Rust | 5.272 | 4.62 | 1.552 | 2.175 | 3.451 | 392.5 | 5.01 | 3,460 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 1.02배, 최대 RSS는 0.23배였습니다.

로컬 벤치마크에는 외부 시세 조회 시간과 AI 모델의 응답 시간을 포함하지 않았습니다.

## 응답 검증

시세용 표준종목코드로 두 계약을 조회해 각 월물의 최종거래일과 틱 가치를 확인했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](live.example.json) · [전체 검증 결과](../docs/results.md#응답-검증)

## 공식 문서

[해외선물옵션 거래소별 종목 조회](https://developers.hanaw.com/apis/overseas-derivatives/products/get-symbol-by-exchange) · [해외선물옵션 거래조건 조회](https://developers.hanaw.com/apis/overseas-derivatives/products/get-contract)
