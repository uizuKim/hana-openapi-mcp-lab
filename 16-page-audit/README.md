# 16 · 일봉 연속조회의 중복·충돌과 페이지 순서 검증

일봉을 여러 페이지로 나눠 받을 때 같은 거래일이 반복되거나 페이지마다 종가가 달라지는지 검사합니다. 연속조회 키가 올바른 순서로 이어졌는지도 확인합니다.

**국내주식 · KRX 일봉 · 동일 종목의 연속조회 응답**

[Python 실행](python/README.md) · [Rust 실행](rust/README.md) · [입력 명세](contract.json) · [검사 사례](tests/cases.json) · [전체 모듈](../README.md)

## 계산 기준

첫 요청에는 조회 키를 넣지 않습니다. 이후에는 요청의 `cursor`가 직전 응답의 `next_cursor`와 일치하는지 검사합니다. 같은 거래일이 다시 나오면 처음 받은 행 전체와 대조해 단순 중복과 값 충돌을 구분합니다.

```text
중복 = 같은 날짜 AND 최초 행과 모든 값이 같음
충돌 = 같은 날짜 AND 최초 행과 하나 이상의 값이 다름
순서 역전 = 현재 날짜 > 직전 날짜
순환 = 다음 조회 키가 이미 요청한 키에 포함됨
```

### 합성 데이터로 검산하기

8행에 담긴 거래일은 모두 6개입니다. 12월 22일에는 같은 행이 반복됐지만 12월 18일 종가는 2페이지에서 10,100원, 3페이지에서 9,500원으로 달랐습니다. 3페이지에서 이미 쓴 조회 키가 다시 나와 `stop=cycle`로 종료했습니다.

### 결과 해석

같은 날의 종가가 다르면 수정주가 적용 여부와 조회 시점, 권리락 구분부터 확인하세요. 이 검사만으로 어느 종가가 맞는지 결정할 수 없습니다. 거래일 간격이 벌어진 경우에도 누락을 판단하기 전에 휴장일과 거래정지 여부를 확인해야 합니다.

## 입력과 출력

`data.pages[]`에 요청 순서대로 `cursor`, `next_cursor`, `candles[]`를 넣습니다. 일봉의 `date`로 최초 등장 페이지와 값을 찾습니다. 실제 조회 키는 결과에 싣지 않습니다.

`stop=more`이면 다음 페이지가 남아 있습니다. `end`는 다음 조회 키가 없을 때, `empty`는 입력 페이지가 없을 때 반환합니다. 변경 내역에는 가격·거래량·거래대금·등락 방향·권리락 관련 필드만 표시합니다.

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `rows` | integer · 행 | 중복과 충돌을 포함한 검사 행 수 |
| `unique_dates` | integer · 일 | 중복을 제거한 날짜 수 |
| `duplicates[]` | string · YYYYMMDD | 최초 행과 같은 데이터가 반복된 날짜 |
| `conflicts[]` | string · YYYYMMDD | 최초 행과 다른 값이 나온 날짜 |
| `changes[].fields` | object | 필드별 최초 값 `first`와 이후 값 `later` |
| `cycles[]` | integer · 페이지 | 다음 키가 반복된 페이지 번호. 1부터 시작 |
| `broken_links[]` | integer · 페이지 | 직전 응답과 요청 키가 이어지지 않은 페이지 번호 |
| `out_of_order[]` | string · YYYYMMDD | 내림차순에서 벗어난 날짜 |
| `stop` | string | `end`, `more`, `cycle`, `empty` 중 하나 |

<details>
<summary>기본값으로 실행한 JSON 응답</summary>

~~~json
{
  "source": "sample",
  "cycles": [
    3
  ],
  "broken_links": [],
  "duplicates": [
    "20261222"
  ],
  "conflicts": [
    "20261218"
  ],
  "out_of_order": [],
  "changes": [
    {
      "date": "20261218",
      "first_page": 2,
      "later_page": 3,
      "fields": {
        "close_price": {
          "first": "10100",
          "later": "9500"
        }
      }
    }
  ],
  "stop": "cycle",
  "rows": 8,
  "unique_dates": 6
}
~~~

</details>

## CLI와 MCP 실행

모듈 폴더에서 실행하세요. 첫 명령은 [합성 데이터](sample.json)에 기본값을 적용합니다.

**[예시 입력](example.json)으로 실행한 결과**

조회 키는 정상적으로 이어져 `stop=end`로 끝납니다. 같은 날짜의 종가가 70,200원에서 70,300원으로 달라져 `conflicts`에는 20261221이 남습니다.

```sh
python python/main.py
python python/main.py --input example.json
```

[MCP 클라이언트](../docs/mcp-clients.md)에 서버를 등록하면 `hana_page_audit` 도구를 호출할 수 있습니다. 아래 질문은 기본 인수 `{}`에 해당합니다. [Rust 버전](rust/README.md)도 같은 도구 이름과 인수를 씁니다.

> 일봉 조회가 끝까지 이어졌나요? 같은 날짜에 종가가 달라진 페이지와 변경 전후 값을 찾아 주세요.

## 로컬 성능

1,000페이지 × 일봉 100행 · 합성 데이터 4,248,798바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](bench/result.json) · [측정 방법](../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 232.959 | 68.79 | 48.506 | 166.626 | 186.541 | 6.0 | 72.73 | 160 |
| Rust | 154.838 | 88.89 | 1.486 | 104.363 | 120.145 | 9.4 | 97.46 | 160 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.63배, 최대 RSS는 1.34배였습니다.

로컬 벤치마크에는 외부 시세 조회 시간과 AI 모델의 응답 시간을 포함하지 않았습니다.

## 응답 검증

두 페이지에서 받은 일봉 40행에는 중복 날짜나 값 충돌이 없었습니다. 다음 페이지가 남아 있어 `stop=more`를 반환했습니다.

Python과 Rust 모두 CLI와 MCP에서 같은 계산 결과를 반환했습니다.

[조회 인수](live.example.json) · [전체 검증 결과](../docs/results.md#응답-검증)

## 공식 문서

[국내주식 일봉 조회](https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-daily) · [REST API 사용 안내](https://developers.hanaw.com/apis/rest-api-guide)
