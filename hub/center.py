"""Keyboard navigation and the two-pane Hub command center."""

from dataclasses import dataclass

from .library import chain, platform
from .picker import BOLD, DIM, GOLD, MINT, RESET, SEL, TEXT, Menu, Row, fit


@dataclass
class Node(Row):
    path: tuple = ()
    project: str = ""
    branch: bool = False
    badge: str = ""
    extra: str = ""


def tree(tabs, data, books):
    """Group shared chat origins by device, then project and user-defined folders."""
    local = data.get("device")
    sessions = tabs[0][1]
    projects = [r for r in tabs[1][1] if isinstance(r.value, tuple) and r.value[0] == "project"]
    actions = [r for r in sessions if not isinstance(r.value, tuple) or r.value[0] == "window"]
    result = [Node(**vars(row), badge=row.meta) for row in actions]
    if not local:
        return result
    devices = {local: platform()}
    for device in data.get("devices", []):
        devices.setdefault(device["name"], "")
    for items in books.values():
        for item in items.values():
            devices.setdefault(item["device"], "")
            if item["device"] != local:
                devices[item["device"]] = item["system"]
    for device, system in devices.items():
        home = device == local
        env = (device,)
        name = (system + " · " if system else "") + device
        result.append(
            Node(
                ("environment", device),
                name,
                "This device" if home else "Paired environment",
                "Expand to browse projects and chat folders.",
                path=env,
                branch=True,
                badge="Here" if home else "",
            )
        )
        for project in projects:
            key = project.value[1]
            path = env + (key,)
            head = data["projects"].get(key, {})
            writer = head.get("writer")
            entries = books.get(key, {})
            children = {}
            for ident, item in entries.items():
                if item["device"] == device:
                    children.setdefault(item["parent"], []).append((ident, item))
            if not home and not children and writer != device:
                continue
            state = (
                "Ready"
                if head.get("owned")
                else "In use · " + writer
                if writer
                else "Available"
                if head
                else "Local draft"
            )
            result.append(
                Node(
                    ("project", key),
                    key,
                    project.meta,
                    "C creates a shared chat. Right opens folders. Enter shows more options.",
                    path=path,
                    project=key,
                    branch=True,
                    badge=state,
                    extra=name,
                )
            )

            def add(parent, route, children=children, key=key, name=name):
                for ident, item in sorted(
                    children.get(parent, []),
                    key=lambda x: (x[1]["kind"] != "folder", x[1]["title"].casefold()),
                ):
                    folder = item["kind"] == "folder"
                    caption = "Shared folder" if folder else f"Shared chat · {item['turns']} turns"
                    result.append(
                        Node(
                            (item["kind"], key, ident),
                            item["title"],
                            caption,
                            "F creates a subfolder. C starts a shared chat."
                            if folder
                            else "Continue the visible conversation with a provider on this device.",
                            path=route + (ident,),
                            project=key,
                            branch=folder,
                            badge=str(len(children.get(ident, []))) if folder else "Chat",
                            extra=name + " / " + key,
                        )
                    )
                    if folder:
                        add(ident, route + (ident,))

            add("", path)
            if home:
                for row in sessions:
                    v = row.value
                    if isinstance(v, tuple) and v[:2] == ("session", key):
                        result.append(
                            Node(
                                **vars(row),
                                path=path + (v[2]["key"],),
                                project=key,
                                badge="Local",
                                extra=name + " / " + key,
                            )
                        )
    return result


class Center(Menu):
    def __init__(self, tabs, data, books, status, message="", closed=None):
        super().__init__(tabs, "Command center", status, message, actions=True)
        self.closed = closed if closed is not None else set()
        self.update(tabs, data, books)

    def update(self, tabs, data, books):
        self.tabs = tabs
        self.data = data
        self.books = books
        tabs[0] = ("Chats", tree(tabs, data, books))

    def visible(self):
        rows = super().visible()
        if self.tab or self.query:
            return rows
        return [r for r in rows if all(r.path[:i] not in self.closed for i in range(1, len(r.path)))]

    def seek(self, path):
        for i, node in enumerate(self.visible()):
            if getattr(node, "path", None) == path:
                self.pos = i
                return True
        return False

    def key(self, key):
        node = self.current()
        if key == "esc" and (self.search or self.query):
            super().key(key)
            if node:
                if not self.tab and node.path:
                    self.closed.difference_update(node.path[:i] for i in range(1, len(node.path)))
                self.pos = self.visible().index(node)
            return
        if not self.search and len(key) == 1:
            key = key.lower()
            if key in ("f", "m", "d", "c", "g", "s"):
                return key, node.value if node else None
        if self.tab == 1 and node and key == "right" and project_name(node.value):
            path = (self.data["device"], project_name(node.value))
            self.tab = 0
            self.search = False
            self.query = ""
            self.closed.discard(path[:1])
            self.closed.discard(path)
            self.seek(path)
            return
        if not self.tab and node:
            if key == "esc" and not self.search and not self.query and len(node.path) > 1:
                self.seek(node.path[:-1])
                return
            if key in ("left", "right") or (
                key == "enter" and node.value[0] in ("environment", "folder")
            ):
                if self.query:
                    self.query = ""
                    self.search = False
                    self.closed.difference_update(node.path[:i] for i in range(1, len(node.path)))
                    self.seek(node.path)
                if key == "enter":
                    key = "right" if node.path in self.closed else "left"
                if key == "left":
                    if node.branch and node.path not in self.closed:
                        self.closed.add(node.path)
                    elif len(node.path) > 1:
                        self.seek(node.path[:-1])
                elif node.branch:
                    if node.path in self.closed:
                        self.closed.remove(node.path)
                    elif self.pos + 1 < len(self.visible()):
                        child = self.visible()[self.pos + 1]
                        if child.path[:-1] == node.path:
                            self.pos += 1
                return
        return super().key(key)

    def details(self, node):
        if not node:
            return ["No results", "", "Esc clears the search."]
        lines = [node.title, node.meta]
        if self.tab == 0 and node.extra:
            lines.extend(["", node.extra])
        name = project_name(node.value)
        if name:
            head = self.data.get("projects", {}).get(name, {})
            writer = head.get("writer")
            state = (
                "Ready here" if head.get("owned") else "In use on " + writer if writer
                else "Available" if head else "Local draft"
            )
            lines += ["", "Project   " + name, "Writer    " + state]
            if head:
                lines += ["Revision  " + str(head["rev"])]
            lines += [
                "",
                "R  Save and release"
                if head.get("owned")
                else "R  Retry when available"
                if writer
                else "R  Ready this project",
                "C  New shared chat",
                "One device can edit this project at a time.",
            ]
        lines += ["", node.detail]
        if isinstance(node.value, tuple):
            if node.value[0] == "session":
                lines += ["", "Device only · S starts sharing future turns."]
            if node.value[0] == "chat":
                lines += ["", "Esc       Back from chat", "/history  Read all turns"]
        return lines

    def frame(self, width, height):
        if width < 39 or height < 12:
            return fit("Enlarge terminal or press Q", width - 1)
        w = min(146, width - 3)
        pad = " " * ((width - w) // 2)
        side = w >= 79
        left = min(68, w // 2 + 4) if side else w
        right = w - left - 3
        rows = self.visible()
        node = self.current()
        page = self.page = max(1, height - 10)
        offset = max(0, min(self.pos - page // 2, len(rows) - page))
        details = self.details(node)
        out = []

        def line(text):
            out.append(pad + text + RESET)

        line("")
        line(
            MINT
            + BOLD
            + fit(" RICHY  /  Command center", w // 2, True)
            + RESET
            + DIM
            + fit(self.status, w // 2).rjust(w // 2)
        )
        line(DIM + "─" * w)
        line(
            "".join(
                (MINT + BOLD if self.tab == i else DIM) + " " + tab[0] + "  " + RESET
                for i, tab in enumerate(self.tabs)
            )
        )
        count = f"{self.pos + 1 if node else 0} / {len(rows)}"
        line(
            DIM
            + fit(" / " + (self.query + "▏" if self.search else "Search"), w - len(count), True)
            + count
        )
        for i in range(page):
            ix = i + offset
            body = " " * left
            if ix < len(rows):
                item = rows[ix]
                branch = getattr(item, "branch", False)
                path = getattr(item, "path", ())
                marker = ("▸" if path in self.closed else "▾") if branch else "★" if item.pinned else "·"
                indent = min(2 * max(0, len(path) - 1), left // 4)
                prefix = ("›" if item is node else " ") + " " * indent + marker + " "
                badge = fit(getattr(item, "badge", item.meta), min(19, left // 3))
                body = (SEL if item is node else MINT if len(path) == 1 else TEXT) + prefix
                body += fit(item.title, left - len(prefix) - len(badge) - 2, True) + " "
                body += ("" if item is node else GOLD if badge == "Ready" else DIM) + badge + " " + RESET
            elif not rows and i == 0:
                body = DIM + fit(
                    "  Connecting…" if self.status == "Connecting…" else "  No matches", left, True
                )
            if side:
                detail = details[i] if i < len(details) else ""
                body += (
                    RESET
                    + DIM
                    + " │ "
                    + (MINT + BOLD if i == 0 else GOLD if detail.startswith("R  ") else TEXT)
                    + fit(detail, right)
                )
            line(body)
        line(DIM + "─" * w)
        value = node.value if node else None
        kind = value[0] if isinstance(value, tuple) else ""
        hint = "N New project   G Refresh   V Vault   Q Close"
        if project_name(value):
            head = self.data.get("projects", {}).get(project_name(value), {})
            hint = "R Unready" if head.get("owned") else "R Retry" if head.get("writer") else "R Ready"
            hint += "   C New chat"
            if self.tab == 1:
                hint += "   → Chats"
            hint += "   F Folder   N Project   G Refresh"
            if kind in ("chat", "folder"):
                hint += "   M Move   F2 Rename" + ("   D Remove empty" if kind == "folder" else "")
            if kind == "session":
                hint += "   S Share future   Space Pin   F2 Rename"
        if self.search:
            hint = "Esc Select match   Enter Open   ↑↓ Move" if node else "Esc Clear search"
        if self.status == "Hub offline":
            hint = "R Retry   / Search   Q Close"
        line(GOLD + fit(" " + (self.message or (node.detail if node else "")), w))
        line(TEXT + fit(" " + hint, w))
        line(DIM + fit(" ↑↓ Move   ←→ Folders   Enter Open   Tab Views   Esc Back   Q Close", w))
        return "\r\n".join(out)


def project_name(value):
    if isinstance(value, tuple) and value[0] in ("project", "folder", "chat", "session"):
        return value[1]


def destination(items, item, menu):
    key = item[2]
    candidates = [Row("root", "Project root")]
    paths = []
    for k, v in items.items():
        if v["kind"] != "folder" or v["device"] != items[key]["device"]:
            continue
        path = chain(items, k)
        if key not in path:
            paths.append((" / ".join(items[i]["title"] for i in path), k))
    candidates.extend(Row(k, label) for label, k in sorted(paths))
    return menu("Move", "Choose a destination folder", candidates)
