# 19 · KRX 실시간 체결과 REST 1분봉의 OHLCV 대조

KRX 실시간 체결을 1분봉으로 집계해 REST 1분봉의 시가·고가·저가·종가와 거래량(OHLCV)을 대조합니다. 값이 다르면 어느 분봉의 어떤 항목이 달랐는지 표시합니다.

**국내주식 · KRX 체결 · 당일 원주가 1분봉**

[Python 실행](python/README.md) · [Rust 실행](rust/README.md) · [입력 명세](contract.json) · [검사 사례](tests/cases.json) · [전체 모듈](../README.md)

## 계산 기준

관측을 시작하거나 끝낸 시점에 걸친 불완전한 분봉은 제외합니다. 같은 초에 발생한 체결은 수신 순서를 유지합니다. `AUTO`는 분봉 시각을 시작 시각과 종료 시각으로 각각 해석해 다섯 항목이 모두 일치한 분봉이 더 많은 쪽을 택합니다.

```text
O = 첫 체결가, H = 최고 체결가, L = 최저 체결가, C = 마지막 체결가
V = Σ 해당 분의 체결량
START = 분 시작 시각과 같은 시각의 REST 봉에 대응
END = 분 시작 시각보다 1분 뒤의 REST 봉에 대응
```

### 합성 데이터로 검산하기

체결 5건을 집계하고 비교 구간 밖의 1건은 제외했습니다. 다섯 항목이 모두 일치한 분봉은 START 기준 0개, END 기준 1개여서 END를 선택했습니다. 대조한 분봉 2개 중 09시 01분 봉은 체결량 합계가 7주, REST 거래량이 8주로 1주 차이가 났습니다.

### 결과 해석

분봉의 시각 기준은 관측 표본에서 추정합니다. 구간이 짧거나 체결이 드물면 두 기준을 구분하기 어렵습니다. `compared=0`이라면 차이 목록이 비어 있어도 일치 여부를 판단할 수 없습니다.

## 입력과 출력

`data.trades[]`의 `trade_time`, `current_price`, `volume`을 집계합니다. `data.candles[]`, `symbol`, `date`, `exchange=KRX`, `price_adjustment_type=ORIGINAL`, `start`, `end`는 같은 관측 구간에 맞춥니다.

실시간 조회에서는 첫 분과 마지막 분을 뺍니다. 재생 데이터가 정각에 시작해도 첫 분의 체결이 일부만 담겼다면 `partial_first=true`를 지정하세요. 온전히 관측한 1분 구간이 없으면 `incomplete_session`, 두 기준의 일치 건수가 같으면 `UNRESOLVED`입니다.

`time_label`은 REST 분봉의 표기 시각을 정하고, `zero_second`는 매분 00초 체결을 어느 분에 더할지 정합니다. 두 기준은 따로 선택합니다.

| `zero_second` | 한 분의 집계 구간 | 사용 기준 |
| --- | --- | --- |
| `CURRENT` | 09:15:00 이상, 09:16:00 미만 | 기본값입니다. 정각 체결부터 새 분에 넣습니다. |
| `PREVIOUS` | 09:15:00 초과, 09:16:00 이하 | 정각에 발생한 모든 체결을 직전 분에 넣습니다. |

예를 들어 `{"time_label":"END","zero_second":"PREVIOUS"}`로 설정하면 표의 두 번째 구간을 REST의 09:16:00 분봉과 비교합니다. 마지막 체결 시각도 09:16:00이라면 그 초의 뒷부분까지 받았는지 알 수 없어 해당 분봉은 제외합니다. `AUTO`는 시각 표기만 판정합니다. 정각 체결의 귀속 기준은 자동으로 바꾸지 않습니다.

| 필드 경로 | 자료형·단위 | 해석 |
| --- | --- | --- |
| `time_label` | string | 적용한 `START` 또는 `END`. 자동 판정 동점은 `UNRESOLVED` |
| `zero_second` | string | `PREVIOUS`를 선택했을 때만 표시합니다. 필드가 없으면 `CURRENT`를 적용한 결과입니다. |
| `exact_matches` | object · 분 | 시간 기준별 다섯 항목 완전 일치 건수 |
| `included_trades` | integer · 건 | 집계에 쓴 체결 수. 구간 밖은 `ignored_trades` |
| `complete_minutes` | integer · 분 | 처음부터 끝까지 관측한 1분 구간 수 |
| `compared` | integer · 분 | 체결과 분봉이 모두 있어 대조한 1분 구간 수 |
| `empty_minutes` | integer · 분 | 시각 기준 확정 후 양쪽 자료가 모두 없던 1분 구간 수 |
| `differences[].minute` | string · HHMMSS | 차이 또는 누락이 확인된 분의 시작 시각 |
| `differences[].fields` | object | 다른 항목의 체결 집계값 `ticks`와 REST 값 `candle`. 한쪽 누락 시에는 `reason`만 표시 |

<details>
<summary>기본값으로 실행한 JSON 응답</summary>

~~~json
{
  "source": "sample",
  "symbol": "005930",
  "date": "20261215",
  "time_label": "END",
  "exact_matches": {
    "START": 0,
    "END": 1
  },
  "included_trades": 5,
  "ignored_trades": 1,
  "complete_minutes": 2,
  "compared": 2,
  "empty_minutes": 0,
  "differences": [
    {
      "minute": "090100",
      "fields": {
        "volume": {
          "ticks": 7,
          "candle": 8
        }
      }
    }
  ]
}
~~~

</details>

## CLI와 MCP 실행

모듈 폴더에서 실행하세요. 첫 명령은 [합성 데이터](sample.json)에 기본값을 적용합니다.

**[예시 입력](example.json)으로 실행한 결과**

시간 기준을 `END`로 고정해도 자동 판정과 같이 `compared=2`가 나옵니다. 09시 01분 봉의 거래량이 1주 다릅니다.

```sh
python python/main.py
python python/main.py --input example.json
```

[MCP 클라이언트](../docs/mcp-clients.md)에 서버를 등록하면 `hana_minute_reconcile` 도구를 호출할 수 있습니다. 아래 질문은 기본 인수 `{}`에 해당합니다. [Rust 버전](rust/README.md)도 같은 도구 이름과 인수를 씁니다.

> 실시간 체결로 집계한 1분봉과 REST 분봉을 비교해 주세요. 시간 기준과 실제 대조 건수를 먼저 알려 주세요.

## 로컬 성능

100분 동안의 체결 1,000,000건과 1분봉 100행 · 합성 데이터 61,013,853바이트. 시간은 ms, 최대 상주 메모리(RSS)는 MiB 단위입니다. P50은 중앙값, P95는 95백분위수입니다. [측정값](bench/result.json) · [측정 방법](../docs/verification.md#성능)

| 언어 | CLI P50 | CLI 최대 RSS | MCP 시작 P50 | MCP P50 | MCP P95 | 처리량(호출/초) | MCP 최대 RSS | 응답 본문(B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python | 2735.952 | 450.88 | 60.951 | 2794.950 | 3211.232 | 0.4 | 452.63 | 230 |
| Rust | 1586.353 | 885.00 | 1.698 | 1099.987 | 1371.672 | 0.9 | 892.69 | 230 |

이 입력에서 Rust의 MCP 응답 시간 중앙값은 Python의 0.39배, 최대 RSS는 1.97배였습니다.

로컬 벤치마크에는 외부 시세 조회 시간과 AI 모델의 응답 시간을 포함하지 않았습니다.

## 응답 검증

**2026년 12월 29일**  삼성전자에서 125초씩 네 차례 관측했습니다. 기본값으로 집계한 분봉은 시작 시각과 종료 시각 모두 완전 일치 건수가 0건이어서 `UNRESOLVED`를 반환했습니다.

삼성전자와 SK하이닉스에서 추가로 관측한 여섯 구간은 00초 체결을 직전 분에 넣고 종료 시각으로 대조했을 때 시가·고가·저가·종가와 거래량이 모두 일치했습니다. 이 표본만으로 모든 종목의 집계 기준을 정하기 어려워 기본값은 `CURRENT`로 유지했습니다.

`{"symbol":"005930","time_label":"AUTO","zero_second":"PREVIOUS","live":true}`로 요청하면 00초 체결을 직전 분에 넣고 REST 분봉의 표기 시각을 추정합니다. 실시간 조회는 비교할 분봉을 모두 받거나 과거 거래일이 섞인 페이지까지 확인하면 멈춥니다. 직접 재생하는 `data`에는 같은 거래일의 분봉만 넣으세요.

**2026년 12월 28일**  기본 관측 시간은 125초입니다. 장 마감 후 5초간 체결 수신 여부를 점검했을 때는 `no_frames`가 반환돼 분봉을 대조하지 못했습니다.

[조회 인수](live.example.json) · [전체 검증 결과](../docs/results.md#응답-검증)

## 공식 문서

[국내주식 실시간 체결 구독 한국거래소(KRX)](https://developers.hanaw.com/apis/domestic-stock/websocket/trades/krx) · [국내주식 분봉 조회](https://developers.hanaw.com/apis/domestic-stock/quotes/get-candle-minute) · [실시간 API 사용 안내](https://developers.hanaw.com/apis/websocket-guide)
