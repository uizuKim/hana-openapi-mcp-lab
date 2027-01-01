# 로컬 MCP 서버 등록과 호출 확인

[인터페이스 명세](interfaces.md) · [시세 조회](interfaces.md#시세-조회) · [모듈 목록](../README.md)

서버 프로세스 하나가 MCP 도구 하나를 제공합니다. 같은 모듈은 Python과 Rust에서 도구 이름이 같으므로 한 언어만 선택하세요. 아래 설정은 [01번 수급과 수정주가](../01-flow-price/) 예시입니다. 실행 경로는 로컬 설치 위치에 맞게 바꾸세요.

| 항목 | Python | Rust |
| --- | --- | --- |
| 실행 파일 | Python 3.10 이상 인터프리터의 절대 경로 | 릴리스 빌드로 만든 실행 파일의 절대 경로 |
| 인수 | `main.py`의 절대 경로와 `--mcp` | `--mcp` |
| 첫 확인 | `hana_flow_price`에 빈 인수 `{}` 전달 | 동일 |

가상 환경을 사용한다면 그 환경의 Python 인터프리터를 지정하세요. Windows에서는 JSON 경로를 `C:/work/...`로 쓰면 역슬래시를 두 번 입력할 필요가 없습니다. Rust 실행 파일은 확장자가 `.exe`입니다. 공백이 들어간 경로도 문자열 하나로 전달하세요.

서버를 등록하기 전에 저장소 루트에서 아래 명령을 실행하세요. JSON 응답에 `source=sample`이 표시되면 기본 데이터로 계산할 수 있습니다.

```sh
python 01-flow-price/python/main.py
```

## Codex

[공식 문서](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)에서 로컬 서버 설정을 확인한 뒤 사용자 설정 파일 `~/.codex/config.toml`에 아래 항목을 추가하세요. 기존 항목은 그대로 두세요.

```toml
[mcp_servers.hana_flow_price]
command = "python"
args = ["/work/hana-openapi-mcp-lab/01-flow-price/python/main.py", "--mcp"]
```

Python이 PATH에 없으면 `command`에 인터프리터의 절대 경로를 넣습니다. 새 세션을 열어 도구 목록을 확인하세요.

## Claude Desktop

[로컬 서버 가이드](https://modelcontextprotocol.io/docs/2026-07-28/develop/connect-local-servers)에 따라 개발자 설정에서 구성 파일을 여세요. Windows에서는 `%APPDATA%/Claude/claude_desktop_config.json`을 사용합니다. 기존 `mcpServers`에 아래 항목을 추가한 뒤 앱을 완전히 종료하고 다시 시작하세요.

```json
{
  "mcpServers": {
    "hana_flow_price": {
      "command": "python",
      "args": ["C:/work/hana-openapi-mcp-lab/01-flow-price/python/main.py", "--mcp"]
    }
  }
}
```

## Claude Code

[공식 문서](https://code.claude.com/docs/en/mcp)를 참고해 프로젝트에 한 번 등록합니다. `claude mcp list`로 연결 상태를 확인하세요.

```sh
claude mcp add --transport stdio hana_flow_price -- python "/work/hana-openapi-mcp-lab/01-flow-price/python/main.py" --mcp
```

## VS Code

[공식 문서](https://code.visualstudio.com/docs/agent-customization/mcp-servers)에 따라 사용자 MCP 설정이나 신뢰하는 작업 공간의 `.vscode/mcp.json`에 항목을 추가합니다. 명령 팔레트의 `MCP: List Servers`에서 서버 상태와 도구 목록을 확인하세요.

```json
{
  "servers": {
    "hana_flow_price": {
      "type": "stdio",
      "command": "python",
      "args": ["${workspaceFolder}/01-flow-price/python/main.py", "--mcp"]
    }
  }
}
```

## 첫 호출과 정상 응답

> `hana_flow_price`를 기본 인수로 실행해 주세요. 5거래일 수급과 수정 종가 등락률을 비교하고, 판정을 보류한 종목과 사유를 알려 주세요.

| 응답 필드 | 기본 자료의 기대값 |
| --- | --- |
| `source` | `sample` |
| `matches[0].symbol` | `005930` |
| `other[0].symbol` | `000660` |
| `excluded[0].reason` | 035420의 `missing_flows` |

연결에 실패하면 실행 파일의 절대 경로, Python 가상 환경, 도구 이름부터 확인하세요. 터미널에서 `--mcp`로 시작한 서버는 표준 입력으로 첫 요청이 들어올 때까지 기다립니다. [초기화와 직접 호출 예시](interfaces.md#mcp-stdio-호출)

### Rust 실행 파일로 연결하기

[릴리스 빌드](../01-flow-price/rust/README.md) 후 `command`에 실행 파일을 지정합니다. 인수에는 `--mcp`만 남기세요. 아래는 Windows용 Claude Desktop 설정 예시입니다.

```json
{
  "mcpServers": {
    "hana_flow_price": {
      "command": "C:/work/hana-openapi-mcp-lab/01-flow-price/rust/target/release/hana-flow-price.exe",
      "args": ["--mcp"]
    }
  }
}
```

## 시세 조회 허용

실제 시세가 필요한 모듈에만 [시세 조회 설정](interfaces.md#시세-조회)을 적용하세요. 해당 상품의 액세스 토큰은 서버 프로세스의 환경 변수 `HANA_ACCESS_TOKEN`으로 전달하고 시작 인수에 `--allow-live`를 추가합니다. 인증 정보는 대화창이나 도구 인수에 넣지 마세요.

```sh
python 01-flow-price/python/main.py --mcp --allow-live
```

아래 인수로 01번 도구를 호출하면 005930의 최근 5거래일 수급과 일봉을 SOR 기준으로 조회합니다.

```json
{"live":true,"symbols":["005930"],"exchange":"SOR","days":5}
```

응답의 `source`가 `live`인지 확인하세요. 시세 조회 결과는 연결한 AI 앱에도 전달됩니다. 앱의 데이터 처리 설정을 확인한 뒤 필요한 도구만 등록하세요.

## 검증 범위

앱별 등록 예시는 공식 문서를 참고했습니다. 자동 테스트에서는 MCP Python SDK로 로컬 서버와 통신했습니다. 각 데스크톱 앱의 설치와 로그인 상태는 확인하지 않았습니다.
