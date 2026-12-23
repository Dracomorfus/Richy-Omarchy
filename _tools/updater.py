"""Preview and test origin/main. Scheduled updates activate only on a fresh launcher start."""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
LATEST = "refs/richy/update/latest"
CHECKED = "refs/richy/update/tested"
PRIVATE = (".richy-runtime/", ".aws/", "memory/entries/", "memory/state/", "03_handoff/records/")


def git(root, *args, timeout=30):
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    p = subprocess.run(["git", "-C", root, *args], capture_output=True, env=env, timeout=timeout)
    if p.returncode:
        raise ValueError(f"Git {args[0]} failed. Check the branch, origin and credentials.")
    return os.fsdecode(p.stdout).rstrip("\n")


def directory(root):
    return Path(git(root, "rev-parse", "--absolute-git-dir"))


def state(root):
    path = directory(root) / "richy-update.json"
    return json.loads(path.read_text()) if path.exists() else {}


def save(root, data):
    path = directory(root) / "richy-update.json"
    with NamedTemporaryFile("w", dir=path.parent, delete=False) as out:
        json.dump(data, out, indent=2)
    os.replace(out.name, path)


@contextmanager
def lock(root):
    with (directory(root) / "richy-update.lock").open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("Another update is running.") from exc
        yield


def enabled(root):
    return bool(state(root).get("source"))


def origin(root):
    # Never store credential-bearing URLs. Local mirrors also support offline deployments.
    url = git(root, "remote", "get-url", "--all", "origin")
    if not (re.fullmatch(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
                         r"[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+/?", url)
            or (url.startswith("/") and url.isprintable() and Path(url).is_dir())):
        raise ValueError("Use a single GitHub HTTPS or SSH origin without tokens, or a local Git mirror.")
    return url


def units(root):
    path = str(root)
    if any(char in path for char in '"$%\\\n\r') or not path.isprintable():
        raise ValueError("Unsupported checkout path for a systemd user timer.")
    unit = "richy-update-" + hashlib.sha256(os.fsencode(root)).hexdigest()[:12]
    folder = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd/user"
    return {folder / (unit + ".service"): f"""[Unit]
Description=Test updates for Richy

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 "{path}/_tools/updater.py" stage
TimeoutStartSec=30min
Nice=10
UMask=0077
""", folder / (unit + ".timer"): """[Unit]
Description=Check Richy for updates daily

[Timer]
OnCalendar=daily
RandomizedDelaySec=15min
Persistent=true

[Install]
WantedBy=timers.target
"""}


def systemctl(*args):
    subprocess.run(["systemctl", "--user", *args], check=True, timeout=30)


def configure(root, enable):
    with lock(root):
        data = state(root)
        files = units(root)
        service, timer = files
        for file, content in files.items():
            if file.is_symlink() or (file.exists() and file.read_text() != content):
                raise ValueError("Keeping an edited update unit. Review " + file.name)
        if not enable:
            if timer.exists():
                systemctl("disable", "--now", timer.name)
            data.pop("source", None)
            data.pop("pending", None)
            save(root, data)
            for file in files:
                file.unlink(missing_ok=True)
            systemctl("daemon-reload")
            return
        url = origin(root)
        if git(root, "branch", "--show-current") != "main":
            raise ValueError("Enable updates from main.")
        created = []
        try:
            for file, content in files.items():
                file.parent.mkdir(parents=True, exist_ok=True)
                if not file.exists():
                    with file.open("x") as out:
                        created.append(file)
                        out.write(content)
            systemctl("daemon-reload")
            systemctl("enable", "--now", timer.name)
            if url != data.get("source"):
                data.pop("pending", None)
            save(root, dict(data, source=url))
        except BaseException:
            for file in created:
                file.unlink(missing_ok=True)
            raise


def guard(root, expected=None):
    d = directory(root)
    if git(root, "branch", "--show-current") != "main" or any(
            (d / path).exists() for path in ("MERGE_HEAD", "REVERT_HEAD", "CHERRY_PICK_HEAD",
                                             "rebase-merge", "rebase-apply", "sequencer", "index.lock")):
        raise ValueError("Finish Git operations and switch to main before updating.")
    if git(root, "status", "--porcelain=v1", "-z", "--untracked-files=normal", "--ignore-submodules=none"):
        raise ValueError("Working tree has changes. Keep or commit your work before updating.")
    head = git(root, "rev-parse", "HEAD")
    if expected is not None and head != expected:
        raise ValueError("The checkout moved. Review the update again.")
    return head


def protect(root, old, new):
    # Guard ignored files too, including machine-specific directories and their symlink parents.
    for filename in git(root, "diff", "--name-only", "--no-renames", "-z", old, new).split("\0"):
        if not filename:
            continue
        if (filename.startswith(PRIVATE) or filename.split("/")[-1] == ".env"
                or (filename.startswith(".codex/") and filename != ".codex/hooks.json")):
            raise ValueError("Update touches private runtime files.")
    for filename in git(root, "diff", "--name-only", "--diff-filter=A", "--no-renames",
                        "-z", old, new).split("\0"):
        if filename and os.path.lexists(root / filename):
            raise ValueError("Update would replace a local file.")


def preview(root):
    old = git(root, "rev-parse", "HEAD")
    git(root, "fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head",
        "origin", "+refs/heads/main:" + LATEST, timeout=120)
    new = git(root, "rev-parse", LATEST)
    if new == old:
        return dict(status="current", commit=old)
    try:
        git(root, "merge-base", "--is-ancestor", old, new)
    except ValueError as exc:
        raise ValueError("origin/main is not a fast-forward. Review local commits manually.") from exc
    return dict(status="available", base=old, target=new,
                changes=git(root, "log", "-n", "20", "--format=%h %s", old + ".." + new).splitlines(),
                summary=git(root, "diff", "--shortstat", old, new))


def verify(root, *args, env=None):
    result = subprocess.run([root / "richy", *args], cwd=root, env=env, timeout=1200,
                            stdin=subprocess.DEVNULL, capture_output=True)
    if result.returncode:
        raise ValueError("Validation failed at ./richy " + " ".join(args))


def preflight(root, target):
    print("Checking the candidate in a temporary checkout…", file=sys.stderr, flush=True)
    with TemporaryDirectory(prefix="richy-verify-") as folder:
        tree = Path(folder) / "candidate"
        git(root, "clone", "--quiet", "--shared", "--no-checkout", "--", str(root), str(tree))
        git(tree, "checkout", "--quiet", "--detach", target)
        env = dict(HOME=folder, PATH=os.environ["PATH"], LANG="C.UTF-8",
                   GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1")
        verify(tree, "setup", "--check", "--config-only", env=env)
        verify(tree, "regress", "--offline", env=env)


def rollback(root, data):
    pair = data.get("previous")
    if not pair:
        raise ValueError("No matching installed update to roll back.")
    old, new = pair
    guard(root, new)
    git(root, "merge-base", "--is-ancestor", old, new)
    protect(root, new, old)
    git(root, "reset", "--keep", old)
    data.pop("previous")
    data.pop("pending", None)
    data["held"] = new
    save(root, data)
    return dict(status="rolled back", commit=old, held=new)


def install(root, data, old, new):
    guard(root, old)
    if git(root, "rev-parse", CHECKED) != new:
        raise ValueError("The tested revision changed. Run update apply again.")
    protect(root, old, new)
    git(root, "merge", "--ff-only", "--no-overwrite-ignore", new)
    data["previous"] = [old, new]
    data.pop("pending", None)
    data.pop("held", None)
    save(root, data)
    try:
        verify(root, "setup", "--check", "--config-only")
        verify(root, "skills")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        rollback(root, data)
        raise ValueError("Installed checks failed. Rolled back to " + old[:12]) from exc
    return dict(status="installed", commit=new, previous=old)


def run(root, action):
    data = state(root)
    if action == "status":
        return dict(automatic=bool(data.get("source")), timer=list(units(root))[-1].name,
                    pending=data.get("pending"), previous=data.get("previous"), held=data.get("held"))
    if action == "rollback":
        return rollback(root, data)
    if action == "activate" and not (data.get("source") and data.get("pending")):
        return None
    if action == "stage" and not data.get("source"):
        raise ValueError("Automatic updates are disabled.")
    url = origin(root)
    if data.get("source") and data["source"] != url:
        raise ValueError("Origin changed. Review it and enable updates again to trust it.")
    if action == "activate":
        return install(root, data, *data["pending"])
    if action != "check":
        guard(root)
    result = preview(root)
    if action == "check":
        return result
    if data.pop("pending", None):
        save(root, data)
    if result["status"] == "current":
        return result
    old, new = result["base"], result["target"]
    if action == "stage" and new == data.get("held"):
        return dict(status="held after rollback", commit=new)
    protect(root, old, new)
    preflight(root, new)
    if origin(root) != url:
        raise ValueError("Origin changed while testing.")
    guard(root, old)
    git(root, "update-ref", CHECKED, new)
    if action == "stage":
        save(root, dict(data, pending=[old, new]))
        return dict(status="ready for next chat", commit=new)
    return install(root, data, old, new)


def main():
    parser = argparse.ArgumentParser(prog="richy update", description=__doc__)
    parser.add_argument("action", choices=("check", "apply", "rollback", "status", "stage", "activate"),
                        default="check", nargs="?")
    args = parser.parse_args()
    os.umask(0o077)
    if args.action == "activate" and not state(ROOT).get("pending"):
        return
    with lock(ROOT):
        result = run(ROOT, args.action)
        if result:
            print(json.dumps(result, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError, KeyboardInterrupt) as error:
        sys.exit(f"Update stopped: {error}")
