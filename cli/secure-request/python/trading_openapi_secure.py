"""Command line entry point. Diagnostics are bounded JSON, without raw inputs."""

import getpass
import json
import secrets
import sys
import warnings
from pathlib import Path

from auth import Manager, account_status, preflight, profile_name
from build_info import show_version
from client import Https, execute, request
from limits import Limits
from preferences import SettingsError
from preferences import prepare as preferences
from protocol import MAX_INPUT, PRODUCTS, Failure, decode, encode, parse_jobs
from subscriptions import STREAM_OPTIONS, prepare
from vault import Vault

HELP = """trading-openapi-secure [--profile NAME] COMMAND
  --version | -V [--json]               버전과 빌드 기준일(KST) 표시
  config [show [--json]]                프로필별 요청 설정과 앱 키 관리
  --no-config COMMAND                   저장한 일반 설정 건너뛰기
  configure --product CODE [--replace]  Save credentials from a terminal
  status [--product CODE]               Inspect local accounts and token expiry
  token --product CODE [--force]        Reuse or issue a token, print metadata only
  forget --product CODE --yes           Remove one account and its cached token
  migrate --product CODE [--from-profile NAME] --yes  Assign a v0.1 key to a product
  stream --list [--product CODE]
  stream (--batch FILE | --channel NAME (--symbols A,B | --industry-codes A,B | --markets A,B))
         [--product CODE] [--seconds N] [--max-events N] [--no-reconnect] [--dry-run]
         Quote data on stdout, connection events on stderr. Both use JSON Lines.
  request (--url PATH --body FILE | --batch FILE)
          [--mode sync|async] [--jobs 1..10] [--format json|jsonl]
          [--product CODE] [--sign all|required] [--dry-run] [--allow-order]
Codes: 010 stocks, 210 domestic derivatives, 220 overseas derivatives.
Requests select the product by URL. The common account history route requires a code.
Use - for piped UTF-8 JSON. Defaults: profile default, sync, 4 async workers, json, all.
Orders require interactive confirmation. A successful HTTP response does not imply a fill."""

OPTIONS = {
    "stream": STREAM_OPTIONS,
    "configure": {"--replace"},
    "token": {"--force"},
    "status": set(),
    "forget": {"--yes"},
    "migrate": {"--yes", "--from-profile"},
    "request": {
        "--url",
        "--body",
        "--batch",
        "--mode",
        "--jobs",
        "--format",
        "--sign",
        "--dry-run",
        "--allow-order",
    },
}
FLAGS = {
    "--replace",
    "--force",
    "--yes",
    "--dry-run",
    "--allow-order",
    "--list",
    "--no-reconnect",
}


def parse_args(args):
    profile = "default"
    if args[:1] == ["--profile"] and len(args) >= 2:
        profile = profile_name(args[1])
        args = args[2:]
    if not args or args[0] not in OPTIONS:
        raise Failure("usage")
    command = args[0]
    options = {}
    i = 1
    while i < len(args):
        name = args[i]
        i += 1
        if name not in OPTIONS[command] | {"--product"} or name in options:
            raise Failure("usage")
        if name in FLAGS:
            options[name] = True
        elif i < len(args) and args[i] and not args[i].startswith("--"):
            options[name] = args[i]
            i += 1
        else:
            raise Failure("usage")
    if "--from-profile" in options:
        profile_name(options["--from-profile"])
    if "--product" in options and options["--product"] not in PRODUCTS:
        raise Failure("invalid_product")
    if command not in ("request", "status", "stream") and "--product" not in options:
        raise Failure("product_required")
    if command in ("forget", "migrate") and "--yes" not in options:
        raise Failure("confirmation_required")
    if command == "request":
        source = set(options) & {"--url", "--body", "--batch"}
        if source not in ({"--url", "--body"}, {"--batch"}):
            raise Failure("usage")
        for name, values in {
            "--mode": ["sync", "async"],
            "--format": ["json", "jsonl"],
            "--sign": ["all", "required"],
            "--jobs": [str(i) for i in range(1, 11)],
        }.items():
            if name in options and options[name] not in values:
                raise Failure("usage")
        if "--jobs" in options and options.get("--mode") != "async":
            raise Failure("usage")
    return profile, command, options


def read_input(path):
    try:
        if path == "-":
            if sys.stdin.isatty():
                raise Failure("pipe_required")
            raw = sys.stdin.buffer.read(MAX_INPUT + 1)
        else:
            with Path(path).open("rb") as stream:
                raw = stream.read(MAX_INPUT + 1)
    except OSError:
        raise Failure("input_unavailable") from None
    return raw


def read_jobs(options):
    path = options.get("--batch", options.get("--body"))
    jobs = parse_jobs(read_input(path), options.get("--url"), options.get("--product"))
    if path != "-" and any(decode(j.payload).get("account_password") for j in jobs):
        raise Failure("password_requires_pipe")
    return jobs


def terminal():
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise Failure("terminal_required")


def confirmation_body(job):
    """검증이 끝난 단일 객체에서 숫자 원문만 보존한다. 문자열은 터미널용으로 이스케이프한다."""
    class Number(str):
        pass

    fields = json.loads(job.payload, parse_int=Number, parse_float=Number)
    fields.pop("account_password", None)
    items = []
    for key, value in sorted(fields.items()):
        if not isinstance(value, str):
            raise Failure("invalid_field")
        text = value if isinstance(value, Number) else json.dumps(value)
        items.append(f"{json.dumps(key)}: {text}")
    return "{" + ", ".join(items) + "}"


def confirm(profile, jobs):
    if not sys.stderr.isatty():
        raise Failure("terminal_required")
    for job in jobs:
        if job.order:
            print(
                f"[{profile} / {job.product} #{job.index}] {job.path}",
                confirmation_body(job),
                file=sys.stderr,
            )
    # @rule 확인 문구는 실행마다 새로 만들고 비밀번호나 주문 본문에서 파생하지 않는다.
    phrase = "SEND " + secrets.token_hex(5)
    print(
        f"Submit the orders above? Type {phrase} to proceed.",
        file=sys.stderr,
        flush=True,
    )
    try:
        with open(
            "CONIN$" if sys.platform == "win32" else "/dev/tty", "r", encoding="ascii"
        ) as tty:
            if not tty.isatty():
                raise Failure("terminal_required")
            if tty.readline(64).rstrip("\r\n") != phrase:
                raise Failure("cancelled")
    except (OSError, UnicodeError):
        raise Failure("terminal_required") from None


def output(data):
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


def main(args):
    if show_version(args):
        return 0
    if args in (["-h"], ["--help"], ["request", "--help"], ["stream", "--help"]):
        print(HELP)
        return 0
    if args[:1] == ["--no-config"]:
        args = args[1:]
    else:
        pos = 2 if args[:1] == ["--profile"] and len(args) > 1 else 0
        selected = profile_name(args[1]) if pos else "default"
        command_args = args[pos:]
        if command_args == ["configure"]:
            command_args = ["config"]

        def edit(ui, code):
            from key_editor import edit_key

            return edit_key(ui, selected, code)

        try:
            expanded = preferences(command_args, selected, edit)
        except SettingsError as exc:
            raise Failure(exc.args[0]) from None
        if expanded is None:
            return 0
        args = args[:pos] + expanded
    profile, command, opts = parse_args(args)
    if command == "stream":
        plan = prepare(opts, read_input)
        if "--list" in opts or "--dry-run" in opts:
            output(encode(plan) + b"\n")
            return 0
        from stream import run_stream

        return run_stream(profile, opts, plan["connections"])
    if command != "request":
        vault, limits = Vault(), Limits()
        code = opts.get("--product")
        if command == "status" and not code:
            accounts = [
                account_status(Manager(profile, vault, limits, None, product=p))
                for p in PRODUCTS
            ]
            legacy = vault.read("p-" + profile) is not None
            output(
                encode(
                    {
                        "ok": True,
                        "profile": profile,
                        "accounts": accounts,
                        "migration_required": legacy,
                    }
                )
                + b"\n"
            )
            return 0
        manager = Manager(
            profile,
            vault,
            limits,
            Https() if command == "token" else None,
            product=code,
        )
        if command == "configure":
            terminal()
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                key = getpass.getpass(f"[{profile} / {code}] App Key: ")
                secret = getpass.getpass("App Secret: ")
            result = manager.configure(key, secret, "--replace" in opts)
        elif command == "token":
            result = manager.token("--force" in opts)
        elif command == "status":
            result = account_status(manager)
        elif command == "migrate":
            result = manager.migrate(opts.get("--from-profile"))
        else:
            result = manager.forget()
        output(encode(result) + b"\n")
        return 0

    jobs = read_jobs(opts)
    sign = opts.get("--sign", "all")
    workers = int(opts.get("--jobs", "4")) if opts.get("--mode") == "async" else 1
    ordered = opts.get("--format", "json") == "json"
    array = ordered and "--batch" in opts
    dry = "--dry-run" in opts
    if not dry:
        orders = any(job.order for job in jobs)
        if orders and "--allow-order" not in opts:
            raise Failure("order_blocked")
        vault, limits, post = Vault(), Limits(), Https()
        managers = {
            p: Manager(profile, vault, limits, post, product=p)
            for p in {j.product for j in jobs}
        }
        active = preflight(managers, jobs)
        if orders:
            confirm(profile, jobs)

    def run(job):
        return job.preview(sign) if dry else request(active[job.product], job, sign)

    failed = False
    started = False
    try:
        for row in execute(jobs, run, workers, ordered):
            failed |= not row["ok"]
            data = encode(row)
            if array:
                output((b"," if started else b"[") + data)
                started = True
            else:
                output(data + b"\n")
    except OSError:
        raise
    except Exception as exc:
        if not started:
            raise
        # 이미 출력한 결과는 보존한다. 메모리 오류 시 추가 직렬화를 피한다.
        if isinstance(exc, Failure):
            error = encode({"ok": False, "error": exc.code, "index": exc.index})
            output(b"," + error + b"]\n")
        else:
            output(b',{"ok":false,"error":"local_error","index":null}]\n')
        return 2
    if started:
        output(b"]\n")
    return int(failed)


if __name__ == "__main__":
    position = 2 if sys.argv[1:2] == ["--no-config"] else 1
    if sys.argv[position : position + 1] == ["--profile"]:
        position += 2
    if sys.argv[position : position + 1] == ["--no-config"]:
        position += 1
    error_out = (
        sys.stderr.buffer
        if sys.argv[position : position + 1] == ["stream"]
        else sys.stdout.buffer
    )
    try:
        sys.exit(main(sys.argv[1:]))
    except Failure as exc:
        error_out.write(
            encode({"ok": False, "error": exc.code, "index": exc.index}) + b"\n"
        )
        sys.exit(2)
    except KeyboardInterrupt:
        sys.exit(130)
    except BrokenPipeError:
        sys.exit(1)
    except Exception:
        error_out.write(b'{"ok":false,"error":"local_error","index":null}\n')
        sys.exit(2)
