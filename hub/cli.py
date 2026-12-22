"""Richy Hub. Use 'hub --help' to explore."""

import argparse
import getpass
import json
import os
from pathlib import Path
import sys
from . import diagnostics
from .client import Client, Project, workspace
from .files import Problem, atomic, require, safe_dest, slug
from .session import interact, binary


def parser():
    cmd = argparse.ArgumentParser(prog="richy hub", description=__doc__)
    sub = cmd.add_subparsers(dest="action")
    diagnostics.commands(sub)
    sub.add_parser("menu").add_argument("--plain", action="store_true", help="Use the numbered menu")
    for op in ("serve", "keys", "status", "devices", "providers"):
        sub.add_parser(op)
    for op in ("approve", "revoke"):
        sub.add_parser(op).add_argument("fingerprint")
    remote = sub.add_parser("remote", help="operate a trusted Linux Richy over tailnet SSH and tmux")
    remote.add_argument("target")
    remote.add_argument("project", type=slug)
    remote.add_argument("--folder", default="Richy")
    remote.add_argument("--provider", choices=("codex", "claude", "opencode"), default="codex")
    pair = sub.add_parser("pair")
    pair.add_argument("url")
    pair.add_argument("name")
    for op in (
        "init",
        "preview",
        "enable",
        "pull",
        "claim",
        "save",
        "release",
        "search",
        "note",
        "open",
        "recover",
    ):
        p = sub.add_parser(op)
        p.add_argument("project", type=slug)
        if op == "search":
            p.add_argument("query")
        if op == "note":
            p.add_argument("task", type=slug)
        if op == "open":
            p.add_argument("--provider", choices=("codex", "claude", "opencode", "grok"), default="codex")
            p.add_argument("--model", help="Provider model ID, required for Grok")
            p.add_argument(
                "--resume",
                action="store_true",
                help="Resume the exact local chat or use the synced direction",
            )
            p.add_argument(
                "--auto-review", action="store_true", help="Opt into Codex or Claude automatic review"
            )
        if op in ("enable", "recover"):
            p.add_argument("--confirm", action="store_true")
    for op in ("vault-add", "vault-check", "vault-sync", "vault-list", "vault-rotate"):
        p = sub.add_parser(op)
        if op in ("vault-add", "vault-check", "vault-rotate"):
            p.add_argument("name", type=slug)
    return cmd


def project_cmd(client, args, prepare=None):
    p = Project(client, args.project)
    op = args.action
    if op == "preview":
        return p.preview()
    if op == "search":
        return p.search(args.query)
    with p.exclusive():
        if op == "init":
            guide = safe_dest(p.root, "CONTEXT.md")
            require(not guide.exists(), "Already has a project guide.")
            require(not p.rpc("head")["rev"], "Project exists on the hub. Pull it.")
            atomic(
                guide,
                (
                    "# "
                    + p.name.replace("-", " ").title()
                    + "\n\n## Goal\n\n## Working folders\n\n## Current direction\n\nSee State/Direction.md after the first checkpoint.\n"
                ).encode(),
            )
            return p.preview()
        if op == "enable":
            require(
                args.confirm,
                "Review hub preview first. Then pass --confirm to include future eligible documents too.",
            )
            p.accept()
            return {"enabled": p.name}
        if op == "pull":
            return p.pull()
        if op == "recover":
            require(
                args.confirm and p.state.get("busy"),
                "Verify the interrupted provider stopped before using --confirm.",
            )
            p.state.pop("busy")
            p.persist()
            return {"result": "Cleared local interruption. Save or release the project."}
        require(not p.state.get("busy"), "Verify interrupted work and run hub recover.")
        if op == "claim":
            return p.acquire()
        if op in ("save", "release"):
            if op == "release":
                p.settle()
                require(p.rpc("head")["mine"], "This device does not own the project.")
            return p.save(release=op == "release")
        if op == "note":
            return p.checkpoint(args.task, input("Current direction: "), input("Why: "), input("Next: "))
        if op == "open":
            require(p.state.get("approved"), "Review and enable the project first.")
            return interact(
                p,
                args.provider,
                args.auto_review,
                args.model,
                args.resume,
                launch=prepare(args.provider, p.root) if prepare else None,
            )


def vault_cmd(c, args):
    if args.action == "vault-sync":
        return c.vault_sync()
    entries = c.call("vault-list")
    if args.action == "vault-list":
        return entries
    name = args.name
    v = entries.get(name, 0)
    if args.action == "vault-check":
        packet = c.call("vault-use", name=name, version=v)
        require(packet["value"], "Empty credential.")
        return {"entry": name, "verified": True, "version": v}
    require(
        (args.action == "vault-rotate") == bool(v),
        "Use vault-add for new entries and vault-rotate to replace.",
    )
    require(sys.stdin.isatty(), "Use an interactive terminal for masked entry.")
    value = getpass.getpass("Value (hidden, shared with all approved devices): ")
    result = c.call("vault-store", name=name, value=value, version=v)
    c.vault_sync()
    return result


def menu(client, prepare=None):
    while True:
        data = client.call("status")
        print("\nRICHY HUB   /   " + data["device"] + "   /   Self-hosted")
        print(
            "Environments    "
            + "   ".join(d["name"] + (" · recent" if d["recent"] else " · away") for d in data["devices"])
        )
        names = sorted(data["projects"])
        for i, name in enumerate(names, 1):
            row = data["projects"][name]
            print(f"  {i}. {name}  ·  r{row['rev']}  ·  {row['writer'] or 'available'}")
        print("Select a project or [N]ew  [S]ync vault  [R]efresh  [Q]uit")
        choice = input("> ").strip().lower()
        if choice == "q":
            return
        if choice == "s":
            print("Encrypted entries synced:", len(client.vault_sync()))
            continue
        if choice == "n":
            name = slug(input("Project name: "))
            print(project_cmd(client, parser().parse_args(["init", name])))
        elif choice.isdigit() and 0 < int(choice) <= len(names):
            name = names[int(choice) - 1]
        else:
            continue
        p = Project(client, name)
        with p.exclusive():
            if not p.state.get("approved"):
                print(json.dumps(p.preview(), indent=2))
                if input("Sync eligible documents including future additions? [y/N] ").lower() != "y":
                    continue
                p.accept()
            provider = input("Provider [codex] / claude / opencode / grok: ").strip() or "codex"
            require(provider in ("codex", "claude", "opencode", "grok"), "Unknown provider.")
            model = input("Model ID [client default, Grok requires xai/grok-...]: ").strip() or None
            auto = (
                provider in ("codex", "claude")
                and input("Request automatic review for this window? [y/N] ").lower() == "y"
            )
            resume = input("Resume the matching chat or shared handoff? [y/N] ").lower() == "y"
            interact(
                p, provider, auto, model, resume, launch=prepare(provider, p.root) if prepare else None
            )


def run(args, prepare=None):
    op = args.action
    if op in ("check", "kit", "doctor", "handoff", "audit"):
        return diagnostics.run(args)
    if op in ("serve", "keys", "devices", "approve", "revoke"):
        from .server import keys, serve
        from .store import Store

        require(
            os.getenv("RICHY_HUB_OPERATOR") == "1",
            "Use docker compose exec -T hub python -m hub for local administration.",
        )
        if op == "keys":
            return keys()
        if op == "serve":
            return serve(Path("/data"))
        return Store(Path("/data")).admin(op, getattr(args, "fingerprint", None))
    if op == "providers":
        result = {}
        for name in ("codex", "claude", "opencode"):
            try:
                binary(name)
                result[name] = "found"
            except Problem:
                result[name] = "missing"
        return result
    client = Client()
    if op == "remote":
        from .remote import attach

        client.call("status")
        return attach(args.target, args.folder, args.project, args.provider)
    if op == "pair":
        return client.pair(args.url, args.name)
    if op == "status":
        return {**client.call("status"), "folder": str(workspace()), "hub": client.config["url"]}
    if op in (None, "menu"):
        from . import picker

        if not getattr(args, "plain", False) and picker.supported():
            return picker.menu(client)
        return menu(client, prepare)
    if op.startswith("vault-"):
        return vault_cmd(client, args)
    return project_cmd(client, args, prepare)


def main(prepare=None):
    if os.name != "nt":
        os.umask(0o077)
    try:
        result = run(parser().parse_args(), prepare)
        if result is not None:
            print(json.dumps(result, ensure_ascii=True, indent=2))
    except (Problem, OSError, KeyError, ValueError) as exc:
        print(
            str(exc)
            if isinstance(exc, Problem)
            else "Operation failed. Check file access and service health.",
            file=sys.stderr,
        )
        sys.exit(2)
    except (EOFError, KeyboardInterrupt):
        sys.exit(130)
