# 18 · KRX·NXT 최우선 매도호가의 시차와 가격 차이

같은 종목의 KRX와 NXT 매도 1호가가 얼마씩 차이 나는지 비교합니다. 장 운영 구간이 같고 호가 접수 시차가 허용 범위 안에 있을 때만 가격 차이를 계산합니다.

**국내주식 · 동일 종목과 장 운영 구간 · 거래소별 매도 1호가**

[Python 실행](python/README.md) · [Rust 실행](rust/README.md) · [입력 명세](contract.json) · [검사 사례](tests/cases.json) · [전체 모듈](../README.md)

## 계산 기준

메시지를 받을 때마다 두 거래소의 최신 호가를 대조합니다. 두 매도호가가 모두 양수여야 합니다. 두 시장의 장 운영 구간 코드가 일치해야 하며 빈 코드는 제외합니다. 시차는 API의 호가 접수 시각을 기준으로 구합니다.

```text
시차 = |KRX 호가 접수 시각 − NXT 호가 접수 시각|
허용 조건 = 시차 ≤ max_skew_seconds
가격 차이 = KRX 매도 1호가 − NXT 매도 1호가
```

### 합성 데이터로 검산하기

10시 00분 04초에 접수한 KRX 매도호가는 69,900원이고 05초에 접수한 NXT 매도호가는 69,800원입니다. 접수 시차 1초가 허용값 2초 이내여서 가격 차이는 +100원으로 계산합니다. 기본 데이터에서는 호가를 두 번 비교할 수 있습니다.

### 결과 해석

가격 차이가 양수면 KRX 매도호가가 그만큼 높습니다. 매수호가, 호가 잔량, 주문 도달 시간과 거래비용은 계산에 포함하지 않습니다. 이 차이만으로 체결 가능 수량이나 차익을 추정할 수 없습니다.

## 입력과 출력

`data.frames[]`를 수신 순서대로 읽습니다. `domestic.stocks.orderbook.krx`와 `domestic.stocks.orderbook.nxt`의 `data.quote_received_time`, `market_session`, `ask_price_1`을 비교합니다.

같은 거래소에서 직전 호가보다 접수 시각이 이른 메시지는 제외합니다. 접수 시각이 초 단위로 같으면 후속 호가도 반영합니다. 한쪽 호가 누락, 0원 호가, 장 구간 불일치와 시차 초과는 따로 구분합니다. 유효한 시세 메시지가 없으면 `no_frames`를 반환합니다.

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `latest.status` | string | `comparable`, `missing_krx`, `missing_nxt`, `no_ask`, `session_mismatch`, `stale` |
| `latest.skew_seconds` | integer · 초 | 두 시장의 호가 접수 시차. 두 시각이 있어야 표시 |
| `latest.krx_minus_nxt_krw` | integer · 원 | 비교 가능한 경우에만 표시하는 가격 차이 |
| `last_comparable` | object 또는 null | 마지막으로 비교에 성공한 호가 쌍. 없으면 `null` |
| `comparable` | integer · 회 | 조건을 통과한 비교 횟수 |
| `time_reversals` | integer · 건 | 호가 접수 시각이 역전돼 제외한 메시지 수 |
| `outside_tolerance` | integer · 회 | 시차 초과로 비교를 보류한 횟수 |

<details>
<summary>기본값으로 실행한 JSON 응답</summary>

~~~json
{
  "source": "sample",
  "symbol": "005930",
  "latest": {
    "krx_time": "100004",
    "nxt_time": "100005",
    "skew_seconds": 1,
    "krx_ask": 69900,
    "nxt_ask": 69800,
    "krx_session": "20",
    "nxt_session": "20",
    "status": "comparable",
    "krx_minus_nxt_krw": 100
  },
  "last_comparable": {
    "krx_time": "100004",
    "nxt_time": "100005",
    "skew_seconds": 1,
    "krx_ask": 69900,
    "nxt_ask": 69800,
    "krx_session": "20",
    "nxt_session": "20",
    "status": "comparable",
    "krx_minus_nxt_krw": 100
  },
  "time_reversals": 1,
  "outside_tolerance": 1,
  "comparable": 2
}
~~~

</details>

## CLI와 MCP 실행

모듈 폴더에서 실행하세요. 첫 명령은 [합성 데이터](sample.json)에 기본값을 적용합니다.

**[예시 입력](example.json)으로 실행한 결과**

접수 시각이 같은 초인 호가만 비교하도록 설정하면 조건을 충족하는 호가 쌍이 없습니다. 결과는 `comparable=0`, `last_comparable=null`입니다.

```sh
python python/main.py
python python/main.py --input example.json
```

[MCP 클라이언트](../docs/mcp-clients.md)에 서버를 등록하면 `hana_venue_asks` 도구를 호출할 수 있습니다. 아래 질문은 기본 인수 `{}`에 해당합니다. [Rust 버전](rust/README.md)도 같은 도구 이름과 인수를 씁니다.

> 같은 장 구간에서 접수 시차가 2초 이내인 마지막 KRX·NXT 매도호가와 가격 차이는 얼마인가요?

## 로컬 성능

같은 거래일의 호가 프레임 100,000건 · 합성 데이터 16,300,021바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](bench/result.json) · [측정 방법](../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 491.510 | 119.62 | 31.049 | 439.237 | 693.759 | 2.0 | 134.75 | 476 |
| Rust | 300.860 | 184.12 | 1.532 | 204.642 | 232.581 | 4.8 | 185.83 | 476 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.47배, 최대 RSS는 1.38배였습니다.

로컬 벤치마크에는 외부 시세 조회 시간과 AI 모델의 응답 시간을 포함하지 않았습니다.

## 응답 검증

삼성전자(005930)의 매도 1호가를 시간대별로 5초씩 네 차례 관측했습니다. 각 관측 자료를 Python과 Rust의 CLI·MCP에서 다시 계산한 결과가 모두 일치했습니다.

| 2026년 12월 29일 (KST) | KRX 수신 | NXT 수신 | 비교 가능 | 판정 |
| --- | ---: | ---: | ---: | --- |
| 08:04 | 0건 | 59건 | 0회 | KRX 호가가 없어 `missing_krx` 반환 |
| 09:05 | 64건 | 60건 | 115회 | 장 운영 구간 일치, 접수 시차 2초 이내 |

비교 횟수는 호가가 갱신될 때마다 두 시장의 최신 호가를 대조한 횟수입니다. 가격이 바뀌지 않아도 비교 조건을 충족하면 한 번으로 셉니다.

**2026년 12월 28일**  장 마감 후 5초 동안 대상 종목의 호가가 들어오지 않아 `no_frames`를 반환했습니다. 이 구간에서는 두 시장의 호가 차이를 계산할 수 없었습니다.

[조회 인수](live.example.json) · [전체 검증 결과](../docs/results.md#응답-검증)

## 공식 문서

[국내주식 실시간 호가 구독 한국거래소(KRX)](https://developers.hanaw.com/apis/domestic-stock/websocket/orderbook/krx) · [국내주식 실시간 호가 구독 대체거래소(NXT)](https://developers.hanaw.com/apis/domestic-stock/websocket/orderbook/nxt) · [실시간 API 사용 안내](https://developers.hanaw.com/apis/websocket-guide)
