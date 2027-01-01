# 17 · 실시간 시세 구독 한도와 WebSocket 연결별 배정

관심 종목의 체결과 호가를 구독하려면 WebSocket 연결이 몇 개 필요한지 계산합니다. 가용 연결에 배정하지 못한 구독 건수도 확인할 수 있습니다.

**KRX 체결·KRX/NXT 호가 · 동일 App Key의 가용 연결**

[Python 실행](python/README.md) · [Rust 실행](rust/README.md) · [입력 명세](contract.json) · [검사 사례](tests/cases.json) · [전체 모듈](../README.md)

## 계산 기준

종목과 채널에서 중복을 각각 제거한 뒤 종목 하나와 채널 하나의 조합을 구독 한 건으로 셉니다. 연결마다 최대 30건을 배정하고 같은 연결에서 채널이 같은 종목은 한 메시지로 묶습니다.

```text
S = 고유 종목 수 × 고유 채널 수
필요 연결 수 = ⌈S / 30⌉
미배정 수 = max(0, S − 30 × 가용 연결 수)
연결별 전송 예정 시점 = 메시지 순번(0부터) × 550ms
```

### 합성 데이터로 검산하기

20종목의 KRX 체결과 호가를 모두 구독하면 40건입니다. 첫 연결에 체결 20건과 호가 10건을 배정하고 나머지 호가 10건은 두 번째 연결에 배정합니다. 가용 연결이 1개라면 10건을 배정하지 못합니다.

### 결과 해석

기본 계산은 App Key당 연결 2개, 연결당 구독 30건과 초당 메시지 2건을 가정합니다. 550ms는 이 모듈에서 정한 전송 간격입니다. 다른 프로그램이 사용 중인 연결은 가용 연결 수에서 빼야 합니다. 실제 수신 여부는 구독 후 시세 메시지로 확인해야 합니다.

## 입력과 출력

단일 계획은 `symbols`와 `channels`를 씁니다. 여러 계획을 비교할 때는 `data.plans[]`에 두 배열을 담은 객체를 최대 10,000개까지 넣습니다. 빈 목록은 허용하지 않습니다. `available_connections`는 모든 계획에 공통으로 적용합니다.

`show`는 상세 내역을 표시할 계획 수만 제한합니다. `checked`와 `overflow`는 전체 계획을 기준으로 계산합니다. 계산 과정에서 연결을 열거나 메시지를 보내지 않으므로 토큰이 필요 없습니다.

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `checked` | integer · 개 | 검사한 계획 수 |
| `overflow` | integer · 개 | 미배정 구독이 있는 계획 수 |
| `plans[].subscriptions` | integer · 건 | 종목과 채널을 조합한 고유 구독 수 |
| `plans[].deduplicated` | integer · 건 | 중복 제거로 줄어든 조합 수 |
| `plans[].required_connections` | integer · 개 | 모든 조합에 필요한 연결 수 |
| `plans[].fits` | boolean | 모든 구독을 배정할 수 있으면 참 |
| `plans[].unassigned` | integer · 건 | 한도 밖에 남은 구독 수 |
| `plans[].connections[].used` | integer · 건 | 해당 연결에 배정한 구독 수 |
| `plans[].connections[].messages[].send_after_ms` | integer · ms | 해당 연결의 첫 메시지를 기준으로 한 전송 예정 시점 |

<details>
<summary>기본값으로 실행한 JSON 응답</summary>

~~~json
{
  "source": "sample",
  "checked": 1,
  "overflow": 0,
  "plans": [
    {
      "subscriptions": 40,
      "deduplicated": 0,
      "required_connections": 2,
      "fits": true,
      "unassigned": 0,
      "connections": [
        {
          "connection": 1,
          "used": 30,
          "messages": [
            {
              "send_after_ms": 0,
              "channel": "domestic.stocks.trades.krx",
              "symbols": [
                "000010",
                "000020",
                "000030",
                "000040",
                "000050",
                "000060",
                "000070",
                "000080",
                "000090",
                "000100",
                "000110",
                "000120",
                "000130",
                "000140",
                "000150",
                "000160",
                "000170",
                "000180",
                "000190",
                "000200"
              ]
            },
            {
              "send_after_ms": 550,
              "channel": "domestic.stocks.orderbook.krx",
              "symbols": [
                "000010",
                "000020",
                "000030",
                "000040",
                "000050",
                "000060",
                "000070",
                "000080",
                "000090",
                "000100"
              ]
            }
          ]
        },
        {
          "connection": 2,
          "used": 10,
          "messages": [
            {
              "send_after_ms": 0,
              "channel": "domestic.stocks.orderbook.krx",
              "symbols": [
                "000110",
                "000120",
                "000130",
                "000140",
                "000150",
                "000160",
                "000170",
                "000180",
                "000190",
                "000200"
              ]
            }
          ]
        }
      ]
    }
  ]
}
~~~

</details>

## CLI와 MCP 실행

모듈 폴더에서 두 명령을 실행하세요. 기본 설정과 구독 건수 산정 기준은 [입력 명세](contract.json)에 있습니다.

두 번째 명령은 [예시 입력](example.json)을 사용합니다. 두 채널에 중복 종목 하나를 넣으면 구독 조합 2건이 중복됩니다. 이를 뺀 4건을 연결 하나에 배정합니다.

```sh
python python/main.py
python python/main.py --input example.json
```

[MCP 클라이언트](../docs/mcp-clients.md)에 서버를 등록하면 `hana_subscription_budget` 도구를 호출할 수 있습니다. 아래 질문은 기본 인수 `{}`에 해당합니다. [Rust 버전](rust/README.md)도 같은 도구 이름과 인수를 씁니다.

> 20종목의 체결과 호가를 구독하려면 몇 개의 연결이 필요한가요? 연결별로 배정한 건수도 보여 주세요.

## 로컬 성능

구독 계획 1,000개. 29·30·31·59·60·61건과 중복 조합 포함 · 합성 데이터 484,232바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](bench/result.json) · [측정 방법](../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 50.470 | 16.88 | 29.259 | 13.490 | 15.358 | 73.0 | 18.14 | 1,631 |
| Rust | 19.308 | 6.38 | 1.233 | 14.692 | 18.596 | 65.3 | 6.79 | 1,631 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 1.09배, 최대 RSS는 0.37배였습니다.

로컬 벤치마크에는 외부 시세 조회 시간과 AI 모델의 응답 시간을 포함하지 않았습니다.

## 검증 범위

외부 API를 호출하지 않고 종목과 채널의 조합 수, 연결별 배정 건수와 한도 초과 여부를 검증했습니다.

[전체 검증 결과](../docs/results.md#응답-검증)

## 공식 문서

[요청 한도](https://developers.hanaw.com/apis/rate-limit) · [실시간 API 사용 안내](https://developers.hanaw.com/apis/websocket-guide) · [국내주식 실시간 체결 구독 한국거래소(KRX)](https://developers.hanaw.com/apis/domestic-stock/websocket/trades/krx) · [국내주식 실시간 호가 구독 한국거래소(KRX)](https://developers.hanaw.com/apis/domestic-stock/websocket/orderbook/krx) · [국내주식 실시간 호가 구독 대체거래소(NXT)](https://developers.hanaw.com/apis/domestic-stock/websocket/orderbook/nxt)
