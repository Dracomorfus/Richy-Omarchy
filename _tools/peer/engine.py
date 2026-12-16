"""Portable, immutable per-item revisions. Only staged objects reach Syncthing."""

import base64
import json
import os
import re
import stat
import subprocess
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path, PureWindowsPath

from . import platform as system

DIGEST = re.compile("[0-9a-f]{64}")
ID = re.compile("[a-z0-9][a-z0-9_.-]{0,79}")
MAX_FILE = 32 * 1024 * 1024
SECRET = re.compile(
    rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:AKIA[A-Z0-9]{16}|gh[pousr]_[\w-]{20,}|"
    rb"github_pat_[\w-]{20,}|sk-[\w-]{20,}|tskey-[\w-]+|Bearer\s+[\w./+=-]{10,})|"
    rb"(?:password|passwd|api[ _-]?key|client[ _-]?secret|access[ _-]?token|private[ _-]?key|secret)"
    rb"""["']?\s*[:=]\s*["']?[^\s"']{5,}|https?://[^\s/@]+:[^\s/@]+@""",
    re.I,
)
DENY = {
    ".env",
    ".dpapi",
    ".pem",
    ".key",
    ".pfx",
    ".p12",
    ".kdbx",
    ".lock",
    ".tmp",
    ".log",
    ".vhdx",
    ".vmdk",
    ".sqlite",
    ".db",
    ".ovpn",
    ".ppk",
}
RESERVED = {"con", "nul", "aux", "prn", "conin$", "conout$"}


def wire(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def digest(value):
    return sha256(value).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def read(path, default=None):
    try:
        return json.loads(path.read_bytes())
    except FileNotFoundError:
        return default


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    f = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".richy-", delete=False)
    try:
        with f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


def ordinary(p):
    try:
        st = p.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 1024:
        raise ValueError("Link or reparse point")
    if not stat.S_ISDIR(st.st_mode) and (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1):
        raise ValueError("Unexpected file type")


def check_name(name):
    parts = name.split("/")
    if (
        not name
        or len(name) > 1024
        or any(
            not x
            or x.startswith(".")
            or x.endswith((".", " "))
            or len(x) > 255
            or re.search(r'[\x00-\x1f<>:"\\|?*]', x)
            or x.split(".")[0].casefold() in RESERVED
            or re.fullmatch(r"(com|lpt)[0-9¹²³]", x.split(".")[0], re.I)
            or x.casefold() in {"node_modules", "machine.json", "id_rsa", "id_ed25519", "__pycache__"}
            or x.casefold().startswith(("credentials.", "token.", "secrets.", "cookies.", "client_secret"))
            or PureWindowsPath(x).suffix.lower() in DENY
            for x in parts
        )
    ):
        raise ValueError("Excluded or incompatible path")
    return parts


def safe(root, name):
    p = root
    ordinary(p)
    for part in check_name(name):
        if p.is_dir() and any(i.name.casefold() == part.casefold() and i.name != part for i in p.iterdir()):
            raise ValueError("Case collision")
        p /= part
        ordinary(p)
    return p


def skill_label(rel):
    pieces = rel.split("/")
    if len(pieces) >= 4 and pieces[0] == "Skills" and pieces[1] in ("Linux", "Windows", "Shared"):
        return pieces[1], pieces[2].casefold()
    return None, None


def skill_candidates(root, name, os_name, *, all_matches=False):
    """Search only eligible skills. Legacy/duplicate skills require a human decision."""
    hits = []
    if not root.is_dir():
        return hits
    ordinary(root)
    skills = root / "Skills"
    ordinary(skills)
    for f in skills.glob("*/*/SKILL.md"):
        if f.parent.name.casefold() != name.casefold():
            continue
        rel = f.relative_to(root).as_posix()
        try:
            safe(root, rel)
        except ValueError:
            continue
        label, _ = skill_label(rel)
        if label in ("Shared", os_name):
            hits.append(f)
    return hits if all_matches or len(hits) == 1 else []


def clock():
    return datetime.now(timezone.utc).timestamp()


class Engine:
    def __init__(self, home, local, os_name, state=None):
        self.home, self.local, self.os = Path(home), Path(local), os_name
        self.state = Path(state) if state else self.home / "state"
        self.files = self.home / "MCPFS"
        self.config = self.local / "settings.json"
        self.index = self.local / "index.json"
        self.cfg = {}
        self.db = {}

    @contextmanager
    def lock(self):
        self.local.mkdir(parents=True, exist_ok=True, mode=0o700)
        with system.lock(self.local / "peer.lock"):
            self.cfg = read(self.config, {"enabled": False, "exclude": [], "revoked": {}})
            self.db = read(
                self.index,
                {
                    "heads": {},
                    "seen": [],
                    "pending": {},
                    "removed": {},
                    "conflicts": {},
                    "holds": {},
                    "ready": {},
                    "aliases": {},
                },
            )
            self.db["seen"] = set(self.db["seen"])
            yield self
            self.save()

    def save(self):
        atomic(self.index, wire(dict(self.db, seen=sorted(self.db["seen"]))))
        atomic(self.config, wire(self.cfg))

    def exclude(self, name):
        check_name(name)
        if name.split("/")[0] not in {"MCPFS", "facts", "tasks", "notes"}:
            raise ValueError("Use the path shown in the preview, including its category")
        self.cfg["exclude"] = sorted(set(self.cfg["exclude"]) | {name})
        # Staging is separate from the live workspace. Remove any retained exports.
        for file in (self.local / "send").glob("*/*.json"):
            event = read(file)
            try:
                self.check(event["key"], event["data"])
            except ValueError:
                file.unlink()

    def private(self, key):
        return any(
            key.casefold() == n.casefold()
            or key.casefold().startswith(n.casefold() + "/")
            or (n.startswith("tasks/") and key.startswith("facts/" + n[6:] + "/"))
            for n in self.cfg["exclude"]
        )

    def path(self, key):
        parts = check_name(key)
        if len(parts) < 2 or self.private(key):
            raise ValueError("Keep local")
        if parts[0] == "MCPFS":
            p = safe(self.files, "/".join(parts[1:]))
            if any(
                (directory / ".git").exists() for directory in p.parents if self.files in directory.parents
            ):
                raise ValueError("Keep source in Git")
            return p
        if parts[0] == "notes" and len(parts) == 2 and parts[1].endswith(".md"):
            return safe(self.home, "memory/entries/" + parts[1])
        if parts[0] in ("facts", "tasks") and ID.fullmatch(parts[1]) and parts[1] != "chats":
            if parts[0] == "facts" and len(parts) == 3 and ID.fullmatch(parts[2]):
                return safe(self.state, parts[1] + ".json")
            if parts[0] == "tasks" and len(parts) == 2:
                return self.local / "tasks" / (parts[1] + ".json")
        raise ValueError("Unknown item")

    def check(self, key, data, *, incoming=False):
        path = self.path(key)
        channel = "Shared"
        if key.startswith("MCPFS/"):
            rel = key[6:]
            label, slug = skill_label(rel)
            if label:
                channel = label
                if incoming and label not in (self.os, "Shared"):
                    raise ValueError("Other operating system")
                if label in (self.os, "Shared"):
                    for match in skill_candidates(self.files, slug, self.os, all_matches=True):
                        if match.parent != self.files / "Skills" / label / rel.split("/")[2]:
                            raise ValueError("Duplicate skill name")
                    if (system.ROOT / ".agents/skills" / slug / "SKILL.md").exists():
                        raise ValueError("Duplicate bundled skill name")
            elif (
                rel.lower().startswith("skills/")
                or path.name.lower() == "skill.md"
                or any(
                    (p / "SKILL.md").exists()
                    for p in [path.parent, *path.parents]
                    if self.files in p.parents
                )
            ):
                raise ValueError("Skill needs a target OS")
        if data is None:
            if key.startswith(("facts/", "tasks/")):
                raise ValueError("Use a sourced withdrawal")
            return channel
        if key.startswith(("MCPFS/", "notes/")):
            if not isinstance(data, str):
                raise ValueError("Expected encoded file")
            raw = base64.b64decode(data, validate=True)
            if len(raw) > MAX_FILE:
                raise ValueError("Large file held")
        else:
            raw = wire(data)
            if not isinstance(data, dict):
                raise ValueError("Expected a record")
            if key.startswith("facts/"):
                if set(data) != {"value", "source"}:
                    raise ValueError("Invalid fact")
                system.validate(data["value"], data["source"])
            else:
                if set(data) != {"goal", "done", "next", "evidence", "requires", "git"}:
                    raise ValueError("Invalid handoff")
                if any(
                    not isinstance(data[k], str) or len(data[k]) > 3200
                    for k in ("goal", "done", "next", "evidence")
                ):
                    raise ValueError("Invalid handoff text")
                if not isinstance(data["requires"], dict) or not all(
                    isinstance(k, str) and isinstance(v, str) and DIGEST.fullmatch(v)
                    for k, v in data["requires"].items()
                ):
                    raise ValueError("Invalid handoff dependencies")
                for dep in data["requires"]:
                    if not dep.startswith(("MCPFS/", "facts/" + key[6:] + "/")):
                        raise ValueError("Invalid handoff dependency")
                    self.path(dep)
                git = data["git"]
                if not isinstance(git, dict) or (
                    git
                    and (
                        set(git) != {"repository", "branch", "commit", "missing_edits"}
                        or not re.fullmatch(r"[\w.-]+/[\w.-]+", git["repository"])
                        or not re.fullmatch(r"[^\s\x00-\x1f:]{1,255}", git["branch"])
                        or not re.fullmatch(r"[0-9a-f]{40,64}", git["commit"])
                        or type(git["missing_edits"]) is not bool
                    )
                ):
                    raise ValueError("Invalid Git metadata")
        if SECRET.search(raw) or SECRET.search(key.encode()):
            raise ValueError("Suspected secret")
        for name in self.cfg["exclude"]:
            if name.encode().lower() in raw.lower():
                raise ValueError("References a local-only item")
            if name.startswith("MCPFS/") and key.startswith(("tasks/", "facts/", "notes/")):
                text = raw.decode("utf8", "replace").casefold().replace("\\\\", "/").replace("\\", "/")
                if re.search(r"(?<![\w.-])" + re.escape(name[6:].casefold()) + r"(?![\w.-])", text):
                    raise ValueError("References a local-only item")
        return channel

    def inventory(self):
        for folder, prefix in ((self.files, "MCPFS"), (self.home / "memory/entries", "notes")):
            if not folder.is_dir():
                continue
            ordinary(folder)
            for here, dirs, files in os.walk(folder):
                here = Path(here)
                for d in list(dirs):
                    path = here / d
                    key = prefix + "/" + path.relative_to(folder).as_posix()
                    try:
                        check_name(key)
                        ordinary(path)
                        if self.private(key) or (path / ".git").exists():
                            dirs.remove(d)
                    except ValueError:
                        dirs.remove(d)
                for f in files:
                    if f.startswith("."):
                        continue
                    yield prefix + "/" + (here / f).relative_to(folder).as_posix()
        ordinary(self.state)
        for f in self.state.glob("*.json"):
            if ID.fullmatch(f.stem) and f.stem != "chats":
                try:
                    ordinary(f)
                    for k in read(f, {}):
                        yield f"facts/{f.stem}/{k}"
                except (OSError, ValueError, TypeError):
                    self.db["holds"]["facts/" + f.stem] = "Unreadable task"

    def get(self, key):
        p = self.path(key)
        if key.startswith("facts/"):
            return read(p, {}).get(key.split("/")[2])
        if key.startswith("tasks/"):
            return read(p)
        if not p.exists():
            return None
        if p.stat().st_size > MAX_FILE:
            raise ValueError("File exceeds 32 MiB transfer limit")
        return base64.b64encode(p.read_bytes()).decode("ascii")

    def obj(self, rev):
        if not DIGEST.fullmatch(rev):
            raise ValueError("Bad revision")
        return read(self.local / "objects" / (rev + ".json"))

    def publish(self, obj):
        key = obj["key"]
        channel = self.check(key, obj["data"])
        data = wire(obj)
        rev = digest(data)
        atomic(self.local / "objects" / (rev + ".json"), data)
        atomic(self.local / "send" / channel / (rev + ".json"), data)
        self.db["seen"].add(rev)
        return rev

    def record(self, key, value, parents=None):
        old = self.db["heads"].get(key)
        if parents is None and old and self.obj(old)["data"] == value:
            return old
        event = dict(
            v=1,
            key=key,
            data=value,
            author=self.cfg["device"],
            at=now(),
            parents=parents if parents is not None else ([old] if old else []),
        )
        rev = self.publish(event)
        self.db["heads"][key] = rev
        self.db["removed"].pop(key, None)
        return rev

    def scan(self, preview=False, *, local_checkpoint=False):
        if not preview and (not self.cfg.get("enabled") or self.cfg.get("paused") and not local_checkpoint):
            return []
        items = []
        holds = self.db["holds"] = {}
        for key in self.inventory():
            if self.private(key):
                continue
            try:
                value = self.get(key)
                if value is None:
                    continue
                self.check(key, value)
                items.append(key)
                if not preview:
                    self.record(key, value)
                    self.db["removed"].pop(key, None)
            except (OSError, ValueError, TypeError, KeyError) as exc:
                holds[key] = str(exc) if isinstance(exc, ValueError) else "Unreadable or unsupported"
        if not preview:
            for key, head in self.db["heads"].items():
                if key.startswith(("notes/", "MCPFS/")) and key not in holds and not self.private(key):
                    try:
                        if not self.path(key).exists() and self.obj(head)["data"] is not None:
                            self.db["removed"][key] = head
                    except (OSError, ValueError):
                        holds[key] = "Path unavailable"
        return items

    def apply(self, key, value, expected):
        self.check(key, value, incoming=True)
        p = self.path(key)
        if key.startswith("facts/"):
            system.write_fact(p, key.split("/")[-1], value, expected)
        else:
            if self.get(key) != expected:
                raise ValueError("Local edit raced with import")
            if value is None:
                p.unlink(missing_ok=True)
            elif key.startswith("tasks/"):
                atomic(p, wire(value))
            else:
                atomic(p, base64.b64decode(value, validate=True))

    def receive(self, file):
        ordinary(file)
        if file.stat().st_size > MAX_FILE * 2:
            raise ValueError("Large object")
        raw = file.read_bytes()
        rev = digest(raw)
        if file.name != rev + ".json":
            raise ValueError("Digest mismatch")
        event = json.loads(raw)
        if not isinstance(event, dict) or event.get("v") != 1:
            raise ValueError("Update required")
        if set(event) != {"key", "data", "v", "author", "at", "parents"} or raw != wire(event):
            raise ValueError("Malformed envelope")
        parents = event["parents"]
        if (
            not isinstance(parents, list)
            or len(parents) > 2
            or any(not DIGEST.fullmatch(p) for p in parents)
        ):
            raise ValueError("Invalid parents")
        if not re.fullmatch("[a-f0-9]{32}", event["author"]):
            raise ValueError("Invalid origin")
        datetime.fromisoformat(event["at"])
        key, value = event["key"], event["data"]
        self.check(key, value, incoming=True)
        if any(p not in self.db["seen"] for p in parents):
            return False
        if any(self.obj(p)["key"] != key for p in parents):
            raise ValueError("Incorrect parent")
        head = self.db["heads"].get(key)
        expected = self.obj(head)["data"] if head else None
        # Identical independent initial content may legitimately have multiple IDs.
        equivalent = self.db["aliases"].get(head, head)
        descendant = head is None or any(self.db["aliases"].get(p, p) == equivalent for p in parents)
        current = self.get(key)
        if (
            key.startswith("tasks/")
            and current
            and current == expected
            and head
            and not descendant
            and self.same_handoff(current, value)
        ):
            # Corrections already converge per field. A new fact reference on its
            # own must not generate an additional question about the whole task.
            self.db["aliases"][rev] = equivalent
            self.publish(event)
            return True
        if key in self.db["removed"] and value is not None:
            descendant = False
        elif current == value:
            if head and not descendant:
                self.db["aliases"][rev] = equivalent
                self.publish(event)
                return True
            descendant = True
        if descendant and current in (value, expected, None):
            if value != current:
                self.apply(key, value, current)
            self.db["heads"][key] = rev
            self.db["removed"].pop(key, None)
        else:
            self.db["conflicts"][rev] = key
        self.publish(event)
        for parent in parents:
            self.db["conflicts"].pop(parent, None)
        return True

    @staticmethod
    def same_handoff(left, right):
        def context(task):
            files = {k: v for k, v in task["requires"].items() if not k.startswith("facts/")}
            return dict(task, requires=files)

        return context(left) == context(right)

    def reconcile(self):
        if not self.cfg.get("enabled") or self.cfg.get("paused"):
            return
        self.scan()
        self.db["pending"] = {}
        todo = {}
        senders = {}
        for node, (identity, _) in self.cfg.get("identities", {}).items():
            if node not in self.cfg["revoked"]:
                for label in ["Shared", self.os]:
                    senders["richy-" + identity.replace("-", "").lower()[:32] + "-" + label.lower()] = node
        base = self.local / "receive"
        ordinary(base)
        for folder in base.glob("*"):
            ordinary(folder)
            if not folder.is_dir():
                continue
            if self.cfg.get("owner") and folder.name not in senders:
                continue
            for file in folder.glob("*.json"):
                if file.stem not in self.db["seen"] and DIGEST.fullmatch(file.stem):
                    todo[file.stem] = file
        while todo:
            before = len(todo)
            for rev, file in list(todo.items()):
                try:
                    if not self.receive(file):
                        continue
                    if file.parent.name in senders:
                        self.cfg.setdefault("last_exchange", {})[senders[file.parent.name]] = now()
                except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
                    self.db["pending"][rev] = (
                        str(exc)[:100] if isinstance(exc, ValueError) else "Unreadable item"
                    )
                del todo[rev]
            if len(todo) == before:
                self.db["pending"].update(dict.fromkeys(todo, "Waiting for earlier changes"))
                break
        self.refresh()

    def resolve(self, rev, choice, head):
        if not self.cfg.get("enabled") or self.cfg.get("paused"):
            raise ValueError("Sync disabled or paused")
        self.scan()
        key = self.db["conflicts"][rev]
        parent = self.db["heads"].get(key)
        if head != parent or key in self.db["holds"]:
            raise ValueError("Local revision changed. Review again.")
        local = self.get(key)
        if parent is None or (key not in self.db["removed"] and self.obj(parent)["data"] != local):
            raise ValueError("Untracked local changes. Review again.")
        selected = self.obj(rev)["data"] if choice == "incoming" else local
        if choice == "incoming":
            self.apply(key, selected, local)
        if key in self.db["removed"] and choice == "local":
            # Keep local removal local, while acknowledging the newer remote version.
            self.db["heads"][key] = rev
            self.db["removed"][key] = rev
        else:
            self.record(key, selected, [parent, rev])
        del self.db["conflicts"][rev]
        self.refresh()

    def conflicts(self):
        def describe(key, value):
            if value is None:
                return "Removed"
            if key.startswith("tasks/"):
                return value["next"]
            if key.startswith("facts/"):
                return value
            raw = base64.b64decode(value)
            if SECRET.search(raw):
                return "Sensitive value held locally"
            try:
                return raw[:300].decode("utf8")
            except UnicodeError:
                return f"{len(raw)} bytes, fingerprint {digest(raw)[:12]}"

        for rev, key in self.db["conflicts"].items():
            if self.private(key):
                continue
            incoming = self.obj(rev)
            yield dict(
                key=key,
                revision=rev,
                head=self.db["heads"].get(key),
                here=describe(key, self.get(key)),
                incoming=describe(key, incoming["data"]),
                origin=incoming["author"][:8],
                at=incoming["at"],
            )

    def delete_everywhere(self, prefix):
        check_name(prefix)
        if not self.cfg.get("enabled") or self.cfg.get("paused"):
            raise ValueError("Enable or resume first")
        self.scan()
        keys = [
            k
            for k in self.db["heads"]
            if k.startswith(("MCPFS/", "notes/")) and (k == prefix or k.startswith(prefix + "/"))
        ]
        if not keys:
            raise ValueError("No shared files at this path")
        for key in keys:
            if key in self.db["conflicts"].values():
                raise ValueError("Resolve the conflicting item first")
            value = self.obj(self.db["heads"][key])["data"]
            if self.get(key) is not None:
                self.apply(key, None, value)
            self.record(key, None)
        return len(keys)

    def checkpoint(self, task, details, files=(), repo=None):
        if self.private("tasks/" + task):
            return
        self.scan(local_checkpoint=True)
        key = "tasks/" + task
        old = self.get(key) or {}
        selected = list(files) or [n[6:] for n in old.get("requires", {}) if n.startswith("MCPFS/")]
        needs = {
            k: v
            for k, v in self.db["heads"].items()
            if k.startswith("facts/" + task + "/") and not self.private(k) and k not in self.db["holds"]
        }
        # The workspace travels independently. Only bind files named by this task.
        if not files:
            message = "\n".join(details.values()).replace("\\", "/")
            selected.extend(
                n[6:]
                for n in self.db["heads"]
                if n.startswith("MCPFS/")
                and not n.startswith("MCPFS/Skills/")
                and re.search(r"(?<![\w.-])" + re.escape(n[6:]) + r"(?![\w.-])", message)
            )
        for name in selected:
            file = "MCPFS/" + name
            self.path(file)
            if (
                file in self.db["holds"]
                or file not in self.db["heads"]
                or file in self.db["removed"]
                or self.obj(self.db["heads"][file])["data"] is None
            ):
                raise ValueError("Required file unavailable or excluded")
            needs[file] = self.db["heads"][file]
        data = dict(details, requires=needs, git=git_ref(repo) if repo else old.get("git", {}))
        self.check(key, data)
        atomic(self.path(key), wire(data))
        self.record(key, data)
        self.refresh()

    def refresh(self):
        for key, rev in list(self.db["heads"].items()):
            if not key.startswith("tasks/") or self.private(key):
                continue
            task = key.split("/")[1]
            info = self.obj(rev)["data"]
            if key in self.db["conflicts"].values():
                continue
            if all(self.available(dep, version) for dep, version in info["requires"].items()):
                self.db["ready"][task] = rev

    def available(self, key, rev):
        if (
            key in self.db["removed"]
            or key in self.db["conflicts"].values()
            or self.private(key)
            or key in self.db["holds"]
        ):
            return False
        head = self.db["heads"].get(key)
        if not head or rev not in self.db["seen"] or self.obj(rev)["key"] != key:
            return False
        if self.obj(head)["data"] is None:
            return False
        # Subsequent edits on this branch are usable, including later corrections.
        todo, checked = [head], set()
        while todo:
            item = todo.pop()
            if item in checked:
                continue
            checked.add(item)
            if self.db["aliases"].get(item, item) == self.db["aliases"].get(rev, rev):
                return True
            todo.extend(self.obj(item)["parents"])
        return False

    def tasks(self):
        rows = []
        for key, head in self.db["heads"].items():
            if not key.startswith("tasks/") or self.private(key):
                continue
            task = key.split("/")[1]
            event = self.obj(head)
            ready = self.db["ready"].get(task)
            data = self.obj(ready)["data"] if ready else event["data"]
            try:
                self.check(key, data)
            except (ValueError, OSError):
                continue
            complete = (
                ready == head
                and key not in self.db["conflicts"].values()
                and all(self.available(k, v) for k, v in data["requires"].items())
            )
            rows.append(
                dict(
                    task=task,
                    local=event["author"] == self.cfg["device"],
                    at=event["at"],
                    goal=data["goal"],
                    next=data["next"],
                    revision=ready,
                    status="ready" if complete else "last complete" if ready else "pending",
                )
            )
        return sorted(rows, key=lambda r: r["at"], reverse=True)

    def packet(self, task):
        row = next((r for r in self.tasks() if r["task"] == task), None)
        if not row or not row["revision"]:
            raise ValueError("Pending. Start a new chat or wait for a complete handoff.")
        event = self.obj(row["revision"])
        data = event["data"]
        self.check("tasks/" + task, data)
        files = []
        for key, rev in data["requires"].items():
            if key.startswith("MCPFS/") and not self.private(key):
                if self.available(key, rev):
                    files.append(key)
                elif self.obj(rev)["data"] is not None:
                    # Keep the last complete file for editing without replacing a disputed live file.
                    target = self.local / "recovered" / task / rev / Path(key).name
                    if not target.exists():
                        atomic(target, base64.b64decode(self.obj(rev)["data"]))
                    files.append(str(target))
        repo = self.cfg.get("checkouts", {}).get(task)
        warning = []
        try:
            checkout = git_ref(repo) if repo else {}
        except (OSError, ValueError, subprocess.SubprocessError):
            checkout = {}
        if data["git"]:
            if data["git"]["missing_edits"]:
                warning.append("Source edits were uncommitted and did not travel.")
            if not checkout:
                warning.append("Reconnect the local Git checkout.")
            elif any(checkout[name] != data["git"][name] for name in ("repository", "branch", "commit")):
                warning.append("Local repository, branch or commit differs. Review before continuing.")
        return dict(
            task=task,
            status=row["status"],
            files=files,
            details={k: data[k] for k in ("goal", "done", "next", "evidence")},
            git=data["git"],
            checkout=checkout,
            git_warning=warning,
            conflicts=[
                c
                for c in self.conflicts()
                if c["key"] in data["requires"]
                or c["key"] == "tasks/" + task
                or c["key"].startswith("facts/" + task + "/")
            ],
        )


def git_ref(repo):
    def git(*args):
        return subprocess.run(
            ["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=10, check=True
        ).stdout.strip()

    remote = git("remote", "get-url", "origin").split("?")[0].rstrip("/")
    match = re.search(r"[:/]([\w.-]+/[\w.-]+)$", remote)
    if not match:
        raise ValueError("Cannot safely name the repository")
    return dict(
        repository=match[1].removesuffix(".git"),
        branch=git("branch", "--show-current") or "detached",
        commit=git("rev-parse", "HEAD"),
        missing_edits=bool(git("status", "--porcelain")),
    )
