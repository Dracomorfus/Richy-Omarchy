"""The shared tree and portable chat history use the normal single-writer project revision."""

import base64
import json
import os
import re
import secrets

from .client import Project, workspace
from .checks import submission
from .files import (
    Problem,
    atomic,
    json_bytes,
    read,
    require,
    safe_dest,
    sha,
    slug,
    timestamp,
    validate,
)

INDEX = "State/Hub/Index.json"
MAX_INDEX = 1024 * 1024
MAX_HISTORY = 8 * 1024 * 1024
CONTEXT = 32000
BAD_INDEX = "Invalid shared chat index. Check the project files before editing."
REFRESH = "Project ownership changed. Refresh and check the writer before retrying."


def platform():
    return "Windows" if os.name == "nt" else "Linux"


def title(text):
    require(
        isinstance(text, str) and text.isprintable() and 0 < len(text.strip()) <= 70,
        "Use a printable label of 1–70 characters.",
    )
    return text.strip()


def ident(key):
    require(isinstance(key, str) and re.fullmatch("[a-f0-9]{32}", key), BAD_INDEX)
    return key


def chain(items, key):
    seen = []
    while key:
        require(
            key in items and key not in seen and len(seen) < 8 and items[key]["kind"] == "folder",
            "Choose a folder outside this branch, up to eight levels deep.",
        )
        seen.append(key)
        key = items[key]["parent"]
    return tuple(reversed(seen))


def check(index):
    require(
        isinstance(index, dict) and index.get("version") == 1 and isinstance(index.get("items"), dict),
        BAD_INDEX,
    )
    items = index["items"]
    require(len(items) <= 2000, BAD_INDEX)
    folders = set()
    for key, item in items.items():
        ident(key)
        require(
            isinstance(item, dict)
            and item.get("kind") in ("folder", "chat")
            and item.get("system") in ("Windows", "Linux")
            and isinstance(item.get("parent"), str)
            and item.get("device") == slug(item.get("device")),
            BAD_INDEX,
        )
        title(item.get("title"))
        if item["kind"] == "chat":
            require(type(item.get("turns")) is int and 0 <= item["turns"] <= 100000, BAD_INDEX)
        else:
            marker = (item["device"], item["parent"], item["title"].strip().casefold())
            require(marker not in folders, "A folder with that name already exists here.")
            folders.add(marker)
    for key, item in items.items():
        path = chain(items, key if item["kind"] == "folder" else item["parent"])
        require(all(items[k]["device"] == item["device"] for k in path), BAD_INDEX)
    return items


def encode(path, data, limit):
    raw = json_bytes(data)
    require(len(raw) <= limit, "Chat storage limit reached. Start a new shared chat.")
    validate({path: raw})
    return raw


def catalog(client, name, head, device):
    """Fetch only the index while browsing. An uncommitted local tree wins for its owner."""
    session = secrets.token_hex(16)
    meta = client.path / "local" / name / "state.json"
    state = read(meta, {})
    if isinstance(state, dict) and state.get("approved") and state.get("rev") == head["rev"]:
        root = workspace() / name
        if root.is_dir() and not root.is_symlink():
            path = safe_dest(root, INDEX)
            if not path.exists() and INDEX not in state.get("files", {}):
                return {}
            if path.is_file() and path.stat().st_size <= MAX_INDEX:
                data = path.read_bytes()
                expected = state.get("files", {}).get(INDEX, {}).get("sha")
                if head["writer"] == device or sha(data) == expected:
                    return check(json.loads(data))
    if not head["rev"]:
        return {}
    args = dict(project=name, session=session, rev=head["rev"])
    info = client.call("fetch", **args)["files"].get(INDEX)
    if not info:
        return {}
    require(type(info.get("size")) is int and 0 < info["size"] <= MAX_INDEX, BAD_INDEX)
    raw = base64.b64decode(client.call("download", path=INDEX, **args)["data"], validate=True)
    require(len(raw) == info["size"] and sha(raw) == info["sha"], BAD_INDEX)
    return check(json.loads(raw))


def approve(project, ask=None):
    if project.state.get("approved"):
        return True
    print(json.dumps(project.preview(), indent=2))
    if (ask or input)(
        "Sync eligible project files, including future additions? [y/N] "
    ).lower().strip() != "y":
        return False
    project.accept()
    return True


def status(project):
    require(not project.state.get("busy"), "An interrupted turn must be recovered first.")
    project.settle()
    head = project.rpc("head")
    if head["writer"] and not head["mine"]:
        raise Problem("In use on " + head["writer"] + ". Release it in the owning session first.")
    return head


def toggle(client, name, expected, ask=None):
    """Never turn a stale release request into a new claim, or steal another session."""
    project = Project(client, name)
    with project.exclusive():
        head = status(project)
        # Retry can claim a newly free project, but a stale release must never re-claim it.
        if head["mine"] or expected.get("writer") == client.config["name"]:
            require(
                head["writer"] == expected.get("writer") and head["gen"] == expected.get("gen", 0),
                REFRESH,
            )
        if head["mine"]:
            require(project.state.get("approved"), "Review this project before syncing.")
            project.save(release=True)
            return name + " released · shared changes saved"
        if not approve(project, ask):
            return "Cancelled · no writer claimed"
        project.acquire()
        return name + " ready on this device"


class Library:
    """Edit only while holding the local project lock and the Hub writer slot."""

    def __init__(self, project):
        self.project = project
        self.path = safe_dest(project.root, INDEX)
        if self.path.exists():
            require(self.path.stat().st_size <= MAX_INDEX, BAD_INDEX)
        self.items = check(read(self.path, {"version": 1, "items": {}}))

    def persist(self, items):
        data = {"version": 1, "items": items}
        check(data)
        atomic(safe_dest(self.project.root, INDEX), encode(INDEX, data, MAX_INDEX))
        self.items = items

    def create(self, kind, label, parent="", origin=None):
        key = secrets.token_hex(16)
        ancestor = self.items.get(parent)
        if not parent and origin and origin != self.project.client.config["name"]:
            ancestor = next((v for v in self.items.values() if v["device"] == origin), None)
            require(ancestor, "Environment changed. Refresh and choose the destination again.")
        item = dict(
            kind=kind,
            title=title(label),
            parent=parent,
            device=ancestor["device"] if ancestor else self.project.client.config["name"],
            system=ancestor["system"] if ancestor else platform(),
        )
        if kind == "chat":
            item["turns"] = 0
        self.persist({**self.items, key: item})
        return key

    def edit(self, key, *, label=None, parent=None, remove=False):
        require(key in self.items, "Selection changed. Refresh and try again.")
        changed = dict(self.items)
        item = changed[key].copy()
        if remove:
            require(
                item["kind"] == "folder" and not any(r["parent"] == key for r in self.items.values()),
                "Only empty folders can be removed.",
            )
            del changed[key]
        else:
            if label is not None:
                item["title"] = title(label)
            if parent is not None:
                item["parent"] = parent
            changed[key] = item
        self.persist(changed)

    def log_path(self, key):
        require(self.items.get(key, {}).get("kind") == "chat", "Chat unavailable. Refresh and try again.")
        return "State/Hub/Chat-" + ident(key) + ".json"

    def history(self, key):
        path = safe_dest(self.project.root, self.log_path(key))
        require(path.exists() or self.items[key]["turns"] == 0, "Shared chat history is missing.")
        if path.exists():
            require(path.stat().st_size <= MAX_HISTORY, "Shared chat is too large.")
        data = read(path, [])
        require(
            isinstance(data, list)
            and all(
                isinstance(turn, dict)
                and set(turn) == {"user", "assistant", "at", "device"}
                and all(isinstance(v, str) for v in turn.values())
                for turn in data
            ),
            "Invalid shared chat history.",
        )
        require(len(data) == self.items[key]["turns"],
                "Chat index and history differ. Reconcile before continuing.")
        return data

    def append(self, key, user, assistant):
        require(
            isinstance(user, str) and isinstance(assistant, str) and assistant.strip(),
            "No visible answer to share. The turn stayed local.",
        )
        require(submission(user, action="submit", focus="composer"), "Invalid chat input.")
        history = self.history(key)
        history.append(
            dict(
                user=user, assistant=assistant, at=timestamp(), device=self.project.client.config["name"]
            )
        )
        path = self.log_path(key)
        raw = encode(path, history, MAX_HISTORY)
        items = {**self.items, key: {**self.items[key], "turns": len(history)}}
        encode(INDEX, {"version": 1, "items": items}, MAX_INDEX)
        atomic(safe_dest(self.project.root, path), raw)
        self.persist(items)

    def transcript(self, key, limit=None):
        lines = []
        for turn in self.history(key):
            lines.append(
                "You · "
                + turn["device"]
                + " · "
                + turn["at"]
                + "\n"
                + turn["user"]
                + "\n\nAssistant\n"
                + turn["assistant"]
            )
        text = "\n\n".join(lines)
        if limit and len(text) > limit:
            return "[Earlier text omitted. Full history in " + self.log_path(key) + "]\n" + text[-limit:]
        return text

    def show(self, key, limit=None):
        text = self.transcript(key, limit)
        print("".join(c if c.isprintable() or c == "\n" else " " for c in text))


def organize(client, name, operation, *args, **kwargs):
    project = Project(client, name)
    with project.exclusive():
        head = status(project)
        require(
            head["mine"] and project.state.get("approved"),
            "Press R to ready this project before editing folders.",
        )
        require(head["rev"] == project.state["rev"], REFRESH)
        return operation(Library(project), *args, **kwargs)
