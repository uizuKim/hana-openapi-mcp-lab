"""Run the independent CLI and stdio checks from one checkout. No Hana calls."""

import argparse
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read_json(path):
    return json.loads(path.read_text("utf-8"))


async def check_sdk(tool, commands, example, expected):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    results = []
    for command in commands:
        server = StdioServerParameters(command=command[0], args=[*command[1:], "--mcp"])
        async with stdio_client(server) as (reader, writer):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                listed = await session.list_tools()
                assert [t.name for t in listed.tools] == [tool["name"]]
                assert listed.tools[0].inputSchema == tool["inputSchema"]
                answer = await session.call_tool(tool["name"], {})
                assert (
                    not answer.isError
                    and answer.structuredContent["source"] == "sample"
                )
                assert json.loads(answer.content[0].text) == answer.structuredContent
                results.append(answer.structuredContent)
                replay = await session.call_tool(tool["name"], example)
                assert not replay.isError and replay.structuredContent == expected
                assert json.loads(replay.content[0].text) == expected
                rejected = await session.call_tool(tool["name"], {"extra": True})
                assert rejected.isError
                assert rejected.structuredContent == {"error": "unknown_argument"}
    assert results[0] == results[1]


def check_guard(command, args, expected, env):
    # @edge 실제 토큰이 없는 자식에서만 명시적인 실서버 옵션을 시험한다.
    result = subprocess.run(
        [*command, "--allow-live", "--input", "-"],
        env=env,
        input=json.dumps(args).encode(),
        capture_output=True,
        timeout=15,
    )
    assert result.returncode == 1
    assert json.loads(result.stdout) == {"error": expected}
    assert not result.stderr


def check_module(path, opts, env):
    tool = read_json(path / "contract.json")["tool"]
    target = Path(env["CARGO_TARGET_DIR"])
    suffix = ".exe" if os.name == "nt" else ""
    rust = target / "release" / (tool["name"].replace("_", "-") + suffix)
    if not opts.skip_build:
        flags = ["--offline"] if opts.offline else []
        subprocess.run(
            [
                "cargo",
                "build",
                "--quiet",
                "--locked",
                "--release",
                *flags,
                "--manifest-path",
                "rust/Cargo.toml",
            ],
            cwd=path,
            env=env,
            check=True,
        )
    subprocess.run(
        [sys.executable, "-B", "tests/check.py"],
        cwd=path,
        env=env,
        check=True,
        timeout=180,
    )
    commands = [[sys.executable, "-B", str(path / "python/main.py")], [str(rust)]]
    example = read_json(path / "example.json")
    assert not example.get("live")
    outputs = [
        json.loads(
            subprocess.check_output(
                [*cmd, "--input", "example.json"], cwd=path, env=env, timeout=15
            )
        )
        for cmd in commands
    ]
    assert outputs[0] == outputs[1]
    assert outputs[0]["source"] == ("replay" if "data" in example else "sample")
    if "live" in tool["inputSchema"]["properties"]:
        for cmd in commands:
            check_guard(cmd, {"live": True}, "missing_token", env)
            check_guard(cmd, {"live": True, "data": {}}, "live_disabled_or_mixed", env)
    if opts.sdk:
        asyncio.run(
            asyncio.wait_for(check_sdk(tool, commands, example, outputs[0]), timeout=45)
        )
        print(tool["name"], "MCP SDK OK", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "numbers", nargs="*", type=int, help="Module numbers. Default is all 20."
    )
    parser.add_argument(
        "--sdk",
        action="store_true",
        help="Also test each server with the Python MCP SDK.",
    )
    parser.add_argument(
        "--offline", action="store_true", help="Use Cargo's local crate cache."
    )
    parser.add_argument(
        "--skip-build", action="store_true", help="Use existing release binaries."
    )
    opts = parser.parse_args()
    if not __debug__ or os.environ.get("PYTHONOPTIMIZE"):
        parser.error(
            "Run without Python optimization so all test assertions are active."
        )
    modules = {
        int(p.name[:2]): p for p in sorted(ROOT.glob("[0-9][0-9]-*")) if p.is_dir()
    }
    selected = list(dict.fromkeys(opts.numbers or range(1, 21)))
    missing = set(selected) - modules.keys()
    if missing:
        parser.error(f"Missing modules {sorted(missing)}")
    # @rule SDK와 자식 프로세스에 실제 액세스 토큰을 전달하지 않는다.
    for key in list(os.environ):
        if key.upper().startswith("HANA_"):
            del os.environ[key]
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    env["CARGO_TARGET_DIR"] = str(
        Path(env.get("CARGO_TARGET_DIR", ROOT / "target")).resolve()
    )
    for n in selected:
        check_module(modules[n], opts, env)
    print(len(selected), "modules passed")


if __name__ == "__main__":
    main()
