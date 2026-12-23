"""Opt-in encrypted Richy snapshots and on-demand workspace sync."""
import argparse
import base64
from datetime import datetime, timezone
import fcntl
import getpass
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
import warnings

import connections
import desktop_options
import package_setup

ROOT = Path(__file__).resolve().parents[1]
LOCAL = Path.home() / ".local/share/richy/backups"
LIMIT = 700_000  # Leave room for base64 in GitHub's Contents API.
NAME = re.compile(r"richy-[0-9]{8}T[0-9]{12}Z-[a-f0-9]{12}\.gpg")
NOTE = re.compile(r"(memory/entries|03_handoff/records)/[0-9]{8}T[0-9]{12}Z-[a-f0-9]{32}\.md")
PREFS = {"tracker", "langfuse", "slots", "project", "repository", "auto_file", "model", "provider"}
DESKTOP = {"shortcut", "terminal_shortcut", "global_command", "autostart", "replace_quake"}


def config_path():
    return connections.settings_file(ROOT).with_name("richy-backup.json")


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def check(data):
    if (not isinstance(data, dict) or set(data) != {"version", "preferences", "desktop", "notes"}
            or data["version"] != 1):
        raise ValueError("Unsupported backup format.")
    prefs = connections.validate(data["preferences"])
    if prefs.keys() - PREFS or ("repository" in prefs and prefs["tracker"] != "github"):
        raise ValueError("Unexpected settings.")
    desktop = data["desktop"]
    if desktop is not None:
        if not isinstance(desktop, dict) or desktop.keys() != DESKTOP:
            raise ValueError("Invalid desktop settings.")
        for key, value in desktop.items():
            if key in desktop_options.LABELS:
                if value is not None and (not isinstance(value, str) or desktop_options.chord(value) != value):
                    raise ValueError("Invalid shortcut.")
            elif type(value) is not bool:
                raise ValueError("Invalid desktop option.")
    notes = data["notes"]
    if not isinstance(notes, dict) or any(not NOTE.fullmatch(k) or not isinstance(v, str)
                                         for k, v in notes.items()):
        raise ValueError("Invalid workspace records.")
    if len(encode(data)) > LIMIT:
        raise ValueError("Snapshot exceeds 700 KB. Choose settings only.")
    return data


def capture(workspace):
    prefs = connections.read(ROOT)
    path, options = desktop_options.read_options(ROOT)
    desktop = {k: options[k] for k in DESKTOP} if path.exists() else None
    notes = {}
    if workspace:
        total = 0
        for folder in ("memory/entries", "03_handoff/records"):
            directory = ROOT / folder
            if directory.resolve() != directory:
                raise ValueError("Linked workspace folders cannot be backed up.")
            for file in sorted(directory.glob("*.md")):
                key = file.relative_to(ROOT).as_posix()
                if NOTE.fullmatch(key) and not file.is_symlink() and file.is_file():
                    total += file.stat().st_size
                    if total > LIMIT:
                        raise ValueError("Workspace notes exceed 700 KB. Choose settings only.")
                    notes[key] = file.read_text()
    return check(dict(version=1, preferences=prefs, desktop=desktop, notes=notes))


def crypt(blob, password, decrypt=False):
    """Keep plaintext in memory. Supply the passphrase only through an inherited pipe."""
    if not password or len(password) > 1024 or any(c in password for c in b"\0\n\r"):
        raise ValueError("Invalid passphrase.")
    with tempfile.TemporaryDirectory() as home:
        read, write = os.pipe()
        try:
            with os.fdopen(write, "wb") as stream:
                stream.write(password + b"\n")
            command = ["gpg", "--no-options", "--homedir", home, "--batch", "--no-autostart",
                       "--no-symkey-cache", "--pinentry-mode", "loopback", "--passphrase-fd", str(read),
                       "--max-output", str(LIMIT + 4096)]
            if decrypt:
                command += ["--status-fd", "2", "--decrypt"]
            else:
                command += ["--rfc4880", "--s2k-count", "65011712", "--cipher-algo", "AES256",
                            "--compress-algo", "none", "--symmetric", "--output", "-"]
            p = subprocess.run(command, input=blob, capture_output=True, pass_fds=(read,), timeout=30)
        finally:
            os.close(read)
    if p.returncode or not p.stdout or (decrypt and b"[GNUPG:] GOODMDC" not in p.stderr.splitlines()):
        raise ValueError("GnuPG failed. Check the passphrase and snapshot integrity.")
    return p.stdout


def external(*args, body=None):
    result = subprocess.run(args, input=body, capture_output=True, timeout=100)
    if result.returncode:
        raise ValueError(f"{args[0]} failed. Check sign-in, permissions and destination.")
    return result.stdout


def github(endpoint, data=None, method="POST"):
    args = ["gh", "api", "--hostname", "github.com", endpoint]
    if data is not None:
        return json.loads(external(*args, "--method", method, "--input", "-", body=encode(data)))
    return json.loads(external(*args))


def drive_names():
    return external("rclone", "listremotes", "--type", "drive", "--exact").decode().splitlines()


def destination(config):
    kind, target = config["kind"], config["target"]
    if kind == "local" and not target:
        return ""
    if kind == "drive" and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", target):
        if target + ":" not in drive_names():
            raise ValueError("Choose a configured Google Drive remote using rclone config.")
        return target + ":Richy-Backups"
    if kind == "github" and re.fullmatch(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", target):
        repo = github("repos/" + target)
        if (repo.get("private") is not True or repo.get("full_name", "").lower() != target.lower()
                or repo.get("owner", {}).get("login") != github("user")["login"]):
            raise ValueError("Choose your own private backup repository.")
        return "repos/" + target + "/contents"
    raise ValueError("Unknown backup destination.")


def listing(config):
    remote = destination(config)
    if config["kind"] == "github":
        rows = github(remote)
        if len(rows) >= 1000:
            raise ValueError("Repository listing limit reached. Start a new backup repository.")
        names = [row["name"] for row in rows if row["type"] == "file"]
    elif remote:
        names = external("rclone", "lsf", "--files-only", remote).decode().splitlines()
    else:
        names = [p.name for p in LOCAL.glob("*.gpg") if p.is_file() and not p.is_symlink()]
    names = sorted(name for name in names if NAME.fullmatch(name))
    if len(names) != len(set(names)):
        raise ValueError("Duplicate snapshot names. Resolve them before syncing.")
    return names


def read(config, name):
    if not NAME.fullmatch(name):
        raise ValueError("Invalid snapshot name.")
    remote = destination(config)
    if config["kind"] == "github":
        row = github(remote + "/" + name)
        if row.get("encoding") != "base64" or row.get("type") != "file":
            raise ValueError("Expected a small GitHub file.")
        blob = base64.b64decode(row["content"])
    elif remote:
        blob = external("rclone", "cat", "--count", str(LIMIT + 4097), remote + "/" + name)
    else:
        path = LOCAL / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > LIMIT + 4096:
            raise ValueError("Invalid local snapshot.")
        blob = path.read_bytes()
    if not 0 < len(blob) <= LIMIT + 4096:
        raise ValueError("Invalid snapshot size.")
    return blob


def store(config, blob):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    name = f"richy-{stamp}-{uuid.uuid4().hex[:12]}.gpg"
    remote = destination(config)
    if config["kind"] == "github":
        github(remote + "/" + name, dict(message="Save encrypted Richy preferences",
               content=base64.b64encode(blob).decode()), "PUT")
    elif remote:
        with tempfile.NamedTemporaryFile() as tmp:
            tmp.write(blob)
            tmp.flush()
            external("rclone", "copyto", "--immutable", tmp.name, remote + "/" + name)
    else:
        LOCAL.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (LOCAL / name).open("xb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(blob)
    if read(config, name) != blob:
        raise ValueError("Snapshot readback failed.")
    return name


def configure(yes):
    print("Encrypted snapshots include Richy preferences and installer-managed desktop choices.")
    print("Keep your passphrase separately. It cannot be recovered.")
    kind = input("Destination [local/github/drive] or Enter to cancel: ").strip().lower()
    if not kind:
        return
    if kind not in ("local", "github", "drive"):
        raise ValueError("Choose local, github or drive.")
    if not shutil.which("gpg") and not package_setup.install_missing(
            ["gnupg"], purpose="encrypted backups", review=True):
        raise ValueError("Install gnupg manually, then retry backup setup.")
    if not shutil.which("gpg"):
        raise ValueError("gnupg is still missing after installation.")
    target = ""
    if kind == "github":
        if not shutil.which("gh"):
            if not package_setup.install_missing(
                    ["github-cli"], purpose="GitHub backup", review=True):
                raise ValueError("Install github-cli manually, then retry backup setup.")
            if not shutil.which("gh"):
                raise ValueError("GitHub CLI is still missing after installation.")
        login = github("user")["login"]
        name = input(f"Dedicated backup repository under {login} [richy-backups]: ").strip() or "richy-backups"
        if not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,90}", name):
            raise ValueError("Use a repository name without owner or URL.")
        target = login + "/" + name
        try:
            origin = connections.github_origin(ROOT)
        except ValueError:
            origin = None
        if origin and target.lower() == origin.lower():
            raise ValueError("Choose a separate backup repository.")
        if yes(f"Create a new private repository {target} on GitHub? Choose no to use an existing one."):
            github("user/repos", dict(name=name, private=True, auto_init=True))
    if kind == "drive":
        if not shutil.which("rclone"):
            if not package_setup.install_missing(
                    ["rclone"], purpose="Google Drive backup", review=True):
                raise ValueError("Install rclone manually, then retry backup setup.")
            if not shutil.which("rclone"):
                raise ValueError("rclone is still missing after installation.")
        if yes("Open rclone config to connect a Google Drive account?"):
            subprocess.run(["rclone", "config"], check=True)
        print("Drive remotes:", ", ".join(drive_names()))
        target = input("Google Drive remote name: ").strip().removesuffix(":")
    cfg = dict(kind=kind, target=target, workspace=False)
    remote = destination(cfg)
    if kind == "drive":
        if not yes(f"Use {remote} and create this folder if missing?"):
            return
        external("rclone", "mkdir", remote)
    cfg["workspace"] = yes("Also include memory and handoff Markdown? They can contain private task details.")
    desktop_options.put(config_path(), json.dumps(cfg), 0o600)
    print("Saved destination. Run ./richy backup sync to review the first transfer.")


def desktop_args(options):
    args = ["--global-command" if options["global_command"] else "--no-global-command",
            "--autostart" if options["autostart"] else "--no-autostart",
            "--terminal-shortcut", options["terminal_shortcut"] or "off"]
    args += ["--shortcut", options["shortcut"]] if options["shortcut"] else ["--no-dropdown"]
    if options["replace_quake"]:
        args.append("--replace-quake")
    return args


LOCAL_ONLY = {"kind": "local", "target": ""}


def restore(data, current, password, yes):
    prefs = data["preferences"]
    if prefs["tracker"] == "github" and connections.github_origin(ROOT).lower() != prefs["repository"].lower():
        raise ValueError("The saved tracker belongs to another origin. Check your private clone.")
    print("Preferences to restore:", json.dumps(prefs, sort_keys=True))
    if prefs.get("auto_file") or prefs["langfuse"]:
        print("Future tests can publish issues or traces with your local credentials.")
    additions = {}
    for key, text in data["notes"].items():
        path = ROOT / key
        if path.resolve() != path or (path.exists() and path.read_text() != text):
            raise ValueError("Conflicting or linked workspace record. No files changed.")
        if not path.exists():
            additions[path] = text
    print(f"Add {len(additions)} workspace records. Keep all existing records.")
    desktop = data["desktop"]
    command = None
    if desktop is not None and desktop != current["desktop"]:
        print("Desktop preferences:", json.dumps(desktop, sort_keys=True))
        if yes("Preview and include these managed desktop changes?"):
            command = [ROOT / "richy", "setup", *desktop_args(desktop)]
            subprocess.run([*command, "--desktop-plan"], check=True)
    if not yes("Create a local encrypted recovery copy and apply the reviewed settings?"):
        print("Cancelled. No changes.")
        return False
    if capture(True if current["notes"] or additions else False) != current:
        raise ValueError("Local preferences changed. Review again.")
    recovery = current.copy()
    if command and recovery["desktop"] is None:
        recovery["desktop"] = dict(global_command=False, autostart=False, shortcut=None,
                                   terminal_shortcut=None, replace_quake=False)
    name = store(LOCAL_ONLY, crypt(encode(recovery), password))
    print("Local recovery copy:", name)
    created = []
    try:
        for path, text in additions.items():
            path.parent.mkdir(exist_ok=True, parents=True, mode=0o700)
            with path.open("x") as out:
                created.append(path)
                out.write(text)
        if command:
            subprocess.run([*command, "--non-interactive"], check=True)
        connections.save(ROOT, prefs)
    except BaseException:
        for path in created:
            if path.read_text() == additions[path]:
                path.unlink()
        raise
    return True


def password_for(new):
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        key = getpass.getpass("Backup passphrase: ").encode()
        if new and (len(key) < 12 or key != getpass.getpass("Repeat passphrase: ").encode()):
            raise ValueError("Use matching passphrases of at least 12 bytes.")
        return key


def transfer(config, action, name, yes):
    names = listing(config)
    if action == "list":
        print("\n".join(reversed(names)) or "No snapshots yet.")
        return
    if name and name not in names:
        raise ValueError("Use a snapshot name from ./richy backup list.")
    if not names and action == "restore":
        raise ValueError("No snapshots to restore.")
    current = capture(config["workspace"])
    print("Destination:", config["target"] or str(LOCAL), "• Local records:", len(current["notes"]))
    if action == "sync" and not names:
        action = "save"
    if action == "save":
        if not yes("Save a new encrypted snapshot here?"):
            return
        password = password_for(True)
    else:
        name = name or names[-1]
        print("Selected snapshot:", name)
        password = password_for(False)
        data = check(json.loads(crypt(read(config, name), password, True)))
        if data["notes"] and not config["workspace"]:
            raise ValueError("This snapshot includes workspace notes. Enable that option to restore.")
        if action == "sync":
            if data == current:
                print("Already in sync.")
                return
            print("Local and saved data differ. Remote preferences:", json.dumps(data["preferences"]))
            print("Remote desktop choices:", json.dumps(data["desktop"]), "• Records:", len(data["notes"]))
            action = input("Type save to upload local, restore to pull, or Enter to cancel: ").strip()
            if action not in ("save", "restore"):
                return
            if action == "save":
                # A second machine's notes must never disappear from the latest snapshot.
                for key, value in data["notes"].items():
                    if current["notes"].get(key) != value:
                        raise ValueError("Restore to merge remote notes first, then sync again.")
    if listing(config) != names:
        raise ValueError("Snapshot list changed. Review again before transferring.")
    if action == "restore":
        if restore(data, current, password, yes):
            print("Restored. Run ./richy setup --check on this machine.")
    else:
        blob = crypt(encode(current), password)
        if crypt(blob, password, True) != encode(current):
            raise ValueError("Backup encryption check failed.")
        print("Saved and verified:", store(config, blob))


def main():
    from setup import yes
    parser = argparse.ArgumentParser(prog="richy backup", description=__doc__)
    parser.add_argument("action", choices=("setup", "list", "save", "restore", "sync"))
    parser.add_argument("snapshot", nargs="?", help="exact name for restore (default latest)")
    parser.add_argument("--local", action="store_true", help="use local snapshots, including recovery copies")
    args = parser.parse_args()
    if args.snapshot and args.action != "restore":
        parser.error("Only restore takes a snapshot name.")
    if args.action != "list" and not (sys.stdin.isatty() and sys.stdout.isatty()):
        parser.error("Open a terminal for confirmations and hidden passphrase entry.")
    os.umask(0o077)
    path = config_path()
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.action == "setup":
            if args.local:
                parser.error("Choose local inside setup.")
            return configure(yes)
        cfg = json.loads(path.read_text()) if path.exists() else dict(LOCAL_ONLY, workspace=False)
        if (not isinstance(cfg, dict) or cfg.keys() != {"kind", "target", "workspace"}
                or type(cfg.get("workspace")) is not bool or not isinstance(cfg["target"], str)):
            raise ValueError("Run ./richy backup setup to reset the destination.")
        if args.local:
            cfg.update(LOCAL_ONLY)
        transfer(cfg, args.action, args.snapshot, yes)


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        sys.exit("Backup stopped.")
    except (OSError, ValueError, KeyError, TypeError, getpass.GetPassWarning, subprocess.SubprocessError) as error:
        sys.exit(f"Backup stopped: {error}")
