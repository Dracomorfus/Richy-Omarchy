"""Offline inventory and opt-in dependency installation for Richy."""
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys

import package_setup

PACKAGES = {
    "git": "git", "python3": "python", "fd": "fd", "desktop-file-validate": "desktop-file-utils",
    "rg": "ripgrep", "jq": "jq", "gpg": "gnupg", "ssh": "openssh", "tmux": "tmux",
    "gcc": "gcc", "make": "make", "curl": "curl", "unzip": "unzip", "xdg-open": "xdg-utils",
    "gh": "github-cli", "uv": "uv", "npm": "npm",
}
CLIENTS = {"codex": "openai-codex", "claude": "claude-code", "opencode": "opencode"}
CLIENT_LABELS = {"codex": "Codex CLI", "claude": "Claude Code CLI", "opencode": "OpenCode CLI"}
ENTRIES = {"phone": "playwright-core/index.mjs", "marketplace": "api-anything/dist/cli.js"}


def node_ready():
    binary = shutil.which("node")
    if not binary:
        return False
    try:
        v = subprocess.run([binary, "--version"], timeout=5, capture_output=True, text=True,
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
    found = [binary for binary in required if shutil.which(binary)]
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
    return {"client": client, "found": found, "packages": missing, "libraries": libraries, "manual": manual,
            "ready": not (missing or libraries or manual),
            "optional": {"social_chrome": os.access("/opt/google/chrome/chrome", os.X_OK),
                         "android_kvm": os.access("/dev/kvm", os.R_OK | os.W_OK)}}


def core_plan(client):
    """Check only the runtime needed to open the selected chat client."""
    found = []
    missing = []
    if shutil.which("git"):
        found.append("Git")
    else:
        missing.append("git")
    if shutil.which(client):
        found.append(CLIENT_LABELS[client])
    else:
        missing.append(CLIENTS[client])
    manual = []
    if sys.version_info < (3, 11):
        manual.append("Python 3.11 or newer")
    else:
        found.append(f"Python {sys.version_info.major}.{sys.version_info.minor}")
    return {
        "client": client,
        "found": found,
        "packages": missing,
        "manual": manual,
        "ready": not (missing or manual),
    }


def show_plan(plan):
    if plan.get("found"):
        print("Found: " + ", ".join(plan["found"]))
    if plan["packages"]:
        print("Missing: " + ", ".join(plan["packages"]))
    for requirement in plan["manual"]:
        print("Required: " + requirement)
    if plan["manual"]:
        packages = plan["packages"] + ["python"]
        if shutil.which("omarchy"):
            print("Manual steps: " + " ".join(["omarchy", "pkg", "add", *packages]))
        else:
            print("Omarchy's package manager isn't available; nothing was installed.")
            package_setup.show_manual(packages)
    elif plan["packages"]:
        if shutil.which("omarchy"):
            print("Install action: " + " ".join(["omarchy", "pkg", "add", *plan["packages"]]))
        else:
            print("Omarchy's package manager isn't available; nothing was installed.")
            package_setup.show_manual(plan["packages"])


def show_library_actions(app, libraries):
    for lib in libraries:
        if lib == app.SDK:
            if not app.TRACE.exists():
                print("Install action: " + shlex.join(
                    ["uv", "venv", "--python", sys.executable, str(app.TRACE.parents[1])]
                ))
            print("Install action: " + shlex.join(
                ["uv", "pip", "install", "--python", str(app.TRACE), lib]
            ))
        else:
            print("Install action: " + shlex.join([
                "npm", "ci", "--ignore-scripts", "--no-fund", "--no-audit",
                "--prefix", str(app.ROOT / "_tools" / lib),
            ]))


def install_core(client, *, review=True):
    before = core_plan(client)
    show_plan(before)
    if before["ready"]:
        return True
    if before["manual"]:
        return False
    if before["packages"] and not package_setup.install_missing(
            before["packages"], purpose="core chat", review=review, announce=False):
        return False
    after = core_plan(client)
    if not after["ready"]:
        raise ValueError("Core chat is still missing: " + ", ".join(after["packages"] + after["manual"]))
    return True


def install(app, client, review=True):
    before = plan(app, client)
    if before["ready"]:
        print("Development dependencies ready.")
        return True
    print("Review the optional development and test tools before installing them.")
    show_plan(before)
    if before["libraries"]:
        print("Missing locked libraries: " + ", ".join(before["libraries"]))
        show_library_actions(app, before["libraries"])
    if before["manual"]:
        package_setup.show_manual(["python"])
        print("Install the prerequisite, then retry ./richy setup --dev.")
        return False
    if before["packages"] and not shutil.which("omarchy"):
        print("Install the listed packages manually, then retry ./richy setup --dev.")
        return False
    if review and not app.yes(
            "Install the listed development packages and locked libraries now? npm ci replaces their local module trees."):
        return False
    if before["packages"]:
        if not package_setup.install_missing(
                before["packages"], purpose="development", review=False, announce=False):
            return False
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
