# 14 · 코스피200 옵션의 등가격 주변 콜·풋 비교

등가격(ATM) 주변에서 같은 행사가의 콜과 풋을 짝지어 내재변동성(IV)과 미결제약정(OI)을 비교합니다.

**코스피200 옵션·위클리 옵션 · 동일 상품과 월물 순번**

[Python 실행](python/README.md) · [Rust 실행](rust/README.md) · [입력 명세](contract.json) · [검사 사례](tests/cases.json) · [전체 모듈](../README.md)

## 계산 기준

콜과 풋의 행사가를 합쳐 오름차순으로 정렬합니다. `atm_code=ATM`인 행사가를 중심으로 위아래 각각 `radius`개까지 고릅니다. `month`는 최근월부터 세는 월물 순번입니다.

```text
K = 정렬한 콜·풋 행사가의 합집합
i = K에서 ATM의 위치
선택 범위 = K의 i − radius부터 i + radius까지
최대 행 수 = 2 × radius + 1
```

### 합성 데이터로 검산하기

등가격이 500포인트일 때 `radius=2`로 지정하면 490, 495, 500, 505, 510포인트가 비교 대상입니다. 500포인트 콜과 풋은 모두 IV가 13.0이고 OI는 각각 252계약입니다. 510포인트는 풋 자료가 없어 `put=null`로 표시합니다.

### 결과 해석

공식 필드 설명에 IV 단위가 명시돼 있지 않아 응답의 원래 척도를 유지합니다. 결측값을 0으로 채우면 행사가별 비교가 왜곡됩니다. 콜과 풋의 조회 시각이 다를 수 있고 OI만으로는 투자자별 포지션을 추정할 수 없습니다.

## 입력과 출력

`data.CALL[]`과 `data.PUT[]`에서 `atm_code=FUTURES` 행을 뺍니다. `strike_price`를 0.01포인트 단위의 정수로 변환해 짝을 맞추고 `implied_volatility`와 `open_interest_quantity`를 읽습니다.

등가격 행사가가 없거나 둘 이상이면 `incomplete_session`을 반환합니다. 콜 또는 풋 한쪽에서 같은 행사가가 중복되면 `invalid_data`로 처리합니다. 위클리 옵션은 상품별로 조회 가능한 월물 순번을 확인하세요.

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `month` | integer · 순번 | 최근월을 1로 시작하는 `contract_month_index` |
| `atm` | number · 포인트 | API가 등가격으로 표시한 행사가 |
| `pairs[].strike` | number · 포인트 | 비교 대상 행사가 |
| `pairs[].call` | object 또는 null | 콜의 `symbol`, `iv`, `oi`. 풋은 `put`에 같은 구조로 기록 |
| `pairs[].call.iv` | number · API 수치 | 콜 내재변동성. 별도 단위 변환 없음 |
| `pairs[].call.oi` | integer · 계약 | 콜 미결제약정 수량 |

<details>
<summary>기본값으로 실행한 JSON 응답</summary>

~~~json
{
  "source": "sample",
  "exchange": "KOSPI200_OPTION",
  "month": 1,
  "atm": 500.0,
  "pairs": [
    {
      "strike": 490.0,
      "call": {
        "symbol": "CALL0",
        "iv": 12.0,
        "oi": 250
      },
      "put": {
        "symbol": "PUT0",
        "iv": 12.0,
        "oi": 250
      }
    },
    {
      "strike": 495.0,
      "call": {
        "symbol": "CALL1",
        "iv": 12.5,
        "oi": 251
      },
      "put": {
        "symbol": "PUT1",
        "iv": 12.5,
        "oi": 251
      }
    },
    {
      "strike": 500.0,
      "call": {
        "symbol": "CALL2",
        "iv": 13.0,
        "oi": 252
      },
      "put": {
        "symbol": "PUT2",
        "iv": 13.0,
        "oi": 252
      }
    },
    {
      "strike": 505.0,
      "call": {
        "symbol": "CALL3",
        "iv": 13.5,
        "oi": 253
      },
      "put": {
        "symbol": "PUT3",
        "iv": 13.5,
        "oi": 253
      }
    },
    {
      "strike": 510.0,
      "call": {
        "symbol": "CALL4",
        "iv": 14.0,
        "oi": 254
      },
      "put": null
    }
  ]
}
~~~

</details>

## CLI와 MCP 실행

모듈 폴더에서 실행하세요. 첫 명령은 [합성 데이터](sample.json)에 기본값을 적용합니다.

**[예시 입력](example.json)으로 실행한 결과**

비교 범위를 등가격으로 좁히면 500포인트 콜·풋 한 쌍만 남습니다.

```sh
python python/main.py
python python/main.py --input example.json
```

[MCP 클라이언트](../docs/mcp-clients.md)에 서버를 등록하면 `hana_option_pairs` 도구를 호출할 수 있습니다. 아래 질문은 기본 인수 `{}`에 해당합니다. [Rust 버전](rust/README.md)도 같은 도구 이름과 인수를 씁니다.

> 최근월 등가격 위아래 두 행사가까지 콜과 풋을 비교하고 어느 쪽의 자료가 빠졌는지 표시해 주세요.

## 로컬 성능

콜 5,000행과 풋 5,000행 · 합성 데이터 1,210,593바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](bench/result.json) · [측정 방법](../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 163.088 | 29.33 | 72.752 | 62.774 | 78.725 | 16.6 | 31.91 | 631 |
| Rust | 57.488 | 23.21 | 2.053 | 38.141 | 53.542 | 26.7 | 25.59 | 631 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.61배, 최대 RSS는 0.80배였습니다.

로컬 벤치마크에는 외부 시세 조회 시간과 AI 모델의 응답 시간을 포함하지 않았습니다.

## 응답 검증

등가격을 포함한 5개 행사가에서 콜과 풋을 대조했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](live.example.json) · [전체 검증 결과](../docs/results.md#응답-검증)

## 공식 문서

[국내옵션 월물별 종목 시세 조회](https://developers.hanaw.com/apis/domestic-derivatives/quotes/get-option-chain)
