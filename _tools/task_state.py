"""Read or record an exact, sourced fact for one Richy task."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import NamedTemporaryFile
from uuid import UUID


def identifier(text):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}", text):
        raise argparse.ArgumentTypeError("Use a short task or field name with letters, digits, dots, hyphens or underscores.")
    return text.lower()


def state_folder(root):
    # Linked worker checkouts share private state with their coordinator.
    if (root / ".git").exists():
        result = subprocess.run(["git", "worktree", "list", "--porcelain", "-z"],
                                cwd=root, capture_output=True, check=True)
        first = os.fsdecode(result.stdout.split(b"\0", 1)[0])
        if not first.startswith("worktree "):
            raise ValueError("Cannot locate the primary worktree.")
        root = Path(first.removeprefix("worktree "))
    return root / "memory" / "state"


def read(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"Invalid task state in {path}.")
    for key, record in data.items():
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,79}", key) or not isinstance(record, dict) or "value" not in record:
            raise ValueError(f"Invalid task state in {path}.")
        validate(record["value"], record.get("source"))
    return data


def validate(value, source):
    if not isinstance(source, str) or not source.strip() or len(source) > 360:
        raise ValueError("Supply a source of 1 to 360 characters.")
    if value is not None and (not isinstance(value, str) or not value.strip() or len(value) > 640):
        raise ValueError("Supply an exact value of 1 to 640 characters.")


def write(path, key, value, source):
    validate(value, source)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path.with_suffix(".lock"), os.O_WRONLY | os.O_CREAT, 0o600)
    with os.fdopen(fd, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        records = read(path)
        record = {"value": value, "source": source}
        if records.get(key) == record:
            return
        records[key] = record
        save_json(path, records)


def save_json(path, records):
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as tmp:
        try:
            json.dump(records, tmp, indent=2, sort_keys=True, ensure_ascii=False)
            tmp.write("\n")
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(tmp.name, path)
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def chat_path(root, chat):
    return state_folder(root) / "chats" / (str(UUID(chat)) + ".json")


def remember_checkpoint(root, chat, path, task, fields, details):
    pointer = chat_path(root, chat)
    pointer.parent.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    pointer.parent.mkdir(mode=0o700, exist_ok=True)
    with os.fdopen(os.open(pointer.with_suffix(".lock"), os.O_CREAT | os.O_WRONLY, 0o600), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = json.loads(pointer.read_text()) if pointer.exists() else {}
        if task is None:
            task, fields = previous.get("task"), previous.get("fields", [])
        save_json(pointer, {"task": task, "fields": fields, "checkpoint": path.name, **details})


def resume(root, chat):
    if not chat:
        return {"status": "unbound", "reason": "No Richy chat identity"}
    pointer = chat_path(root, chat)
    try:
        saved = json.loads(pointer.read_text())
    except FileNotFoundError:
        return {"status": "unbound", "reason": "This chat has no checkpoint in this checkout"}
    task = saved["task"]
    keys = saved["fields"]
    records = read(state_folder(root) / (identifier(task) + ".json")) if task else {}
    facts = {key: records.get(key, {"value": None, "source": None}) for key in keys}
    if not keys:
        facts = {k: v for k, v in records.items() if v["value"] is not None}
    return {"status": "bound", **saved, "current_facts": facts}


def capture(field):
    observation = json.load(sys.stdin, parse_float=str, parse_int=str)
    if not isinstance(observation, dict):
        raise ValueError("Expected a JSON object from the checked tool.")
    value = observation.get(field)
    if isinstance(value, bool):
        return json.dumps(value)
    if not isinstance(value, str):
        raise ValueError(f"Field {field!r} needs a concrete scalar value. The saved fact was preserved.")
    return value


def words(text):
    return " " + " ".join(re.findall(r"[^\W_]+", text.casefold())) + " "


def main(argv=None):
    parser = argparse.ArgumentParser(prog="richy state", description=__doc__)
    parser.add_argument("--local", action="store_true", help="use private state inside this checkout")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("tasks", help="find task names with saved state")
    for action, desc in [("keys", "list current field names"), ("get", "read one current fact and its source"),
                         ("find", "find current field names mentioned in a question"),
                         ("show", "read the current facts for a task"), ("set", "record or replace a fact"),
                         ("capture", "copy a named field from checked JSON on stdin"),
                         ("forget", "withdraw a fact and record why")]:
        cmd = sub.add_parser(action, help=desc)
        cmd.add_argument("task", type=identifier)
        if action == "find":
            cmd.add_argument("question", help="a question or brief to match against field names")
        if action in {"get", "set", "forget", "capture"}:
            cmd.add_argument("key", type=identifier)
        if action == "set":
            cmd.add_argument("value")
        if action == "capture":
            cmd.add_argument("field", help="top-level field in the tool's JSON object")
        if action in {"set", "forget", "capture"}:
            cmd.add_argument("--source", required=True)
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[1]
    folder = root / "memory/state" if args.local else state_folder(root)
    if args.action == "tasks":
        print("\n".join(sorted(p.stem for p in folder.glob("*.json"))))
        return 0
    path = folder / (args.task + ".json")
    if args.action in {"set", "forget", "capture"}:
        value = capture(args.field) if args.action == "capture" else getattr(args, "value", None)
        write(path, args.key, value, args.source)
        if not args.local and (root/"_tools/peer/cli.py").is_file():
            from peer.cli import corrected
            corrected(args.task)
        return 0
    records = read(path)
    current = {k: v for k, v in records.items() if v["value"] is not None}
    if args.action == "keys":
        print("\n".join(sorted(current)))
    elif args.action == "find":
        question = words(args.question)
        print(json.dumps(sorted(k for k in current if words(k) in question)))
    elif args.action == "get":
        record = current.get(args.key)
        if record is None:
            unknown = {"status": "unknown", "value": None, "source": None}
            if args.key in records:
                unknown["withdrawn_by"] = records[args.key]["source"]
            print(json.dumps(unknown))
            return 1
        print(json.dumps(record, ensure_ascii=False))
    else:
        print(json.dumps(current, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f"Cannot read or update Richy task state: {exc}", file=sys.stderr)
        sys.exit(2)
