"""Opt-in bundled Hub client for the Richy interactive launcher."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import connections

ROOT = Path(__file__).resolve().parents[1]
KEY = 'exec /usr/bin/python3 -B "$RICHY_ROOT/_tools/hub_launch.py" --toggle'
NORMAL = " F8  Speak   |   Enter  Send "
OLD_WITH_HUB = " F9  Hub   |   F8  Speak   |   Enter  Send "
# The status line is per client. A drop-down can share a wider pane with another terminal.
WIDTH = "#{?client_width,#{client_width},#{window_width}}"
WITH_HUB = (
    "#{?#{e|>=|:" + WIDTH + ",52}, F9 Hub  |  F8 Speak  |  Enter Send ,"
    "#{?#{e|>=|:" + WIDTH + ",38}, F9 Hub  |  F8 Speak , F9 Hub }}"
)
RIGHT_NOTE = "Richy: hide Codex Command Center from an empty prompt"


def right_condition():
    # Codex already handles Right in the session list and Left in an empty composer.
    # Match its normal, single-conversation view in tmux. C/r returns a 1-based row.
    # Require the default shortcut hint, prompt and live cursor in the same pane.
    checks = (
        "#{==:#{session_name},richy}",
        "#{==:#{pane_current_command},codex}",
        "#{alternate_on}",
        "#{==:#{pane_in_mode},0}",
        "#{cursor_flag}",
        "#{==:#{cursor_character},A}",
        "#{==:#{C/r:^  Command Center .*│},1}",
        "#{==:#{C/r:^  [⌃^]x a focus Command Center *│},#{pane_height}}",
        "#{==:#{C/r:^[^│]*│ › Ask Codex to do anything *$},#{e|+|:#{cursor_y},1}}",
    )
    result = checks[-1]
    for check in reversed(checks[:-1]):
        result = "#{&&:" + check + "," + result + "}"
    return result


def sync_right(active):
    existing = mux("list-keys", "-T", "root", "Right")
    if existing and not mux("list-keys", "-T", "root", "-N", "Right").endswith(RIGHT_NOTE):
        return
    if active:
        # Use the native conversation-only chord. No Enter, subprocess or pane capture.
        mux(
            "bind-key", "-n", "-N", RIGHT_NOTE, "Right",
            "if-shell", "-F", right_condition(), "send-keys C-x o", "send-keys Right",
        )
    elif existing:
        mux("unbind-key", "-n", "Right")



def preference():
    return connections.settings_file(ROOT).with_name("richy-hub.json")


def save_preference(data):
    connections._write(preference(), data)


def config():
    try:
        data = json.loads(preference().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict) or type(data.get("enabled")) is not bool:
        raise ValueError("Invalid Hub preference. Run setup --no-hub.")
    return {"enabled": data["enabled"]}


def configure(disable=False, status=False):
    if not status:
        save_preference({"enabled": not disable})
    settings = config()
    shortcut = sync_key() if not status else "F9" if owns_key() else "inactive"
    print(
        json.dumps(
            {"hub": settings.get("enabled", False), "shortcut": shortcut, "open": "./richy hub"}, indent=2
        )
    )


def mux(*args):
    if not shutil.which("tmux"):
        return ""
    p = subprocess.run(
        ["tmux", "-L", "richy-agent", *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=4,
    )
    return p.stdout.rstrip("\n") if p.returncode == 0 else ""


def ours():
    return mux("show-environment", "-t", "richy", "RICHY_ROOT") == f"RICHY_ROOT={ROOT}"


def owns_key():
    return ours() and "_tools/hub_launch.py" in mux("list-keys", "-T", "root", "F9")


def sync_key():
    # Only touch the Richy server belonging to this checkout. Respect custom bindings.
    if not ours():
        return "on next terminal start" if config().get("enabled") else "inactive"
    active = config().get("enabled")
    existing = mux("list-keys", "-T", "root", "F9")
    if existing and not owns_key():
        if not active:
            sync_right(False)
        return "F9 already in use"
    if active:
        mux("bind-key", "-n", "F9", "run-shell", "-b", KEY)
        if not owns_key():
            return "inactive"
    elif existing:
        mux("unbind-key", "-n", "F9")
    sync_right(active)
    status = mux("show-options", "-t", "richy", "-A", "-v", "status-right")
    if active and status in (NORMAL, OLD_WITH_HUB):
        mux("set-option", "-t", "richy", "status-right", WITH_HUB)
    elif not active and status in (WITH_HUB, OLD_WITH_HUB):
        mux("set-option", "-t", "richy", "status-right", NORMAL)
    return "F9" if active else "inactive"


def toggle():
    import fcntl

    if not ours() or not config().get("enabled"):
        return
    # Several F9 presses may arrive before the new Python process paints.
    # Coalesce overlapping requests, then reserve the returned tmux ID.
    with preference().open("rb") as gate:
        try:
            fcntl.flock(gate, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        switch_or_create()


def switch_or_create():
    for line in mux(
        "list-windows", "-t", "richy", "-F", "#{window_id} #{window_active} #{@richy_picker}"
    ).splitlines():
        fields = line.split()
        if len(fields) == 3 and fields[2] == "yes":
            if fields[1] == "1":
                mux("last-window", "-t", "richy")
            else:
                mux("select-window", "-t", fields[0])
            return
    window = mux(
        "new-window",
        "-P",
        "-F",
        "#{window_id}",
        "-t",
        "richy:",
        "-c",
        str(ROOT),
        "-n",
        "Hub",
        sys.executable,
        "-B",
        str(ROOT / "_tools" / "harness.py"),
        "--picker",
    )
    if window.startswith("@") and window[1:].isdigit():
        mux("set-option", "-w", "-t", window, "@richy_picker", "yes")


def live_windows():
    # No pane text, session transcripts, window titles or command lines.
    if not (os.environ.get("TMUX_PANE") and os.getenv("RICHY_ROOT") == str(ROOT) and ours()):
        return {}
    out = {}
    for line in mux(
        "list-windows",
        "-t",
        "richy",
        "-F",
        "#{window_id} #{window_index} #{pane_id} #{pane_current_command} #{@richy_picker}",
    ).splitlines():
        fields = line.split()
        if len(fields) >= 4 and fields[2] != os.getenv("TMUX_PANE") and fields[-1] != "yes":
            out[fields[0]] = (fields[1], fields[3])
    return out


def switch(window):
    if window in live_windows():
        mux("select-window", "-t", window)


def protected_launch(machine, provider, root):
    # Hub projects are document roots. Never aim project test runs at the
    # launcher's checkout or expose the launcher's bound chat through MCP.
    import harness, guard

    client = connections.client(provider)
    args = [client]
    if client == "opencode":
        args.extend(["run", "--standalone"])
    elif client == "claude" and machine.get("guarded_tools"):
        args.extend(["--tools", "Read,Glob,Grep,Edit,Write"])
    env = harness.environment(client)
    env.pop("RICHY_CHAT_ID", None)
    guard.attach(args, env, machine, root, worker=True)
    return args[1:], env


def mark(active):
    pane = os.getenv("TMUX_PANE")
    if (
        pane
        and os.getenv("RICHY_ROOT") == str(ROOT)
        and ours()
        and mux("display-message", "-p", "-t", pane, "#{session_name}") == "richy"
    ):
        mux("set-option", "-w", "-t", pane, "@richy_picker", "yes" if active else "no")


def load():
    # Only use code shipped with this checkout, never a module from the profile.
    sys.path.insert(0, str(ROOT))
    from hub import cli, picker

    return cli, picker


def browse(settings, machine):
    cli, picker = load()
    if not picker.supported():
        return "local"
    local = {
        "provider": settings.get("provider", "codex"),
        "model": settings.get("model"),
        "auto": {
            "codex": machine.get("codex_auto_review", False),
            "claude": machine.get("claude_auto_review", False),
        },
    }
    local.update(
        windows=live_windows,
        switch=switch,
        guarded=machine.get("guarded_tools", False),
        prepare=lambda provider, root: protected_launch(machine, provider, root),
    )
    mark(True)
    # Keep restrictive file permissions while browsing or running
    # a project, then restore the caller's settings before starting local chat.
    previous = os.umask(0o077)
    try:
        return picker.menu(cli.Client(), local)
    except cli.Problem as error:
        raise ValueError(str(error)) from error
    finally:
        os.umask(previous)
        mark(False)


def main():
    if sys.argv[1:] == ["--sync-key"]:
        sync_key()
        return 0
    if sys.argv[1:] == ["--toggle"]:
        toggle()
        return
    if (
        sys.argv[1:] in ([], ["menu"])
        and os.getenv("TERM") != "dumb"
        and sys.stdin.isatty()
        and sys.stdout.isatty()
    ):
        import harness

        harness.launch(picker=True)
        return
    cli, _ = load()
    return cli.main(
        lambda provider, root: protected_launch(connections.review_settings(ROOT), provider, root)
    )


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ImportError, ValueError, OSError, subprocess.SubprocessError) as error:
        sys.exit(f"Richy Hub unavailable. {error}")
