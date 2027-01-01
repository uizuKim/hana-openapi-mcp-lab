# 20 · 실시간 재접속 전후 누적 거래량과 체결 이력 대조

실시간 연결이 끊긴 사이에 거래된 수량을 추산합니다. 재접속 전후의 누적 거래량과 당일 체결 이력을 맞춰 추산한 수량을 검증합니다.

**국내주식 · 당일 KRX 체결 · 같은 종목과 거래일**

[Python 실행](python/README.md) · [Rust 실행](rust/README.md) · [입력 명세](contract.json) · [검사 사례](tests/cases.json) · [전체 모듈](../README.md)

## 계산 기준

재구독 후 첫 체결의 누적 거래량에서 단절 직전 누적 거래량을 뺍니다. 여기서 이미 수신한 첫 체결량도 차감합니다. 체결 이력에서 두 경계 체결을 찾은 뒤 각 체결량과 누적 거래량의 증가분이 일치하는지 대조합니다.

```text
A = 단절 직전 누적 거래량, B = 재접속 후 첫 누적 거래량
Q = 재접속 후 첫 체결 수량
거래량 후보 = B − Q − A
재구독 지연 = 재구독 시각 − 단절 시각
첫 수신 지연 = 첫 체결 수신 시각 − 재구독 시각
```

### 합성 데이터로 검산하기

누적 거래량은 100주에서 117주로 늘었습니다. 재접속 후 처음 수신한 2주를 빼면 단절 구간의 거래량 후보는 117 − 2 − 100 = 15주입니다. 중간 체결 2건의 합계도 15주였습니다. 재구독까지 3초, 그 뒤 첫 체결을 받기까지 2초가 걸렸습니다.

### 결과 해석

누적 거래량이 맞아도 누락된 메시지의 원문이나 전송 순서를 복원할 수는 없습니다. 거래가 드문 종목은 첫 수신 지연에 체결 대기 시간도 포함됩니다. 단절 기록이 없으면 연결이 끊겼는지 판정하지 않습니다.

## 입력과 출력

재생할 때는 `data`에 `date`, `symbol`, `exchange`, `trades[]`, `gaps[]`를 넣습니다. 서버 조회에는 `observation`으로 당일 날짜·종목·거래소·단절 기록만 넘깁니다. 체결 이력은 REST로 읽습니다. 단절 기록의 구조는 [합성 자료](sample.json)의 `gaps`를 참고하세요.

서버에서 최대 500행, 25페이지까지 조회합니다. 경계 체결이 없거나 누적 거래량이 이어지지 않으면 `unverified`와 사유를 반환합니다. 단절 기록이 비어 있으면 `needs_gap_log=true`입니다. 모듈이 직접 연결을 끊지는 않습니다.

### 정규장 체결 조회

CLI와 MCP는 `POST /v1/domestic/stocks/trades`를 호출할 때 `time_type`을 자동으로 정합니다. 평일 09:00:00~15:30:00(KST)을 KRX 정규장으로 보고 15시 30분 정각의 종가 체결까지 포함합니다.

| 조회 상황 | `time_type` |
| --- | --- |
| 모든 단절 구간의 직전·직후 체결이 당일 정규장에 속함 | `REGULAR` |
| 단절 기록 없이 정규장에 이력만 조회 | `REGULAR` |
| 장전·장후 체결이 섞였거나 한쪽 체결이 없음 | `ALL_EXCEPT_EXPECTED` |
| 단절 기록 없이 정규장 밖에 이력만 조회 | `ALL_EXCEPT_EXPECTED` |

`observation.gaps`가 있으면 `before.trade_time`과 `after.trade_time`을 봅니다. 예를 들어 장 마감 후에도 오전 10시에 끊겼다가 5초 뒤 재연결된 구간은 `REGULAR`로 조회합니다. 한 요청에 정규장과 시간외 기록을 섞으면 전체에 `ALL_EXCEPT_EXPECTED`를 적용합니다.

`time_type`은 REST 요청에만 들어갑니다. 연속 조회 중에는 첫 요청의 조건을 유지합니다. `data`를 전달하면 저장한 이력만 재생합니다. 별도 휴장일이나 임시 개장·마감 시각은 자동으로 반영하지 않습니다.

### 응답 필드

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `history_rows` | integer · 행 | 누적 거래량을 키로 집계한 고유 체결 이력 수 |
| `needs_gap_log` | boolean | 점검할 단절 기록이 없으면 참 |
| `unverified` | integer · 구간 | 이력만으로 수량을 확인하지 못한 구간 수 |
| `reports[].status` | string | `volume_reconciled`, `no_intervening_volume` 또는 `unverified` |
| `reports[].candidate_volume` | integer · 주 | 두 경계에서 산출한 중간 체결량 후보. 산출 가능한 때만 표시 |
| `reports[].matched_trades` | integer · 건 | 수량이 이어진 구간의 중간 체결 수 |
| `reports[].resubscribe_delay_seconds` | integer · 초 | 단절부터 재구독까지 걸린 시간 |
| `reports[].first_frame_delay_seconds` | integer 또는 null · 초 | 재구독부터 첫 체결 수신까지 걸린 시간 |

<details>
<summary>기본값으로 실행한 JSON 응답</summary>

~~~json
{
  "source": "sample",
  "date": "20261215",
  "symbol": "005930",
  "history_rows": 5,
  "duplicates": 0,
  "conflicts": 0,
  "needs_gap_log": false,
  "unverified": 0,
  "reports": [
    {
      "resubscribe_delay_seconds": 3,
      "first_frame_delay_seconds": 2,
      "status": "volume_reconciled",
      "candidate_volume": 15,
      "matched_trades": 2
    },
    {
      "resubscribe_delay_seconds": 1,
      "first_frame_delay_seconds": 1,
      "status": "no_intervening_volume",
      "candidate_volume": 0,
      "matched_trades": 0
    }
  ]
}
~~~

</details>

## CLI와 MCP 실행

모듈 폴더에서 실행하세요. 첫 명령은 [합성 데이터](sample.json)에 기본값을 적용합니다.

**[예시 입력](example.json)으로 실행한 결과**

경계 체결이 빠진 구간을 재생하면 `unverified=1`로 집계합니다. 첫 구간의 `reason`은 `missing_or_conflicting_boundary`입니다.

```sh
python python/main.py
python python/main.py --input example.json
```

[MCP 클라이언트](../docs/mcp-clients.md)에 서버를 등록하면 `hana_reconnect_audit` 도구를 호출할 수 있습니다. 아래 질문은 기본 인수 `{}`에 해당합니다. [Rust 버전](rust/README.md)도 같은 도구 이름과 인수를 씁니다.

> 재접속 전후에 관측하지 못한 거래량을 체결 이력으로 확인할 수 있나요? 확인할 수 없는 구간은 사유를 표시해 주세요.

## 로컬 성능

같은 거래일의 KRX 체결 100,000건과 단절 기록 100개 · 합성 데이터 8,372,218바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](bench/result.json) · [측정 방법](../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 375.660 | 87.56 | 64.809 | 312.108 | 673.509 | 2.6 | 93.28 | 13,455 |
| Rust | 212.828 | 99.25 | 1.860 | 146.135 | 180.231 | 6.7 | 106.88 | 13,455 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.47배, 최대 RSS는 1.15배였습니다.

로컬 벤치마크에는 외부 시세 조회 시간과 AI 모델의 응답 시간을 포함하지 않았습니다.

## 응답 검증

**정규장 조회 적용 후**  2026년 12월 29일 10시 22분에 KRX 체결을 재구독했습니다. 삼성전자는 중간 체결 13건의 합계가 1,097주, SK하이닉스는 7건의 합계가 108주였습니다. 두 종목 모두 누적 거래량으로 추산한 수량과 일치했습니다.

앞선 관측을 포함한 [조회 조건별 비교와 판정 보류 사유](../docs/results.md#20번-정규장-체결-이력-대조)를 함께 확인하세요.

**변경 전**  같은 날 아래 구간에서는 `ALL_EXCEPT_EXPECTED`로 조회했습니다. 중간 거래량은 재접속 직후 처음 받은 체결 수량을 제외한 값입니다.

| 종목과 관측 시각 (KST) | 중간 거래량 추정 | 당일 체결 이력과 대조한 결과 |
| --- | ---: | --- |
| NAVER 09:14 | 0주 | 단절 사이에 추가 체결이 없었습니다. |
| 삼성전자 09:14 | 191주 | 중간 이력이 이어지지 않아 `unverified`로 남겼습니다. |
| SK하이닉스 09:17 | 1,143주 | 이력에서 확인한 수량은 705주였습니다. 누적 거래량이 세 곳에서 이어지지 않아 확정하지 않았습니다. |
| NAVER 09:20 | 134주 | 사이에 발생한 체결 5건의 합계와 일치해 `volume_reconciled`로 판정했습니다. |

같은 자료를 Python과 Rust의 CLI·MCP에 입력한 결과는 종목별로 일치했습니다. `unverified`는 수신 누락을 확정할 근거가 부족하다는 뜻입니다.

**2026년 12월 28일**  당일 체결 이력 100행에서 누적 거래량을 기준으로 고유 체결 76개를 확인했습니다. 단절 기록이 없어 `needs_gap_log=true`가 반환됐고 재접속 구간의 거래량은 판정하지 않았습니다.

[조회 인수](live.example.json) · [전체 검증 결과](../docs/results.md#응답-검증)

## 공식 문서

[실시간 API 사용 안내](https://developers.hanaw.com/apis/websocket-guide) · [국내주식 실시간 체결 구독 한국거래소(KRX)](https://developers.hanaw.com/apis/domestic-stock/websocket/trades/krx) · [국내주식 당일 체결 조회](https://developers.hanaw.com/apis/domestic-stock/quotes/get-trade) · [KRX 정규장과 동시호가](https://developers.hanaw.com/guides/order-policy)
