# 하나증권 트레이딩 Open API 활용 사례 20선

하나증권 트레이딩 Open API로 국내외 주식과 파생상품 시세를 분석하고 수집한 데이터의 품질을 점검합니다. 20개 모듈은 각각 독립적으로 실행할 수 있습니다. Python과 Rust 중 하나를 골라 터미널에서는 JSON CLI로, AI 앱에서는 로컬 MCP 서버로 사용하세요.

[금융 데이터 해석](docs/analysis.md) · [CLI와 MCP 명세](docs/interfaces.md) · [앱별 연결](docs/mcp-clients.md) · [시세 조회](docs/interfaces.md#시세-조회) · [성능과 검증 결과](docs/results.md)

[Trading OpenAPI CLI 설치·다운로드](cli/) · 종목 검색, 주문 검사, 보안 요청과 상주 주문 엔진에 [별도 이용 조건](cli/LICENSE)이 적용됩니다.

## 첫 사례 · 순매수와 주가 하락

외국인계와 기관계가 5거래일 동안 나란히 순매수했는데도 주가가 내린 종목을 찾습니다. 같은 시장의 수정 종가 6개와 투자자별 순매수량 5일분이 필요합니다. 첫날의 주가 변동까지 반영하려면 직전 거래일의 종가가 있어야 합니다.

저장소 루트에서 Python 3.10 이상으로 실행하세요. 기본 예시는 앱 키나 네트워크 연결 없이 실행할 수 있습니다.

```sh
python 01-flow-price/python/main.py
```

**합성 데이터로 계산한 결과**

| 종목코드 | 외국인계 순매수 | 기관계 순매수 | 수정 종가 등락률 | 분류 근거 |
| --- | ---: | ---: | ---: | --- |
| 005930 | +1,000주 | +600주 | −5.0% | 세 조건을 충족해 `matches`에 포함 |
| 000660 | +1,000주 | +600주 | +2.5% | 종가가 상승해 `other`에 포함 |
| 035420 | — | — | — | 12월 18일 수급이 없어 `excluded`에 포함 |

`matches`가 비어 있다면 `excluded`부터 확인하세요. 조건을 충족한 종목이 없는지, 수급 누락으로 판정을 보류했는지 구분할 수 있습니다.

[01번 계산식과 결과 JSON](01-flow-price/) · [Python 실행](01-flow-price/python/README.md) · [Rust 빌드와 실행](01-flow-price/rust/README.md)

## 모듈 목록

분석 주제를 선택하면 산식과 단위, 계산 예시와 해석할 때 주의할 점을 볼 수 있습니다. Python과 Rust 링크를 열면 실행 명령, MCP 요청 예시, 입출력 필드와 두 구현의 성능을 확인할 수 있습니다.

### 국내주식 가격·거래량·수급

| 번호 | 분석 주제 | 주요 결과 | 구현·성능 |
| --- | --- | --- | --- |
| 01 | [수급과 수정주가](01-flow-price/) | 주체별 순매수량(주) · 수정 종가 등락률(%) | [Python](01-flow-price/python/README.md) · [Rust](01-flow-price/rust/README.md) |
| 02 | [시세 기준 시각](02-quote-compare/) | 최신 유효 시세와의 시차(초) | [Python](02-quote-compare/python/README.md) · [Rust](02-quote-compare/rust/README.md) |
| 03 | [기간 고가·저가와 거래량](03-chart-summary/) | 기간 고가·저가(원) · 최대 일거래량(주) | [Python](03-chart-summary/python/README.md) · [Rust](03-chart-summary/rust/README.md) |
| 04 | [연속 상승 검증](04-claim-check/) | 전일 대비 상승 여부 · 보합·하락 발생일 | [Python](04-claim-check/python/README.md) · [Rust](04-claim-check/rust/README.md) |
| 05 | [장중 거래량 배수](05-volume-spike/) | 최근 N분과 직전 N분의 거래량 비율(배) | [Python](05-volume-spike/python/README.md) · [Rust](05-volume-spike/rust/README.md) |
| 06 | [기관계 세부 수급](06-institution-split/) | 기관 순매수 일수 · 세부 주체별 순매수량(주) | [Python](06-institution-split/python/README.md) · [Rust](06-institution-split/rust/README.md) |

### 시장 동향·ETF·신용거래

| 번호 | 분석 주제 | 주요 결과 | 구현·성능 |
| --- | --- | --- | --- |
| 07 | [지수와 시장 폭](07-index-breadth/) | 하락 종목 수 − 상승 종목 수(종목) | [Python](07-index-breadth/python/README.md) · [Rust](07-index-breadth/rust/README.md) |
| 08 | [ETF 할증 구간](08-etf-premium/) | NAV 대비 괴리율(%) · 구간별 최대 할증률(%) | [Python](08-etf-premium/python/README.md) · [Rust](08-etf-premium/rust/README.md) |
| 09 | [신용융자와 대차 잔고](09-credit-lending/) | 기간별 잔고 증감(주) · 방향이 엇갈린 종목 | [Python](09-credit-lending/python/README.md) · [Rust](09-credit-lending/rust/README.md) |
| 10 | [프로그램 순매도 전환](10-program-reversal/) | 양수에서 음수로 전환한 횟수 · 전후 누적 대금(원) | [Python](10-program-reversal/python/README.md) · [Rust](10-program-reversal/rust/README.md) |

### 미국 주식·국내외 파생상품

| 번호 | 분석 주제 | 주요 결과 | 구현·성능 |
| --- | --- | --- | --- |
| 11 | [달러·원화 등락률](11-usd-krw/) | 원화 환산 등락률과 달러 등락률의 차이(%p) | [Python](11-usd-krw/python/README.md) · [Rust](11-usd-krw/rust/README.md) |
| 12 | [미국 주식 영업일](12-us-trade-day/) | 현지 영업일별 분봉 수와 거래량(주) | [Python](12-us-trade-day/python/README.md) · [Rust](12-us-trade-day/rust/README.md) |
| 13 | [주야간 미결제약정](13-futures-sessions/) | 세션별 거래량과 미결제약정 증감(계약) | [Python](13-futures-sessions/python/README.md) · [Rust](13-futures-sessions/rust/README.md) |
| 14 | [옵션 행사가별 비교](14-option-pairs/) | 행사가별 내재변동성 원자료와 미결제약정(계약) | [Python](14-option-pairs/python/README.md) · [Rust](14-option-pairs/rust/README.md) |
| 15 | [해외선물 거래조건](15-futures-expiry/) | 최종거래일 · 한국 거래시간 · 통화별 틱 가치 | [Python](15-futures-expiry/python/README.md) · [Rust](15-futures-expiry/rust/README.md) |

### 시세 수집과 데이터 검증

| 번호 | 분석 주제 | 주요 결과 | 구현·성능 |
| --- | --- | --- | --- |
| 16 | [연속조회 무결성](16-page-audit/) | 고유 거래일 수 · 중복·충돌 날짜 · 종료 상태 | [Python](16-page-audit/python/README.md) · [Rust](16-page-audit/rust/README.md) |
| 17 | [실시간 구독 설계](17-subscription-budget/) | 구독 조합 수 · 필요 연결 수 · 미배정 수 | [Python](17-subscription-budget/python/README.md) · [Rust](17-subscription-budget/rust/README.md) |
| 18 | [거래소별 매도호가](18-venue-asks/) | 최우선 매도호가 차이(원) · 호가 접수 시차(초) | [Python](18-venue-asks/python/README.md) · [Rust](18-venue-asks/rust/README.md) |
| 19 | [체결·분봉 대조](19-minute-reconcile/) | 시가·고가·저가·종가(원)와 거래량(주)의 항목별 차이 | [Python](19-minute-reconcile/python/README.md) · [Rust](19-minute-reconcile/rust/README.md) |
| 20 | [재접속 구간 검증](20-reconnect-audit/) | 단절 구간의 거래량 후보(주) · 재구독과 첫 수신 지연(초) | [Python](20-reconnect-audit/python/README.md) · [Rust](20-reconnect-audit/rust/README.md) |

## 로컬 MCP 연결

같은 모듈의 Python과 Rust 구현은 도구 이름을 공유합니다. [클라이언트 설정](docs/mcp-clients.md)에서 사용할 언어 하나만 선택하세요. 01번 도구 이름은 `hana_flow_price`입니다.

```sh
python 01-flow-price/python/main.py --mcp
```

등록을 마치면 AI 앱에서 기본 인수로 분석을 요청할 수 있습니다.

> `hana_flow_price`를 기본 인수로 실행해 주세요. 자료 출처와 비교 기간을 먼저 밝히고, 조건을 충족한 종목과 판정을 보류한 종목을 구분해 주세요.

## 시세 조회와 응답 검증

시세를 조회하려면 [상품에 맞는 토큰과 실행 옵션](docs/interfaces.md#시세-조회)이 필요합니다. 17번은 구독 건수와 연결별 배정만 계산하므로 외부 API를 호출하지 않습니다.

12월 28일 장 마감 후 01~16번과 20번에서 받은 REST 응답 236건은 모두 HTTP 200이었고 업무 코드는 `MC0000`이었습니다. 01~16번은 Python과 Rust의 CLI·MCP 계산값도 일치했습니다. 18·19번은 시세가 들어오지 않았고 20번은 당일 체결 이력까지만 확인했습니다.

12월 29일 장중에 18~20번을 다시 점검했습니다. 삼성전자의 KRX·NXT 매도 1호가를 115회 비교했고, 분봉은 00초 체결을 어느 분에 넣느냐에 따라 거래량이 달라졌습니다. 재접속 구간에서 추산한 거래량은 체결 이력과 일치한 사례와 확인을 보류한 사례를 구분했습니다. [모듈별 결과와 한계](docs/results.md#응답-검증)

## 성능 비교

01번 모듈에 100종목의 합성 데이터를 넣어 같은 환경에서 처리 시간을 측정했습니다. 아래 표는 중앙값입니다. CLI는 프로세스 시작부터 종료까지, MCP는 실행 중인 서버에 요청을 보내 응답을 받을 때까지 측정했습니다.

| 구현 | CLI | MCP | MCP 최대 RSS |
| --- | ---: | ---: | ---: |
| Python | 105.696 ms | 5.103 ms | 20.63 MiB |
| Rust | 5.126 ms | 2.179 ms | 4.13 MiB |

외부 시세 조회와 AI 모델의 응답 시간은 제외했습니다. 처리 시간과 메모리 사용량은 모듈과 입력에 따라 달라집니다. [전체 측정값](docs/results.md#로컬-성능) · [재현 방법](docs/verification.md#성능)

## 소스와 공식 문서

하나증권의 공개 API를 활용한 비공식 개인 프로젝트입니다. 01~20번 모듈은 시세 조회와 계산만 지원합니다.

계산 예시에는 합성 데이터를 사용합니다. 종목 선별 결과는 입력한 조건의 충족 여부만 나타내며 투자 성과를 예측하지 않습니다.

- [하나증권 개발자센터](https://developers.hanaw.com/)와 각 모듈의 공식 문서 링크에서 API 필드와 단위를 확인할 수 있습니다.
- 코드에서 `@source`, `@field`, `@official`은 공식 출처와 필드 설명을 표시합니다. `@rule`과 `@edge`는 각 모듈의 계산 기준과 예외 처리입니다. [주석 검증](docs/verification.md#주석-검증)
- 모듈 하나만 쓰려면 해당 번호의 폴더 전체를 받으세요. `contract.json`에는 도구 명세, `sample.json`에는 합성 데이터, `example.json`에는 실행 인수가 들어 있습니다. 저장소 전체를 검증하는 스크립트는 `tools`에 있습니다.
