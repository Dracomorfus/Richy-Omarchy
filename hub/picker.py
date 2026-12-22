"""Interactive Hub command center and project settings."""

import os
import queue
import shutil
import sys
import threading
import time
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime

from .client import Project, workspace
from .files import Problem, require, slug
from .library import Library, approve, chain, status, title
from .session import Bookmarks, check_model, interact

RESET = "\033[0m"
TEXT = "\033[38;5;255m"
DIM = "\033[38;5;246m"
MINT = "\033[38;5;116m"
GOLD = "\033[38;5;222m"
SEL = "\033[48;5;24;38;5;231;1m"
BOLD = "\033[1m"


def clean(value):
    return "".join(c if c.isprintable() else " " for c in str(value))


def cell_width(c):
    return 2 if unicodedata.east_asian_width(c) in "WF" else int(not unicodedata.combining(c))


def fit(value, width, pad=False):
    size = 0
    out = []
    for c in clean(value):
        cells = cell_width(c)
        if size + cells > width:
            if out:
                out[-1] = "…"
            break
        size += cells
        out.append(c)
    return "".join(out) + (" " * max(width - size, 0) if pad else "")


@dataclass
class Row:
    value: object
    title: str
    meta: str = ""
    detail: str = ""
    pinned: bool = False


class Menu:
    def __init__(self, tabs, title="Sessions", status="", message="", actions=False):
        self.tabs = tabs
        self.title = title
        self.status = status
        self.message = message
        self.actions = actions
        self.tab = self.pos = 0
        self.query = ""
        self.search = False
        self.page = 8
        self.poll = None

    def visible(self):
        rows = self.tabs[self.tab][1]
        terms = self.query.casefold().split()
        return [
            r
            for r in rows
            if all(
                t in (r.title + " " + r.meta + " " + r.detail + " " + getattr(r, "extra", "")).casefold()
                for t in terms
            )
        ]

    def current(self):
        rows = self.visible()
        self.pos = min(self.pos, max(0, len(rows) - 1))
        return rows[self.pos] if rows else None

    def key(self, key):
        if key == "interrupt":
            return "back", None
        if key == "esc" and (self.search or self.query):
            self.query = ""
            self.search = False
            self.pos = 0
        elif key == "esc" or (not self.search and key == "q"):
            return "back", None
        elif key in ("right", "tab", "left", "backtab") and len(self.tabs) > 1:
            self.tab = (self.tab + (-1 if key in ("left", "backtab") else 1)) % len(self.tabs)
            self.pos = 0
            self.query = ""
            self.search = False
        elif key == "enter":
            if self.current():
                return "open", self.current().value
        elif key in ("up", "down", "home", "end", "pgup", "pgdn"):
            n = max(1, len(self.visible()))
            self.pos = {
                "up": (self.pos - 1) % n,
                "down": (self.pos + 1) % n,
                "home": 0,
                "end": n - 1,
                "pgup": max(0, self.pos - self.page),
                "pgdn": min(n - 1, self.pos + self.page),
            }[key]
        elif self.search:
            if key == "erase":
                self.query = self.query[:-1]
            elif key == "clear":
                self.query = ""
            elif len(key) == 1 and key.isprintable() and len(self.query) < 72:
                self.query += key
            self.pos = 0
        elif key == "/":
            self.search = True
        elif self.actions and key in (" ", "f2", "r", "n", "v"):
            return key, self.current().value if self.current() else None


def render(menu, width, height):
    if hasattr(menu, "frame"):
        return menu.frame(width, height)
    width = max(1, width - 1)
    if width < 36 or height < 12:
        return fit("Enlarge terminal or press Esc", width)
    w = min(width - 4, 108)
    pad = " " * ((width - w) // 2)
    rows = menu.visible()
    active = menu.current()
    menu.page = max(1, height - 12)
    offset = max(0, min(menu.pos - menu.page // 2, len(rows) - menu.page))
    lines = []

    def line(body):
        lines.append(pad + body + RESET)

    line("")
    name = " RICHY  /  " + menu.title
    line(
        MINT
        + BOLD
        + fit(name, w // 2, True)
        + RESET
        + DIM
        + fit(menu.status, w - w // 2).rjust(w - w // 2)
    )
    line(DIM + "─" * w)
    if len(menu.tabs) > 1:
        line(
            "".join(
                (MINT + BOLD if i == menu.tab else DIM)
                + " "
                + label
                + ("  " if w < 48 else "   ")
                + RESET
                for i, (label, _) in enumerate(menu.tabs)
            )
        )
    else:
        line(GOLD + fit(" " + menu.tabs[0][0], w))
    count = f"{menu.pos + 1 if active else 0} / {len(rows)}"
    hint = (" / " + menu.query + "▏") if menu.search else " / Search"
    line((TEXT if menu.search else DIM) + fit(hint, w - len(count) - 1, True) + DIM + count)
    line("")
    for r in rows[offset : offset + menu.page]:
        picked = r is active
        mark = (" › " if picked else "   ") + ("★ " if r.pinned else "  ")
        right = min(38, w // 2) if r.meta else 0
        label = fit(r.title, w - right - 6, True)
        meta = fit(r.meta, right).rjust(right)
        line(
            (SEL if picked else GOLD if r.pinned else TEXT)
            + mark
            + label
            + ("" if picked else DIM)
            + meta
            + " "
        )
    if not rows:
        line(
            DIM
            + fit(
                "   Connecting to Hub…"
                if menu.status == "Connecting…"
                else "   No matches. Esc clears the search."
                if menu.query
                else "   Nothing here yet.",
                w,
            )
        )
    while len(lines) < height - 6:
        line("")
    line(DIM + "─" * w)
    line(MINT + fit(" " + (active.detail if active else "Use the arrow keys to browse."), w))
    tip = ""
    if menu.actions:
        saved = active and isinstance(active.value, tuple) and active.value[0] == "session"
        tip = (
            " Space Pin   F2 Rename   N New project   R Refresh"
            if saved
            else " N New project   R Refresh   V Sync vault"
        )
    if menu.search:
        tip = " Type to filter   Backspace Delete   Esc Clear"
    line((GOLD if menu.message else DIM) + fit(menu.message or tip, w))
    helptext = " ↑↓ Move    Enter Open    Esc Back"
    if w >= 59 and len(menu.tabs) > 1:
        helptext = " ↑↓ Move    ←→ Tabs    Enter Open    Esc Back    Q Close"
    line(TEXT + fit(helptext, w))
    return "\r\n".join(lines)


KEYS = {
    "\r": "enter",
    "\n": "enter",
    "\t": "tab",
    "\x03": "interrupt",
    "\x04": "interrupt",
    "\x1b": "esc",
    "\x7f": "erase",
    "\b": "erase",
    "\x15": "clear",
}
ESCAPES = {
    "[A": "up",
    "[B": "down",
    "[C": "right",
    "[D": "left",
    "OA": "up",
    "OB": "down",
    "OC": "right",
    "OD": "left",
    "[H": "home",
    "[F": "end",
    "OH": "home",
    "OF": "end",
    "[1~": "home",
    "[4~": "end",
    "[7~": "home",
    "[8~": "end",
    "[3~": "delete",
    "[200~": "paste_start",
    "[201~": "paste_end",
    "[5~": "pgup",
    "[6~": "pgdn",
    "[Z": "backtab",
    "OQ": "f2",
    "[12~": "f2",
    "[[B": "f2",
}


def read_key():
    if os.name == "nt":
        import msvcrt

        if not msvcrt.kbhit():
            time.sleep(0.05)
            return None
        c = msvcrt.getwch()
        if c in ("\0", "\xe0"):
            return {
                "H": "up",
                "P": "down",
                "K": "left",
                "M": "right",
                "G": "home",
                "O": "end",
                "I": "pgup",
                "Q": "pgdn",
                "S": "delete",
                "<": "f2",
                "\x0f": "backtab",
            }.get(msvcrt.getwch(), "unknown")
    else:
        import select

        fd = sys.stdin.fileno()
        if not select.select([fd], [], [], 0.5)[0]:
            return None
        raw = os.read(fd, 1)
        if not raw:
            raise EOFError
        if raw == b"\x1b":
            seq = ""
            while len(seq) < 10 and select.select([fd], [], [], 0.07)[0]:
                b = os.read(fd, 1)
                if not b:
                    break
                seq += b.decode("ascii", "replace")
                if seq in ESCAPES:
                    return ESCAPES[seq]
                # Consume the entire CSI event, even for an unsupported function key.
                if not any(k.startswith(seq) for k in ESCAPES):
                    if not seq.startswith("[") or "@" <= seq[-1] <= "~":
                        break
            return "unknown" if seq else "esc"
        if raw[0] >= 192:
            for _ in range(1 + (raw[0] >= 224) + (raw[0] >= 240)):
                if not select.select([fd], [], [], 0.07)[0]:
                    break
                raw += os.read(fd, 1)
        c = raw.decode("utf-8", "replace")
    return KEYS.get(c, c)


def supported():
    if (
        not (sys.stdin and sys.stdout and sys.stdin.isatty() and sys.stdout.isatty())
        or os.getenv("TERM") == "dumb"
    ):
        return False
    if os.name != "nt":
        return True
    # Windows Terminal can inherit a legacy console mode even when WT_SESSION is set.
    import ctypes
    import msvcrt

    handle = ctypes.c_void_p(msvcrt.get_osfhandle(sys.stdout.fileno()))
    mode = ctypes.c_ulong()
    api = ctypes.windll.kernel32
    return bool(
        api.GetConsoleMode(handle, ctypes.byref(mode))
        and (mode.value & 4 or api.SetConsoleMode(handle, mode.value | 4))
    )


@contextmanager
def keyboard():
    """Use the same terminal mode in the picker and its text fields."""
    if os.name == "nt":
        yield
        return
    import termios
    import tty

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        yield
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def edit_line(chat, redraw=None):
    """A navigation event can leave an empty field. Only Enter submits text."""
    text = ""
    cursor = 0
    pasting = False
    pending = []
    cancel = "/center" if chat else ""
    while True:
        width = max(1, shutil.get_terminal_size((80, 24)).columns - 2)
        if text:
            hint = "Esc clear" if chat else "Esc cancel"
        else:
            hint = "Esc or arrows back" if chat else "Esc cancel"
        prefix = ("Chat  " if chat else "") + hint + "  › "
        if len(prefix) + 6 > width:
            prefix = "Esc › " if width > 12 else "› "
        space = max(1, width - len(prefix))
        start, used = cursor, 0
        while start > 0:
            cells = cell_width(text[start - 1])
            if used + cells >= space:
                break
            start -= 1
            used += cells
        tail = fit(text[cursor : cursor + space], space - used)
        print(
            "\r\033[2K"
            + MINT
            + prefix
            + RESET
            + text[start:cursor]
            + tail
            + "\r\033["
            + str(len(prefix) + used)
            + "C",
            end="",
            flush=True,
        )
        while True:
            key = read_key()
            if key is None:
                if (redraw is not None and redraw.is_set()) or max(
                    1, shutil.get_terminal_size((80, 24)).columns - 2
                ) != width:
                    if redraw is not None:
                        redraw.clear()
                    break
                continue
            if pasting:
                if key in ("interrupt", "esc"):
                    return cancel
                if key == "paste_end":
                    value = "".join(pending)
                    pending.clear()
                    text = text[:cursor] + value + text[cursor:]
                    cursor += len(value)
                    pasting = False
                    break
                if key in ("enter", "tab"):
                    pending.append(" ")
                elif len(key) == 1 and key.isprintable():
                    pending.append(key)
                continue
            if key == "paste_start":
                pasting = True
                continue
            break
        if key is None:
            continue
        if key == "interrupt" or (not text and key in ("up", "down", "left", "right", "esc")):
            return cancel
        if key == "esc" and not chat:
            return cancel
        if key in ("clear", "esc"):
            text, cursor = "", 0
        elif key == "enter":
            if text:
                print("\r\033[2K" + ("You › " if chat else "› ") + text, end="")
            return text
        elif key == "left":
            cursor = max(0, cursor - 1)
        elif key == "right":
            cursor = min(len(text), cursor + 1)
        elif key == "home":
            cursor = 0
        elif key == "end":
            cursor = len(text)
        elif key == "erase" and cursor:
            text = text[: cursor - 1] + text[cursor:]
            cursor -= 1
        elif key == "delete":
            text = text[:cursor] + text[cursor + 1 :]
        elif len(key) == 1 and key.isprintable():
            text = text[:cursor] + key + text[cursor:]
            cursor += 1


def read_line(prompt, *, chat=False, redraw=None):
    if not supported():
        return input(prompt)
    if not chat:
        print(clean(prompt).rstrip(" >"))
    with keyboard():
        try:
            print("\033[?2004h", end="", flush=True)
            return edit_line(chat, redraw)
        except KeyboardInterrupt:
            return "/center" if chat else ""
        finally:
            print("\033[?2004l" + RESET, flush=True)


@keyboard()
def choose(menu):
    try:
        print("\033[?1049h\033[?25l", end="", flush=True)
        previous = None
        while True:
            if menu.poll:
                menu.poll()
            frame = render(menu, *shutil.get_terminal_size((80, 24)))
            if frame != previous:
                print("\033[H\033[2J" + frame, end="", flush=True)
                previous = frame
            key = read_key()
            if key:
                action = menu.key(key)
                if action:
                    return action
    except KeyboardInterrupt:
        return "back", None
    finally:
        print(RESET + "\033[?25h\033[?1049l", end="", flush=True)


def select(title, caption, rows):
    return choose(Menu([(caption, rows)], title))[1]


def ago(stamp):
    if not stamp:
        return "Not seen"
    seconds = max(0, int(time.time() - stamp))
    if seconds < 60:
        return "Just now"
    if seconds < 3600:
        return f"{seconds // 60}m ago"
    if seconds < 86400:
        return f"{seconds // 3600}h ago"
    return f"{seconds // 86400}d ago"


def label(provider):
    return {"opencode": "OpenCode", "grok": "Grok", "codex": "Codex", "claude": "Claude"}[provider]


def policy(provider, auto):
    if provider in ("opencode", "grok"):
        return "Client rules"
    return "Auto review" if auto else "Manual review"


def checked_status(data):
    """Validate the whole snapshot before replacing a usable menu."""
    message = "Hub returned an invalid status. Press R to retry."
    require(
        isinstance(data, dict)
        and isinstance(data.get("projects"), dict)
        and isinstance(data.get("devices"), list),
        message,
    )
    require(slug(data.get("device")) == data["device"], message)
    for project, head in data["projects"].items():
        require(
            slug(project) == project
            and isinstance(head, dict)
            and type(head.get("rev")) is int
            and head["rev"] >= 0,
            message,
        )
        if head.get("writer") is not None:
            require(slug(head["writer"]) == head["writer"], message)
    for item in data["devices"]:
        require(
            isinstance(item, dict)
            and slug(item.get("name")) == item["name"]
            and type(item.get("recent")) is bool
            and "last_seen" in item,
            message,
        )
        stamp = item["last_seen"]
        require(stamp is None or (type(stamp) in (int, float) and 0 <= stamp < 2**40), message)
    return data


def rows(client, data, local):
    sessions = []
    if local:
        for window, (index, cmd) in local.get("windows", dict)().items():
            name = label(cmd) if cmd in ("codex", "claude", "opencode") else "window " + index
            sessions.append(
                Row(
                    ("window", window),
                    "Return to " + name,
                    "Running  ·  " + index,
                    "Switch to the running terminal without opening a new conversation.",
                )
            )
        sessions.append(
            Row(
                "local",
                "New local chat",
                label(local["provider"]),
                "Start in the Richy workspace using your saved launcher settings.",
            )
        )
        if local["provider"] == "codex":
            sessions.append(
                Row(
                    "resume",
                    "Resume local chat",
                    "Codex history",
                    "Choose a conversation in Codex's workspace picker.",
                )
            )
    projects = []
    devices = []
    recent = []
    for name, head in sorted(data.get("projects", {}).items()):
        if slug(name) != name:
            continue
        writer = head.get("writer")
        state = "Ready here" if head.get("owned") else "In use · " + writer if writer else "Available"
        item = Row(
            ("project", name),
            "Open " + name,
            f"{state}  ·  r{head['rev']}",
            "Right shows this project under Chats. Enter opens more options.",
        )
        projects.append(item)
        if (
            not (client.path / "local" / name / "state.json").is_file()
            or not (workspace() / name).is_dir()
        ):
            continue
        try:
            project = Project(client, name)
            if not project.state.get("approved"):
                continue
            for row in Bookmarks.saved(project):
                unit = "turn" if row["turns"] == 1 else "turns"
                at = row["at"] / 1e9
                title = row["title"] or name + "  ·  " + datetime.fromtimestamp(at).strftime(
                    "%b %d, %H:%M:%S"
                )
                caption = f"{name}   /   {row['model'] or 'Default model'}   /   {policy(row['provider'], row['auto'])}   /   {row['turns']} {unit}   /   {state}"
                item = Row(
                    ("session", name, row),
                    title,
                    label(row["provider"]) + "  ·  " + ago(at),
                    caption,
                    row["pinned"],
                )
                recent.append((row["pinned"], at, item))
        except (OSError, ValueError, Problem, OverflowError):
            continue
    # Init creates a local guide. A project only appears in server status
    # after its first claim, so cancelling setup must not hide the draft.
    if data.get("device"):
        for meta in sorted((client.path / "local").glob("*")):
            name = meta.name
            if name in data["projects"] or meta.is_symlink() or not meta.is_dir():
                continue
            try:
                if slug(name) != name:
                    continue
                folder = workspace() / name
                guide = folder / "CONTEXT.md"
                if folder.is_symlink() or guide.is_symlink() or not guide.is_file():
                    continue
            except (Problem, OSError):
                continue
            projects.append(
                Row(
                    ("project", name),
                    "Open " + name,
                    "Local draft",
                    "R reviews sync and readies this project. C creates a shared chat.",
                )
            )
    recent.sort(key=lambda r: r[:2], reverse=True)
    sessions = [item for pinned, _, item in recent if pinned] + sessions
    sessions.extend(item for pinned, _, item in recent if not pinned)
    sessions.extend(projects)
    projects = projects + [
        Row("new", "Create Hub project", "New", "Start with a project name and review eligible files.")
    ]
    if not sessions and data.get("device"):
        sessions.extend(projects)
    for d in data.get("devices", []):
        current = d["name"] == data["device"]
        busy = [p for p, h in data["projects"].items() if h.get("writer") == d["name"]]
        devices.append(
            Row(
                ("device", d["name"]),
                d["name"] + ("  ·  This device" if current else ""),
                ("Recent" if d["recent"] else "Away") + "  ·  " + ago(d["last_seen"]),
                "Writing   /   " + ", ".join(busy) if busy else "No active project claims",
            )
        )
    return [("Sessions", sessions), ("Projects", projects), ("Devices", devices)]


def settings(name, default):
    provider = default.get("provider", "codex")
    model = default.get("model")
    defaults = default.get("auto", {})
    auto = defaults.get(provider, False)
    cursor = 0
    while True:
        options = [
            Row(
                "launch",
                "Start session",
                label(provider),
                "Open chat. Esc or an arrow at an empty prompt returns to the menu.",
            ),
            Row("provider", "Provider", label(provider), "Choose a client installed on this device."),
            Row(
                "model", "Model", model or "Client default", "Use the client default or type a model ID."
            ),
            Row(
                "review",
                "Permissions",
                policy(provider, auto),
                "Hub uses the selected provider's native policy.",
            ),
        ]
        m = Menu(
            [("Session options", options)],
            name,
            "Guarded tools" if default.get("guarded") else "Native tools",
        )
        m.pos = cursor
        _, action = choose(m)
        cursor = m.pos
        if not action:
            return
        if action == "launch":
            check_model(provider, model)
            return provider, model, auto
        if action == "provider":
            names = (
                ("codex",)
                if "com.termux" in os.getenv("PREFIX", "")
                else ("codex", "claude", "opencode", "grok")
            )
            selected = select(
                name, "Provider", [Row(k, label(k), policy(k, defaults.get(k, False))) for k in names]
            )
            if selected and selected != provider:
                provider = selected
                model = default.get("model") if provider == default.get("provider") else None
                auto = defaults.get(provider, False)
        if action == "model":
            mode = select(
                name, "Model", [Row("default", "Client default"), Row("custom", "Enter model ID")]
            )
            if mode == "default":
                model = None
            if mode == "custom":
                value = read_line(
                    "Model ID (" + ("xai/grok-..." if provider == "grok" else "blank to keep") + ") > "
                ).strip()
                if value:
                    check_model(provider, value)
                    model = value
        if action == "review" and provider in ("codex", "claude"):
            mode = select(
                name, "Permissions", [Row("manual", "Manual review"), Row("auto", "Automatic review")]
            )
            if mode:
                auto = mode == "auto"
        elif action == "review":
            select(
                name,
                "Permissions",
                [Row("back", "OpenCode client rules", "Back", "Hub uses the CLI's own permissions.")],
            )


def create_chat(project, parent="", origin=None):
    """Save a confirmed title under the writer lock, before opening a provider."""
    label = read_line(
        "New shared chat · Enter readies the project and saves this title. "
        "Title and visible turns sync to paired devices on save or release. Esc cancels > "
    ).strip()
    if not label:
        return
    label = title(label)
    with project.exclusive():
        previous = status(project)
        if not approve(project, read_line):
            return
        head = project.acquire()
        try:
            book = Library(project)
            key = book.create("chat", label, parent, origin)
        except (Problem, OSError, ValueError):
            if not previous["mine"]:
                project.drop()
            raise
        return key, book.items, head


def project_menu(client, name, default, saved=None, shared=None, *, origin=None):
    project = Project(client, name)
    if saved:
        mode = "selected"
        options = saved["provider"], saved["model"], saved["auto"]
    elif shared:
        mode = "shared"
        options = settings(name, default)
        if not options:
            return
    else:
        mode = select(
            name,
            "Choose how to start",
            [
                Row(
                    "shared",
                    "New shared chat",
                    "All paired devices",
                    "Share visible turns with this project on save or release.",
                ),
                Row("new", "Device-only chat", "Local history", "Sync project documents only."),
                Row(
                    "resume",
                    "Resume latest",
                    "On this device",
                    "Match the provider, model and policy or use the synced handoff.",
                ),
                Row(
                    "handoff",
                    "Continue from handoff",
                    "Across devices",
                    "Start fresh using the synced direction as reference.",
                ),
            ],
        )
        if not mode:
            return
        if mode == "shared":
            return create_chat(project, origin=origin)
        options = settings(name, default)
        if not options:
            return
    with project.exclusive():
        status(project)
        if not approve(project, read_line):
            return
        provider, model, auto = options
        launch = None
        if default.get("prepare"):
            try:
                launch = default["prepare"](provider, project.root)
            except (OSError, ValueError) as exc:
                raise Problem("Provider setup failed. Check the client and guarded tools.") from exc
        interact(
            project,
            provider,
            model=model,
            auto_review=auto,
            resume=mode == "resume",
            selected=saved["key"] if saved else None,
            direction=mode == "handoff",
            launch=launch,
            shared=shared,
            center=True,
            reader=read_line,
        )


def change(client, value, action):
    require(isinstance(value, tuple) and value[0] == "session", "Select a saved Hub session first.")
    _, name, row = value
    project = Project(client, name)
    with project.exclusive():
        marks = Bookmarks(project, row["provider"], row["model"], row["auto"])
        if action == " ":
            marks.update(row["key"], pin=not row["pinned"])
        else:
            new = read_line("Local session name (blank to cancel) > ").strip()
            if new:
                marks.update(row["key"], title=new)


def same_choice(left, right):
    if (
        isinstance(left, tuple)
        and left[0] == "session"
        and isinstance(right, tuple)
        and right[0] == "session"
    ):
        return left[1] == right[1] and left[2]["key"] == right[2]["key"]
    return left == right


def menu(client, local=None):
    """The tree is rebuilt from project revisions and never claims while browsing."""
    from .center import Center, destination, project_name
    from .cli import parser, project_cmd
    from .files import read
    from .library import catalog, organize, toggle

    waiting = "Wait for the refresh to finish."
    data, books = {}, {}
    closed = set()
    message = ""
    last = None
    route = None
    tab = 0
    reload = True
    pending = None

    def get_status(result):
        try:
            snapshot = checked_status(client.call("status"))
        except (Problem, ValueError, OSError, KeyError, TypeError, RecursionError) as exc:
            result.put(({}, {}, str(exc) if isinstance(exc, Problem) else "Could not reach Hub."))
            return
        indexes = {}
        errors = 0
        for name, head in snapshot["projects"].items():
            try:
                if head.get("writer") == snapshot["device"]:
                    state = read(client.path / "local" / name / "state.json", {})
                    if state.get("session"):
                        head["owned"] = client.call("head", project=name, session=state["session"])[
                            "mine"
                        ]
                indexes[name] = catalog(client, name, head, snapshot["device"])
            except (Problem, KeyError, AttributeError, TypeError, ValueError, OSError, RecursionError):
                errors += 1
        result.put((snapshot, indexes, "Some chat folders could not load. G retries." if errors else ""))

    def build_tabs():
        tabs = rows(client, data, local)
        if not data:
            for _, items in tabs:
                items[:] = [
                    item
                    for item in items
                    if item.value in ("local", "resume")
                    or (isinstance(item.value, tuple) and item.value[0] == "window")
                ]
                if not pending:
                    items.append(
                        Row("retry", "Reconnect to Hub", "R", "Check the connection and refresh.")
                    )
        return tabs

    def focus(value, path):
        if m.tab == 0 and path and m.seek(path):
            return
        for i, row in enumerate(m.visible()):
            if same_choice(row.value, value):
                m.pos = i
                return

    def show_chat(project, created):
        nonlocal tab, last, route, message
        key, items, head = created
        books[project] = items
        data["projects"][project] = dict(head, owned=head["mine"])
        item = items[key]
        tab = 0
        last = ("chat", project, key)
        route = (item["device"], project, *chain(items, item["parent"]), key)
        closed.difference_update(route[:i] for i in range(1, len(route)))
        message = "Chat created · Enter to open · R saves and releases the project"

    def refresh():
        nonlocal data, books, pending
        if pending and not pending.empty():
            prev = m.current()
            data, books, warning = pending.get_nowait()
            pending = None
            m.update(build_tabs(), data, books)
            m.status = data["device"] + "  ·  Connected" if data else "Hub offline"
            m.message = warning or ("" if m.message == waiting else m.message)
            if prev:
                focus(prev.value, getattr(prev, "path", None))

    while True:
        try:
            if reload and not pending:
                pending = queue.SimpleQueue()
                threading.Thread(target=get_status, args=(pending,), daemon=True).start()
                reload = False
            status = data["device"] + "  ·  Connected" if data else "Hub offline"
            m = Center(build_tabs(), data, books, "Connecting…" if pending else status, message, closed)
            m.poll = refresh
            m.tab = tab
            focus(last, route)
            action, value = choose(m)
            message = ""
            tab = m.tab
            last = value
            route = getattr(m.current(), "path", None)
            project = project_name(value)
            origin = route[0] if route and route[0] != data.get("device") else None
            kind = value[0] if isinstance(value, tuple) else ""
            if action == "back":
                return
            if pending and action in ("c", "s", "open") and project:
                refresh()
                require(pending is None, waiting)
                require(data, "Hub offline. Press R to reconnect.")
            if action == "g" or value == "retry" or (action == "r" and not project):
                reload = pending is None
            elif action == "r":
                # A response may have arrived during read_key. Keep the displayed
                # writer generation so an old Ready command can never release it.
                expected = data["projects"].get(project, {})
                refresh()
                require(pending is None, waiting)
                require(data, "Hub offline. Press R to reconnect.")
                reload = True
                message = toggle(client, project, expected, read_line)
            elif action in ("f", "m", "d") or (action == "f2" and kind in ("folder", "chat")):
                require(project, "Select a project, folder or chat first.")
                refresh()
                require(pending is None, waiting)
                require(
                    data["projects"].get(project, {}).get("owned"), "Press R to ready this project first."
                )
                items = books.get(project, {})
                key = value[2] if kind in ("folder", "chat") else None
                if action == "f":
                    name = read_line("Shared folder name (blank cancels) > ").strip()
                    if not name:
                        continue
                    parent = key if kind == "folder" else items[key]["parent"] if key else ""
                    organize(client, project, Library.create, "folder", name, parent, origin)
                    if route:
                        closed.discard(route)
                elif action == "f2":
                    name = read_line("Shared name (blank cancels) > ").strip()
                    if not name:
                        continue
                    organize(client, project, Library.edit, key, label=name)
                elif action == "m":
                    require(key, "Choose a shared chat or folder to move.")
                    target = destination(items, value, select)
                    if not target:
                        continue
                    organize(
                        client,
                        project,
                        Library.edit,
                        key,
                        parent="" if target == "root" else target,
                    )
                    closed.clear()
                else:
                    require(kind == "folder", "Choose an empty folder to remove.")
                    if (
                        select(
                            "Folder",
                            "Remove empty folder?",
                            [Row("cancel", "Cancel"), Row("remove", "Remove")],
                        )
                        != "remove"
                    ):
                        continue
                    organize(client, project, Library.edit, key, remove=True)
                    route = route[:-1] if route else None
                message = "Saved here · R saves and releases to other devices"
                reload = True
            elif action in ("c", "s"):
                require(project, "Choose a project or folder first.")
                require(
                    action != "s" or kind == "session", "Select a device-only chat to share future turns."
                )
                parent = (
                    value[2]
                    if kind == "folder"
                    else books[project][value[2]]["parent"]
                    if kind == "chat"
                    else ""
                )
                if action == "c":
                    created = create_chat(Project(client, project), parent, origin)
                    if created:
                        show_chat(project, created)
                else:
                    label = read_line(
                        "Shared chat title · visible turns go to all paired devices (blank cancels) > "
                    ).strip()
                    if label:
                        project_menu(
                            client, project, local or {}, value[2],
                            shared={"title": title(label), "parent": parent, "origin": origin},
                        )
                        reload = True
            elif action in (" ", "f2"):
                change(client, value, action)
            elif action == "n" or value == "new":
                refresh()
                require(data, "Connect to Hub before creating a project.")
                name = read_line("New project name · spaces become hyphens · Esc cancels > ").strip()
                if name:
                    name = slug("-".join(name.split()))
                    target = ("project", name)
                    if any(row.value == target for row in m.tabs[1][1]):
                        message = f"{name} already exists · selected"
                    else:
                        project_cmd(client, parser().parse_args(["init", name]))
                        message = f"Created {name} · R ready · C new shared chat"
                    tab, last, route = 1, target, None
            elif action == "v":
                require(data, "Connect to Hub before syncing the vault.")
                if (
                    select(
                        "Vault",
                        "Sync encrypted entries?",
                        [Row("back", "Cancel"), Row("sync", "Sync vault")],
                    )
                    == "sync"
                ):
                    result = client.vault_sync()
                    message = f"Encrypted entries synced · {len(result)}"
            elif action == "open":
                if value in ("local", "resume"):
                    return value
                if kind == "window":
                    local["switch"](value[1])
                    reload = True
                elif kind == "device":
                    message = "Recent activity indicates contact in the last 75 seconds."
                elif kind == "chat":
                    project_menu(client, project, local or {}, shared={"key": value[2]})
                    reload = True
                elif project:
                    created = project_menu(
                        client, project, local or {}, value[2] if kind == "session" else None, origin=origin
                    )
                    if created:
                        show_chat(project, created)
                    else:
                        reload = True
        except (Problem, OSError, ValueError, KeyError) as exc:
            message = (
                str(exc) if isinstance(exc, Problem) else "Operation failed. Check access and refresh."
            )
        except (KeyboardInterrupt, EOFError):
            return
