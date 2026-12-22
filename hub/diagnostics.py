"""Local audits and diagnostics for the currently configured Hub only."""

import json
from pathlib import Path
import socket
import sys
from urllib.parse import urlsplit

from . import checks
from .client import Client, Project, url_check, workspace
from .files import Problem, json_bytes, manifest, require, scan, sha, slug, timestamp
from .library import Library


def commands(sub):
    sub.add_parser("doctor", help="check the configured Hub connection and device authorization")
    for name, description in (
        ("handoff", "verify a saved, released project without claiming it"),
        ("audit", "check local chat counts without printing messages"),
    ):
        cmd = sub.add_parser(name, help=description)
        cmd.add_argument("project", type=slug)
        if name == "audit":
            cmd.add_argument("--export", action="store_true", help="emit a reviewed aggregate only")
            cmd.add_argument("--confirm", action="store_true", help="confirm aggregate field review")
    cmd = sub.add_parser("check", help="check a JSON record on stdin or show an example")
    cmd.add_argument("topic", choices=checks.EXAMPLES)
    options = cmd.add_mutually_exclusive_group()
    options.add_argument("--example", action="store_true")
    options.add_argument("--template", action="store_true")
    cmd = sub.add_parser("kit", help="create a new folder with an offline check, example and template")
    cmd.add_argument("topic", choices=checks.EXAMPLES)
    cmd.add_argument("folder", type=Path)


def doctor(client):
    require(client.config, "Pair this device first.")
    target = urlsplit(url_check(client.config["url"]))
    port = target.port or (443 if target.scheme == "https" else 80)
    steps = checks.STEPS["connection"]
    try:
        addresses = socket.getaddrinfo(target.hostname, port, type=socket.SOCK_STREAM)
    except OSError:
        raise Problem("Name lookup failed. Check DNS and the network link.") from None
    # UDP connect selects a local route without sending a datagram.
    routed = False
    for family, _, _, _, address in addresses:
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as probe:
                probe.connect(address)
                routed = True
                break
        except OSError:
            continue
    require(routed, steps[0] + " " + steps[1])
    try:
        with socket.create_connection((target.hostname, port), timeout=5):
            pass
    except OSError:
        raise Problem(steps[2]) from None
    try:
        status = client.call("status")
        require(isinstance(status, dict) and status.get("device") == client.config["name"]
                and isinstance(status.get("projects"), dict), steps[3])
    except Problem:
        raise Problem(steps[3]) from None
    return dict(dns=True, route=True, endpoint=True, authenticated=True)


def audit(project, files):
    library = Library(project)
    indexed = saved = 0
    logs = set()
    seen = set()
    for key, item in library.items.items():
        if item["kind"] == "chat":
            logs.add(library.log_path(key))
            indexed += item["turns"]
            history = library.history(key)
            saved += len(history)
            for turn in history:
                # An exact replay may be imported by a second device.
                seen.add(sha(json_bytes([turn["at"], turn["user"], turn["assistant"]])))
    require(all(path in logs for path in files
                if path.startswith("State/Hub/Chat-") and path.endswith(".json")),
            "Unindexed conversation found. Reconcile the index before importing.")
    counts = dict(indexed=indexed, saved=saved, unique=len(seen))
    problem = checks.issue("chats", counts)
    if problem:
        raise Problem(problem)
    return dict(chats=len(logs), **counts)


def handoff(project):
    state = project.state
    require(not (state.get("pending") or state.get("busy")), checks.STEPS["handoff"][0])
    head = project.rpc("head")
    record = dict(local_rev=state["rev"], hub_rev=head["rev"], writer=head["writer"],
                  pending=False)
    problem = checks.issue("handoff", record)
    if problem:
        raise Problem(problem)
    require(state.get("gen") is None, "Reconcile the previous writer session before switching.")
    files = manifest(scan(project.root)[0])
    require(files == state["files"], "Local documents differ from the saved revision. Review them first.")
    require(project.rpc("fetch", rev=head["rev"])["files"] == files, "Saved manifest differs. Review first.")
    inventory = audit(project, files)
    require(project.rpc("head") == head, "Project changed during the check. Try again.")
    return dict(ready=True, revision=head["rev"], **inventory)


def aggregate(count, reviewed):
    record = {"topic": "chats", "date": timestamp()[:10], "count": count}
    problem = checks.issue("privacy", dict(reviewed=reviewed, fields=list(record)))
    if problem:
        raise Problem(problem)
    return record


def kit(topic, folder):
    require(not folder.exists() and not folder.is_symlink(), "Choose a new folder for this check.")
    script = Path(checks.__file__).with_suffix(".py").read_text(encoding="utf-8")
    script += f'\nif __name__ == "__main__":\n    raise SystemExit(standalone({topic!r}))\n'
    files = {
        "Tools/check.py": script,
        "Template.md": checks.template(topic),
        "Examples/input.json": json.dumps(checks.EXAMPLES[topic], indent=2) + "\n",
        "CONTEXT.md": (
            "# Hub " + topic + " check\n\n"
            "Copy the [template](Template.md) for each check. Start with the synthetic "
            "[example](Examples/input.json). Run the [helper](Tools/check.py) with Python 3, "
            "passing one JSON record on standard input. The helper only checks your observations. "
            "Exit 0 means pass. Keep copies with real data private.\n"
        ),
    }
    folder.mkdir(mode=0o700)
    for name, data in files.items():
        path = folder / name
        path.parent.mkdir(mode=0o700, exist_ok=True)
        with path.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(data)
    return dict(topic=topic, files=sorted(files))


def run(args):
    if args.action == "check":
        if args.example:
            return checks.EXAMPLES[args.topic]
        if args.template:
            print(checks.template(args.topic), end="")
            return
        problem = checks.inspect_input(args.topic, sys.stdin.buffer)
        if problem:
            raise Problem(problem)
        return dict(ok=True, topic=args.topic)
    if args.action == "kit":
        return kit(args.topic, args.folder)
    client = Client()
    if args.action == "doctor":
        return doctor(client)
    require((workspace() / args.project).is_dir(), "Pull this project on this device first.")
    project = Project(client, args.project)
    with project.exclusive():
        if args.action == "handoff":
            return handoff(project)
        require(not args.confirm or args.export, "Use --confirm with --export.")
        if args.export:
            require(args.confirm, "Review topic, date and count first. Add --confirm for aggregate output.")
        counts = audit(project, scan(project.root)[0])
        return aggregate(counts["saved"], args.confirm) if args.export else counts
