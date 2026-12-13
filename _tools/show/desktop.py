"""Launch a specific item through Omarchy and check the resulting Hyprland window."""

import json
import os
import re
import shlex
import shutil
import subprocess
import time
from pathlib import Path

WEB_CLASS = "richy-show-web"
SILENT = 'workspace="3 silent",no_initial_focus=true,focus_on_activate=false,float=true'
WEB_ROOT = Path.home() / ".local/share/richy/show-web"


class DesktopError(Exception):
    pass


def hypr(*args):
    instance = [] if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") else ["-i", "0"]
    p = subprocess.run(
        ["hyprctl", *instance, *args], capture_output=True, text=True, timeout=6, check=False
    )
    if p.returncode:
        raise DesktopError("desktop_unavailable")
    if args[0] == "eval":
        if p.stdout.strip() != "ok":
            raise DesktopError("dispatch_failed")
        return
    return json.loads(p.stdout)


def clients():
    return {w["address"]: w for w in hypr("-j", "clients") if w["mapped"]}


def web_command(url):
    handler = subprocess.check_output(["omarchy-cmd-default-browser"], text=True, timeout=4).strip()
    binary = {
        "google-chrome.desktop": "/opt/google/chrome/chrome",
        "chromium.desktop": "/usr/bin/chromium",
    }.get(handler)
    if not binary or not Path(binary).is_file():
        # Omarchy's ordinary browser launcher explicitly focuses existing windows.
        raise DesktopError("silent_browser_unavailable")
    WEB_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    if WEB_ROOT.is_symlink() or WEB_ROOT.stat().st_uid != os.getuid() or WEB_ROOT.stat().st_mode & 0o077:
        raise DesktopError("unsafe_browser_directory")
    # This covers later windows handed to the running profile by Chrome's singleton.
    hypr(
        "eval",
        "if not richy_show_rule then richy_show_rule = hl.window_rule({"
        'name="richy-show-page",match={class="^richy-show-web$"},'
        + SILENT
        + "}) end assert(richy_show_rule:is_enabled())",
    )
    return [
        binary,
        "--user-data-dir=" + str(WEB_ROOT),
        "--class=" + WEB_CLASS,
        "--ozone-platform=x11",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-sync",
        "--disable-background-mode",
        "--new-window",
        url,
    ]


def dispatch_command(argv, rules):
    # Shell quoting and Lua quoting protect two distinct argument boundaries.
    return (
        "hl.exec_cmd(" + json.dumps("exec " + shlex.join(argv), ensure_ascii=False) + ",{" + rules + "})"
    )


def launch(app, target, workspace=None, expect=None):
    if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") and len(hypr("-j", "instances")) != 1:
        raise DesktopError("ambiguous_desktop")
    if hypr("-j", "locked")["locked"]:
        raise DesktopError("desktop_locked")
    if app == "browser":
        if workspace not in (None, 3):
            raise DesktopError("browser_needs_workspace_3")
        workspace = 3
    if workspace is not None:
        if not 1 <= workspace <= 10:
            raise DesktopError("invalid_workspace")
        if any(m["activeWorkspace"]["id"] == workspace for m in hypr("-j", "monitors")):
            raise DesktopError("workspace_visible")
    initial = hypr("-j", "activewindow").get("address")
    if workspace and not initial:
        raise DesktopError("missing_focus")
    rules = ""
    if workspace:
        rules = SILENT.replace("3 silent", f"{workspace} silent") + ",render_unfocused=true"
    if app == "browser":
        command, classes = web_command(target), {WEB_CLASS}
    else:
        command, classes = {
            "files": (["folio"], {"folio"}),
            "preview": (["folio", "preview"], {"folio-preview"}),
            "media": (["omaview", "open"], {"omaview"}),
            "pdf": (["papers"], {"org.gnome.Papers", "papers"}),
            "markdown": (["omawrite"], {"omawrite"}),
        }[app]
        if not shutil.which(command[0]):
            raise DesktopError("viewer_unavailable")
        command.append(target)
    before = clients()
    hypr("eval", dispatch_command(command, rules))
    cutoff = time.monotonic() + (22 if app == "browser" else 10)
    while time.monotonic() < cutoff:
        time.sleep(0.13)
        for address, w in clients().items():
            if address in before or w["class"] not in classes:
                continue
            if workspace and w["workspace"]["id"] != workspace:
                raise DesktopError("wrong_workspace")
            if expect and expect.casefold() not in w["title"].casefold():
                continue
            if app == "browser" and w["title"].strip() in (
                "",
                "New Tab - Google Chrome",
                "Google Chrome",
                "Chromium",
            ):
                continue
            if workspace and hypr("-j", "activewindow").get("address") != initial:
                raise DesktopError("focus_changed")
            return {
                "status": "opened",
                "window": address,
                "workspace": w["workspace"]["id"],
                "application": w["class"],
                "title_matched": bool(expect),
                "focus_unchanged": True if workspace else None,
            }
    raise DesktopError("no_matching_new_window")


def close_fixture(window):
    """Close a new test window only if its original instance is still there."""
    address = window["address"]
    current = clients().get(address)
    if (
        not re.fullmatch(r"0x[0-9a-f]+", address)
        or not current
        or any(current[k] != window[k] for k in ("pid", "class", "workspace", "title"))
    ):
        raise DesktopError("fixture_changed")
    hypr("eval", 'hl.dispatch(hl.dsp.window.close({window="address:' + address + '"}))')
    for _ in range(40):
        if address not in clients():
            return
        time.sleep(0.1)
    raise DesktopError("fixture_still_open")
