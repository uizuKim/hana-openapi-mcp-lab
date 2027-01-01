# 09 · 신용융자 잔고와 대차 잔고의 증감 방향 비교

신용융자 잔고가 늘 때 대차 잔고는 줄었는지, 반대의 경우도 있었는지 확인합니다. 결제일과 집계일을 맞춰 비교하거나 두 잔고의 최신 자료를 각각 쓸 수 있습니다.

**국내주식 · 신용 결제일과 대차 집계일 · 두 시계열**

[Python 실행](python/README.md) · [Rust 실행](rust/README.md) · [입력 명세](contract.json) · [검사 사례](tests/cases.json) · [전체 모듈](../README.md)

## 계산 기준

`separate`는 신용융자와 대차 잔고에서 최근 N개 관측값을 각각 고릅니다. `common`은 신용 결제일과 대차 집계일이 겹치는 날짜 중 최근 N개를 씁니다. 증감량은 각 기간의 기말 잔고에서 기초 잔고를 뺀 값입니다.

```text
ΔC = 마지막 신용융자 잔고 − 첫 신용융자 잔고
ΔL = 마지막 대차 잔고 − 첫 대차 잔고
opposite = ΔC × ΔL < 0
```

### 합성 데이터로 검산하기

기본 설정에서 신용융자 잔고는 12월 22일부터 24일까지 200주 늘었고 대차 잔고는 12월 21일부터 23일까지 150주 줄었습니다. `opposite=true`여도 비교 기간은 서로 다릅니다. 공통 날짜 2개로 맞추면 22일에서 23일 사이 증감량은 각각 +20주, −50주입니다.

### 결과 해석

대차 잔고로 공매도 체결 수량을 추정할 수 없습니다. 날짜가 같아도 신용 결제와 대차 집계는 기준이 다릅니다. 어느 한쪽의 잔고 증감이 0이면 증감 방향이 엇갈린 것으로 보지 않습니다.

## 입력과 출력

`data[종목코드].credit[]`의 `settlement_date`와 `margin_loan_balance_quantity`, `lending[]`의 `date`와 `balance_quantity`를 사용합니다.

서버 조회에서 `common`을 선택하면 오늘부터 365일 전까지의 대차 자료를 요청합니다. 두 자료에서 각각 최대 200행을 읽고 같은 날짜를 중복 집계하지 않습니다. 공통 날짜가 N개보다 적으면 `short_history`를 반환합니다.

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `rows[].date_mode` | string | 적용한 날짜 선택 방식 |
| `rows[].credit.start` | string · 결제일 | 신용 관측 시작일. 종료일은 `credit.end` |
| `rows[].lending.start` | string · 집계일 | 대차 관측 시작일. 종료일은 `lending.end` |
| `rows[].credit.delta_shares` | integer · 주 | 신용융자 잔고 변화량 |
| `rows[].lending.delta_shares` | integer · 주 | 대차 잔고 변화량 |
| `rows[].opposite` | boolean | 두 변화량의 부호가 서로 반대인지 표시 |

<details>
<summary>기본값으로 실행한 JSON 응답</summary>

~~~json
{
  "source": "sample",
  "rows": [
    {
      "symbol": "005930",
      "date_mode": "separate",
      "credit": {
        "start": "20261222",
        "end": "20261224",
        "delta_shares": 200
      },
      "lending": {
        "start": "20261221",
        "end": "20261223",
        "delta_shares": -150
      },
      "opposite": true
    }
  ],
  "excluded": []
}
~~~

</details>

## CLI와 MCP 실행

모듈 폴더에서 실행하세요. 첫 명령은 [합성 데이터](sample.json)에 기본값을 적용합니다.

**[예시 입력](example.json)으로 실행한 결과**

두 자료에서 최근 관측값을 두 개씩 고르면 신용융자 잔고는 180주 늘고 대차 잔고는 50주 줄어듭니다.

```sh
python python/main.py
python python/main.py --input example.json
```

[MCP 클라이언트](../docs/mcp-clients.md)에 서버를 등록하면 `hana_credit_lending` 도구를 호출할 수 있습니다. 아래 질문은 기본 인수 `{}`에 해당합니다. [Rust 버전](rust/README.md)도 같은 도구 이름과 인수를 씁니다.

> 신용융자 잔고와 대차 잔고의 증감 방향이 달랐나요? 두 자료의 시작일과 종료일도 비교해 주세요.

## 로컬 성능

100종목 × 2계열 × 60행 · 합성 데이터 688,340바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](bench/result.json) · [측정 방법](../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 281.197 | 24.88 | 117.796 | 64.579 | 93.276 | 15.8 | 25.80 | 19,142 |
| Rust | 56.369 | 12.75 | 2.466 | 39.247 | 64.061 | 25.3 | 13.60 | 19,142 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.61배, 최대 RSS는 0.53배였습니다.

로컬 벤치마크에는 외부 시세 조회 시간과 AI 모델의 응답 시간을 포함하지 않았습니다.

## 응답 검증

신용융자 잔고 200행과 대차 잔고 41행에서 날짜가 겹치는 3개 관측일을 골랐습니다. 두 잔고의 비교 시작일과 종료일이 일치했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](live.example.json) · [전체 검증 결과](../docs/results.md#응답-검증)

## 공식 문서

[국내주식 신용잔고 일별 조회](https://developers.hanaw.com/apis/domestic-stock/credit/get-credit-balance-daily) · [국내주식 대차거래 일별 조회](https://developers.hanaw.com/apis/domestic-stock/credit/get-securities-lending-daily)
