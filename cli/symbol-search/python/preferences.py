"""Independent terminal settings. Keep the three copies identical (tools/check_settings.py)."""

import contextlib
import json
import os
import shutil
import stat
import sys
import tempfile
import unicodedata
from pathlib import Path

MAX_BYTES = 16_384
HELP = """config          방향키로 설정을 바꾸고 S로 변경 내용을 확인합니다.
config show     현재 설정을 읽습니다. --json을 붙이면 프로그램에서 읽을 수 있습니다.
--no-config     명령 앞에 붙이면 저장한 기본값을 한 번만 건너뜁니다.
CLI에서 직접 지정한 옵션을 우선합니다. Esc는 저장하지 않고 돌아갑니다."""


class SettingsError(Exception):
    """Only the fixed error code is safe for diagnostics."""


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def regular(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or getattr(info, "st_file_attributes", 0) & 1024
    ):
        raise SettingsError("unsafe_settings")
    return True


class Store:
    def __init__(self, schema, profile=None):
        self.schema = schema
        self.profile = profile
        self.tool = schema["tool"]
        # 명령 이름이 바뀌어도 기존 프로필의 파일 이름과 내부 식별자는 유지한다.
        self.storage_id = schema.get("storage_id", self.tool)
        # @rule 프로필은 호출자가 검증했다. 명령행 프로필을 다른 계좌로 자동 변경하지 않는다.
        filename = self.storage_id + ("." + profile if profile else "") + ".json"
        home = Path.home()
        if not home.is_absolute():
            raise SettingsError("settings_io")
        self.path = home / ".hana-cli" / filename
        self.fields = {
            row["id"]: row
            for tab in schema["tabs"]
            for row in tab["rows"]
            if "choices" in row
        }
        self.defaults = {key: row["choices"][0][0] for key, row in self.fields.items()}

    def load(self):
        try:
            info = self.path.parent.lstat()
        except FileNotFoundError:
            return None
        if (
            not stat.S_ISDIR(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & 1024
        ):
            raise SettingsError("unsafe_settings")
        if not regular(self.path):
            return None
        with self.path.open("rb") as f:
            raw = f.read(MAX_BYTES + 1)
        try:
            if len(raw) > MAX_BYTES:
                raise ValueError
            data = json.loads(raw.decode("utf8"), object_pairs_hook=unique)
            if (
                not isinstance(data, dict)
                or set(data) != {"tool", "version", "values"}
                or data["tool"] != self.storage_id
                or type(data["version"]) is not int
                or data["version"] != 1
            ):
                raise ValueError
            vals = data["values"]
            if not isinstance(vals, dict) or set(vals) != set(self.fields):
                raise ValueError
            for key, value in vals.items():
                if value not in [x[0] for x in self.fields[key]["choices"]]:
                    raise ValueError
            return vals
        except (ValueError, TypeError, RecursionError):
            raise SettingsError("invalid_settings") from None

    def document(self, values):
        return {"version": 1, "tool": self.storage_id, "values": values}

    def save(self, base, values):
        # @rule 허용된 일반 옵션만 임시 파일에 기록한다. 마지막 저장 이후 바뀐 파일은 덮어쓰지 않는다.
        directory = self.path.parent
        directory.mkdir(mode=0o700, exist_ok=True)
        info = directory.lstat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & 1024
        ):
            raise SettingsError("unsafe_settings")
        guard = self.path.with_suffix(".lock")
        regular(guard)
        with guard.open("a+b") as lock:
            try:
                if os.name == "nt":
                    import msvcrt

                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise SettingsError("settings_busy") from None
            if self.load() != base:
                raise SettingsError("settings_changed")
            raw = (
                json.dumps(self.document(values), indent=2, sort_keys=True) + "\n"
            ).encode()
            path = None
            try:
                with tempfile.NamedTemporaryFile(
                    dir=directory, prefix=".write-", delete=False
                ) as tmp:
                    path = Path(tmp.name)
                    tmp.write(raw)
                    tmp.flush()
                    os.fsync(tmp.fileno())
                os.replace(path, self.path)
                path = None
            finally:
                # 디스크가 가득 차면 close도 실패할 수 있어 닫기 바깥에서 정리한다.
                if path is not None:
                    path.unlink(missing_ok=True)

    def apply(self, argv, values):
        # @edge 보관된 값은 미리 정의한 옵션의 기본값으로만 쓴다. 명령·주문 승인·입력 경로는 저장하지 않는다.
        args = argv.copy()
        if args[0] == "stream" and "--list" in args:
            return args
        for key, row in self.fields.items():
            value = values[key]
            flag = row["option"]
            if (
                args[0] not in row["commands"]
                or flag in args
                or value == self.defaults[key]
            ):
                continue
            if key == "jobs" and (
                "--mode" not in args
                or args[args.index("--mode") + 1 :][:1] != ["async"]
            ):
                continue
            args.append(flag)
            if row.get("mode") != "flag":
                args.append(value)
        return args

    def show(self, source, as_json):
        values = source or self.defaults
        if as_json:
            result = dict(self.document(values), tool=self.tool, saved=source is not None)
            if self.profile:
                result["profile"] = self.profile
            print(json.dumps(result, ensure_ascii=False))
        else:
            print(self.tool + "  ~/" + self.path.parent.name + "/" + self.path.name)
            for k, row in self.fields.items():
                print("  " + row["label"] + "  " + dict(row["choices"])[values[k]])


def width(text):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def fit(text, n):
    if width(text) <= n:
        return text
    out = ""
    for ch in text:
        if width(out) + width(ch) > n - 1:
            break
        out += ch
    return out + "…"


def split(text, n):
    result = []
    while width(text) > n:
        if result:
            return [*result, fit(text, n)]
        line = ""
        for ch in text:
            if width(line) + width(ch) > n:
                break
            line += ch
        j = line.rfind(" ")
        if j > 0 and width(line[:j]) > n // 2:
            line = line[:j]
        result.append(line)
        text = text[len(line) :].lstrip()
    return [*result, text]


@contextlib.contextmanager
def raw_keys():
    if os.name == "nt":
        import ctypes
        import msvcrt
        import time

        kernel = ctypes.WinDLL("kernel32")
        handle = ctypes.c_void_p(msvcrt.get_osfhandle(sys.stdout.fileno()))
        old = ctypes.c_ulong()
        if not kernel.GetConsoleMode(
            handle, ctypes.byref(old)
        ) or not kernel.SetConsoleMode(handle, old.value | 4):
            raise SettingsError("terminal_unavailable")

        def read():
            size = shutil.get_terminal_size()
            while not msvcrt.kbhit():
                time.sleep(0.03)
                if size != shutil.get_terminal_size():
                    return "resize"
            ch = msvcrt.getwch()
            if ch in ("\0", "\xe0"):
                return {
                    "H": "up",
                    "P": "down",
                    "K": "left",
                    "M": "right",
                    "G": "home",
                    "O": "end",
                    "\x0f": "backtab",
                }.get(msvcrt.getwch(), "")
            return ch

        try:
            yield read
        finally:
            kernel.SetConsoleMode(handle, old.value)
    else:
        import select
        import termios
        import tty

        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        pending = []

        def read():
            size = shutil.get_terminal_size()
            while not pending and not select.select([fd], [], [], 0.15)[0]:
                if size != shutil.get_terminal_size():
                    return "resize"
            b = pending.pop() if pending else os.read(fd, 1)
            if not b:
                return "\x04"
            if b != b"\x1b":
                return b.decode("ascii", "ignore")
            if not select.select([fd], [], [], 0.05)[0]:
                return "\x1b"
            starter = os.read(fd, 1)
            if starter not in (b"[", b"O"):
                pending.append(starter)
                return "\x1b"
            for _ in range(10):
                if not select.select([fd], [], [], 0.05)[0]:
                    break
                c = os.read(fd, 1)
                if c.isalpha() or c == b"~":
                    return {
                        b"A": "up",
                        b"B": "down",
                        b"C": "right",
                        b"D": "left",
                        b"H": "home",
                        b"F": "end",
                        b"Z": "backtab",
                    }.get(c, "")
            return ""

        try:
            tty.setraw(fd)
            yield read
        finally:
            termios.tcsetattr(fd, termios.TCSAFLUSH, old)


@contextlib.contextmanager
def screen():
    if (
        not sys.stdin.isatty()
        or not sys.stdout.isatty()
        or os.environ.get("TERM") == "dumb"
    ):
        raise SettingsError("terminal_required")
    with raw_keys() as reader:
        try:
            print("\x1b[?1049h\x1b[?25l", end="", flush=True)
            yield Screen(reader)
        finally:
            print("\x1b[0m\x1b[?25h\x1b[?1049l", end="", flush=True)


class Screen:
    def __init__(self, read):
        self.read = read
        self.color = "NO_COLOR" not in os.environ

    def key(self):
        while True:
            c = self.read()
            if c in ("\x03", "\x04"):
                raise KeyboardInterrupt
            if c == "\x1b":
                return "esc"
            size = shutil.get_terminal_size()
            if c == "resize" or size.columns >= 34 and size.lines >= 9:
                return {
                    "\r": "enter",
                    "\n": "enter",
                    "\t": "tab",
                    "\b": "back",
                    "\x7f": "back",
                }.get(c, c)

    def paint(self, text, style=""):
        if not self.color or not style:
            return text
        return f"\x1b[{style}m{text}\x1b[0m"

    def columns(self):
        return max(1, min(shutil.get_terminal_size().columns - 3, 88))

    def draw(self, title, sub, rows, index, hint, footer):
        size = shutil.get_terminal_size()
        w = max(1, min(size.columns - 3, 88))
        height = max(1, size.lines - 1)
        if w < 31 or height < 8:
            lines = [fit("창을 넓혀 주세요", w), fit("Esc 취소", w)]
        else:
            tips = (
                split(hint, w)[:2] if height >= 11 else ([fit(hint, w)] if hint else [])
            )
            help_lines = split(footer, w)[:2] if height >= 9 else [fit(footer, w)]
            slots = max(1, height - 5 - len(tips) - len(help_lines))
            start = max(0, min(index - slots // 2, len(rows) - slots))
            bar = self.paint("─" * w, "2")
            lines = [
                self.paint(fit(title, w), "1;36"),
                self.paint(fit(sub, w), "1"),
                bar,
            ]
            for n, (key, value) in enumerate(rows[start : start + slots], start):
                focus = n == index
                right = fit(value, max(w // 2, w - width(key) - 4))
                left = fit(("› " if focus else "  ") + key, w - width(right) - 2)
                label = left + " " * (w - width(left) - width(right) - 1) + right + " "
                lines.append(self.paint(label, "1;30;46" if focus else ""))
            lines.extend(
                [""]
                * max(0, min(height - 2 - len(tips) - len(help_lines) - len(lines), 1))
            )
            lines.extend(
                [
                    bar,
                    *[self.paint(t, "2") for t in tips],
                    *[self.paint(t, "36") for t in help_lines],
                ]
            )
        print(
            "\x1b[H"
            + "\r\n".join("\x1b[2K " + line for line in lines[:height])
            + "\x1b[J",
            end="",
            flush=True,
        )


def edit(ui, store, source, action):
    opened = source or store.defaults
    values = opened.copy()
    tabs = store.schema["tabs"]
    tab = selected = 0
    title = store.tool + "  ·  " + store.schema["title"] + " 환경설정"
    if store.profile:
        title += "  ·  " + store.profile
    notice = ""
    while True:
        rows = tabs[tab]["rows"]
        row = rows[selected]
        current = row["id"]
        changes = [k for k in values if values[k] != opened[k]]
        header = "    ".join(
            ("[" + t["label"] + "]" if n == tab else t["label"])
            for n, t in enumerate(tabs)
        )
        change_count = f"    변경 {len(changes)}건" if changes else ""
        if width(header + change_count) > ui.columns():
            header = f"[{tabs[tab]['label']}] {tab + 1}/{len(tabs)}"
        header += change_count
        labels = []
        for r in rows:
            k = r["id"]
            right = dict(r["choices"])[values[k]] if "choices" in r else "상태 확인 ›"
            labels.append((r["label"], ("* " if k in changes else "") + right))
        tabs_help = "  Tab 탭" if len(tabs) > 1 else ""
        footer = (
            "↑↓ 이동  ←→ 변경  Enter 선택" + tabs_help + "  S 저장  R 기본값  Esc 취소"
        )
        if ui.columns() < 45:
            footer = "↑↓ ←→ Enter" + tabs_help + "  S 저장  R 기본값  Esc 취소"
        ui.draw(
            title,
            header,
            labels,
            selected,
            notice or row["hint"],
            footer,
        )
        notice = ""
        key = ui.key().lower()
        if key in ("esc", "q"):
            return False
        if key in ("tab", "backtab"):
            tab = (tab + (-1 if key == "backtab" else 1)) % len(tabs)
            selected = 0
        elif key in ("up", "k", "down", "j"):
            selected = (selected + (-1 if key in ("up", "k") else 1)) % len(rows)
        elif key in ("home", "end"):
            selected = 0 if key == "home" else len(rows) - 1
        elif key == "r":
            values = store.defaults.copy()
            notice = "일반 설정을 기본값으로 바꿨습니다. S로 확인한 뒤 저장하세요."
        elif key == "s":
            if not changes:
                notice = "저장할 변경 사항이 없습니다."
                continue
            review = []
            for k in changes:
                desc = store.fields[k]
                names = dict(desc["choices"])
                review.append(
                    (desc["label"], names[opened[k]] + " → " + names[values[k]])
                )
            cursor = 0
            while True:
                ui.draw(
                    title,
                    "저장 전 확인",
                    review,
                    cursor,
                    review[cursor][1]
                    if width(review[cursor][1]) > ui.columns() // 2
                    else "~/.hana-cli/" + store.path.name,
                    "↑↓ 확인  Enter 저장  Esc 돌아가기",
                )
                accept = ui.key()
                if accept == "enter":
                    store.save(source, values)
                    return True
                if accept in ("esc", "q"):
                    break
                if accept in ("up", "down"):
                    cursor = (cursor + (1 if accept == "down" else -1)) % len(review)
        elif key in ("left", "right", "h", "l", " ", "enter"):
            if "choices" not in row:
                if key == "enter" and action:
                    notice = action(ui, current)
                continue
            items = row["choices"]
            pos = next(i for i, v in enumerate(items) if v[0] == values[current])
            if key != "enter":
                values[current] = items[
                    (pos + (-1 if key in ("left", "h") else 1)) % len(items)
                ][0]
                continue
            while True:
                options = [
                    (v[1], "현재" if v[0] == values[current] else "") for v in items
                ]
                ui.draw(
                    title,
                    row["label"],
                    options,
                    pos,
                    row["hint"],
                    "↑↓ 이동  Enter 적용  Esc 돌아가기",
                )
                choice = ui.key()
                if choice == "enter":
                    values[current] = items[pos][0]
                    break
                if choice in ("esc", "q"):
                    break
                if choice in ("up", "k", "down", "j"):
                    pos = (pos + (-1 if choice in ("up", "k") else 1)) % len(items)


def prepare(args, profile=None, action=None):
    if not args:
        return args
    if args[0] == "--no-config":
        return args[1:]
    config = args[0] in ("config", "/config")
    if not config and any(k in args for k in ("-h", "--help")):
        return args
    if config and args[1:] in (["-h"], ["--help"]):
        print(HELP)
        return None
    if not config and args[0] not in (
        "stream",
        "request",
        "search",
        "preview",
        "update",
        "status",
        "list",
        "describe",
        "check",
    ):
        return args
    try:
        schema = json.loads(
            (Path(__file__).resolve().parents[1] / "config.schema.json").read_bytes()
        )
        store = Store(schema, profile)
        if not config and not any(
            args[0] in r["commands"] for r in store.fields.values()
        ):
            return args
        source = store.load()
        if not config:
            return store.apply(args, source) if source else args
        if args[1:] in (["show"], ["show", "--json"], ["--json"]):
            store.show(source, "--json" in args)
            return None
        if len(args) != 1:
            raise SettingsError("usage")
        with screen() as ui:
            saved = edit(ui, store, source, action)
        if saved:
            print("설정을 저장했습니다.")
        return None
    except (OSError, RuntimeError):
        raise SettingsError("settings_io") from None
