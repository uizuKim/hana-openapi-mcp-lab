# trading-openapi-symbol · 하나증권 종목 검색

국내외 종목명과 티커를 검색합니다. 오타나 초성을 입력해도 가까운 종목을 최대 4개까지 보여줍니다. 국내주식은 시세 조회용 단축코드와 주문용 표준종목코드를 구분합니다.

## 설치

종목 캐시는 본인만 수정할 수 있는 폴더에 두세요. 캐시 경로의 링크, 다중 연결 파일, 다른 일반 사용자가 수정할 수 있는 폴더나 파일을 거부합니다. DB와 `-journal`·`-wal`·`-shm`을 함께 확인합니다. Python은 APSW, Rust는 패키지에 포함된 SQLite를 사용합니다. 두 구현 모두 SQLite 3.54.0 이상이 필요합니다.

0.3.0부터 패키지와 명령이 `hana-symbol`에서 `trading-openapi-symbol`로 바뀌었습니다. 기존 설정 `~/.hana-cli/hana-symbol.json`과 종목 색인 `~/.hana-symbol/v1.sqlite3`을 그대로 사용합니다. 자동화에는 새 명령을 쓰세요.

Python 3.10 이상과 [uv](https://docs.astral.sh/uv/)를 사용하거나 Rust 1.91 이상과 Cargo를 사용하세요. 두 구현은 명령 이름이 같으므로 한 가지만 설치하세요.

정식 버전 소스의 `cli/` 폴더에서 실행하세요.

```sh
# Python
uv tool install ./symbol-search
```

```sh
# Rust
cargo install --locked --path ./symbol-search
```

## PowerShell과 Bash에서 실행하기

```sh
trading-openapi-symbol config show --json
trading-openapi-symbol search 삼성전쟈 --asset kr-stock
trading-openapi-symbol preview --asset kr-stock
```

앱 키 없이 사용할 수 있습니다. 처음 검색할 때 종목 마스터를 내려받습니다. 이후 24시간 동안 로컬 캐시를 쓰고, 다음 검색 때 변경된 파일만 받습니다.

## 이용 조건

**상업적 이용과 유·무상 재배포를 금지합니다.** 개인은 본인 명의 계좌에서 자기 자산을 직접 투자·관리해 수익을 얻을 수 있습니다. 그 밖에는 비상업적 연구에 필요한 범위에서만 사용할 수 있습니다.

Trading OpenAPI CLI Source-Available License 2.0은 원본과 수정본의 소스 코드, 실행 파일, 패키지, 문서에 적용됩니다. 기존 MIT 또는 1.0 라이선스로 제공된 사본에는 당시 허락된 권리가 유지됩니다. 배포 파일의 `LICENSE`와 `LICENSE-MIT`를 확인하세요.

[전체 사용법](https://github.com/uizuKim/hana-openapi-mcp-lab/tree/main/cli/symbol-search) · [설정과 설치](https://github.com/uizuKim/hana-openapi-mcp-lab/blob/main/cli/docs/cli.md) · [라이선스 전문](https://github.com/uizuKim/hana-openapi-mcp-lab/blob/main/cli/symbol-search/LICENSE)
