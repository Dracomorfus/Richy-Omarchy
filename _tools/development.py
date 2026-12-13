"""Offline inventory and opt-in dependency installation for Richy."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

PACKAGES = {
    "git": "git", "python3": "python", "fd": "fd", "desktop-file-validate": "desktop-file-utils",
    "rg": "ripgrep", "jq": "jq", "gpg": "gnupg", "ssh": "openssh", "tmux": "tmux",
    "gcc": "gcc", "make": "make", "curl": "curl", "unzip": "unzip", "xdg-open": "xdg-utils",
    "gh": "github-cli", "uv": "uv", "npm": "npm",
}
CLIENTS = {"codex": "openai-codex", "claude": "claude-code", "opencode": "opencode"}
ENTRIES = {"phone": "playwright-core/index.mjs", "marketplace": "api-anything/dist/cli.js"}


def node_ready():
    try:
        v = subprocess.run(["/usr/bin/node", "--version"], timeout=5, capture_output=True, text=True,
                           env={"PATH": "/usr/bin:/bin"}, check=True)
        match = re.match(r"v(\d+)\.(\d+)\.", v.stdout)
        return bool(match and tuple(map(int, match.groups())) >= (22, 13))
    except (OSError, subprocess.SubprocessError):
        return False


def locked(root, name):
    folder = root / "_tools" / name
    modules = folder / "node_modules"
    try:
        lock = json.loads((folder / "package-lock.json").read_text())["packages"]
        return (modules / ENTRIES[name]).is_file() and all(
            json.loads((modules / dep / "package.json").read_text())["version"]
            == lock["node_modules/" + dep]["version"] for dep in lock[""]["dependencies"])
    except (OSError, ValueError, TypeError, KeyError):
        return False


def plan(app, client):
    required = {**PACKAGES, client: CLIENTS[client]}
    missing = [package for binary, package in required.items() if not shutil.which(binary)]
    if not node_ready():
        missing.append("nodejs")
    if not any(shutil.which(name) for name in ("chromium", "google-chrome", "google-chrome-stable")):
        missing.append("chromium")
    libraries = [name for name in ENTRIES if not locked(app.ROOT, name)]
    sdk = app.SDK.replace("==", "-")
    if not (app.TRACE.is_file() and any(app.TRACE.parents[1].glob(f"lib/python*/site-packages/{sdk}.dist-info/METADATA"))):
        libraries.append(app.SDK)
    manual = []
    if sys.version_info < (3, 11):
        manual.append("Python 3.11+")
    if missing and not shutil.which("omarchy"):
        manual.append("Install listed packages using your system package manager")
    return {"client": client, "packages": missing, "libraries": libraries, "manual": manual,
            "ready": not (missing or libraries or manual),
            "optional": {"social_chrome": os.access("/opt/google/chrome/chrome", os.X_OK),
                         "android_kvm": os.access("/dev/kvm", os.R_OK | os.W_OK)}}


def install(app, client, review=True):
    before = plan(app, client)
    if before["ready"]:
        print("Development dependencies ready.")
        return True
    print("Missing development dependencies (Omarchy packages and local libraries)")
    print(json.dumps(before, indent=2))
    if review and not app.yes("Install these dependencies now? npm ci replaces the listed local module trees."):
        return False
    if before["manual"]:
        raise ValueError("Complete the manual steps, then retry ./richy setup --dev.")
    if before["packages"]:
        subprocess.run(["omarchy", "pkg", "add", *before["packages"]], check=True)
    for lib in before["libraries"]:
        if lib == app.SDK:
            app.ensure_sdk()
        else:
            subprocess.run(["npm", "ci", "--ignore-scripts", "--no-fund", "--no-audit",
                            "--prefix", app.ROOT / "_tools" / lib], check=True)
    after = plan(app, client)
    if not after["ready"]:
        raise ValueError("Still missing after installation: " + json.dumps(after))
    print("Development dependencies ready.")
    return True
