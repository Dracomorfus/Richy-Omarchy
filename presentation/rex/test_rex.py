#!/usr/bin/python3
"""Exercise setup and capture rendered blocks using a private local Rex server."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LABEL = "Richy Rex check"
SESSION_ID = None
ENV = {}


def rex(*args):
    done = subprocess.run(["rex", "--autostart=false", *args], env=ENV,
                          capture_output=True, text=True, timeout=10)
    if done.returncode:
        raise RuntimeError(f"rex {' '.join(args)}:\n{done.stdout}{done.stderr}")
    return done.stdout


def api(method, args):
    return json.loads(rex("api", "call", method, json.dumps(args)) or "{}")


def capture(session, block, *extra):
    return rex("-s", session, "capture", "-b", block, *extra)


def block_in(session, flavor):
    blocks = json.loads(rex("-s", session, "block", "ls", "--json")).get("blocks", [])
    for block in blocks:
        if block.get("flavor") == flavor:
            return block["block_id"]
    return None


def windows(session):
    return json.loads(rex("-s", session, "window", "ls", "--json")).get("windows", [])


def session_view():
    return api("session.view", {"session_id": SESSION_ID})


def floating_layer_for(block):
    for window in session_view().get("windows", []):
        for layer in window.get("layers", []):
            if any(row.get("block_id") == block for row in layer.get("blocks", [])):
                return window, layer
    return None, None


def wait_for(check, what, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.15)
    raise AssertionError("timed out waiting for " + what)


def check_handoff():
    rex("-s", LABEL, "do", "richy_handoff_show")
    block = wait_for(lambda: block_in(LABEL, "richy.status.handoff"), "handoff block")
    rex("-s", LABEL, "block", "call", "-b", block, "resize", '{"columns":70,"rows":14}')
    wait_for(lambda: "Richy Handoff" in capture(LABEL, block, "--trim"), "handoff render")
    text = capture(LABEL, block, "--trim")
    assert "# Handoff" in text and "Latest fixture" in text and "record 1/2" in text, text
    assert "q close" in text and "n/p record" in text, text
    html = capture(LABEL, block, "--format=html")
    assert "var(--vt-palette-9)" in html and "var(--vt-palette-8)" in html, "styled runs missing"
    rex("-s", LABEL, "send-key", "-b", block, "n")
    wait_for(lambda: "Earlier fixture" in capture(LABEL, block, "--trim"), "record navigation")
    rex("-s", LABEL, "send-key", "-b", block, "r")
    wait_for(lambda: "record 1/" in capture(LABEL, block, "--trim"), "return to latest")
    rex("-s", LABEL, "send-key", "-b", block, "q")
    wait_for(lambda: block_in(LABEL, "richy.status.handoff") is None and not windows(LABEL),
             "handoff self-close")


def open_note(kind, message):
    rex("-s", LABEL, "do", "richy_attention", "kind=" + kind,
        "message=" + message, "session_label=" + LABEL)
    block = wait_for(lambda: block_in(LABEL, "richy.attention.note"), "attention block")
    rex("-s", LABEL, "block", "call", "-b", block, "resize", '{"columns":60,"rows":10}')
    wait_for(lambda: message in capture(LABEL, block, "--trim"), "attention render")
    return block


def open_agent(checkout):
    agent = checkout / "_tools/agent"
    agent.write_text('#!/bin/sh\nprintf "%s\\n" "$PWD" "$RICHY_REX_SESSION"\nexec sleep 60\n')
    agent.chmod(0o700)
    command = ("do", "richy_agent_open", "--json", "--args", '{"select_client": false}')
    opened = json.loads(rex(*command))
    assert opened["session_id"] == SESSION_ID, opened
    block = opened["block_id"]
    text = wait_for(lambda: capture(LABEL, block, "--trim"), "Agent output")
    assert str(checkout) in text and LABEL in text, text
    assert json.loads(rex(*command))["block_id"] == block
    return opened["window_id"], block


def check_attention(anchor, agent_block):
    block = open_note("done", "rex capture check")
    text = capture(LABEL, block, "--trim")
    assert "DONE" in text and "rex capture check" in text, text
    assert "var(--vt-palette-10)" in capture(LABEL, block, "--format=html"), "green check style missing"
    window, layer = floating_layer_for(block)
    assert window and layer and layer.get("kind") == "floating", (window, layer)
    assert window["window_id"] == anchor and len(windows(LABEL)) == 1, windows(LABEL)
    assert window["focused_block_id"] == block, window
    rex("-s", LABEL, "send-key", "-b", block, "x")
    wait_for(lambda: block_in(LABEL, "richy.attention.note") is None, "attention layer close")
    assert len(windows(LABEL)) == 1 and windows(LABEL)[0]["window_id"] == anchor, windows(LABEL)
    assert session_view()["windows"][0]["focused_block_id"] == agent_block


def check_cli_push(checkout):
    runtime = checkout / ".richy-runtime/attention"
    subprocess.run([checkout / "richy", "attention", "question", "--message", "from cli"],
                   cwd=checkout, env=ENV, check=True, timeout=30)
    assert not runtime.exists(), "Rex delivery also triggered the terminal watcher"
    block = wait_for(lambda: block_in(LABEL, "richy.attention.note"), "pushed attention block")
    rex("-s", LABEL, "block", "call", "-b", block, "resize", '{"columns":60,"rows":10}')
    wait_for(lambda: "from cli" in capture(LABEL, block, "--trim"), "pushed note render")
    text = capture(LABEL, block, "--trim")
    assert "QUESTION" in text and "from cli" in text, text
    window, layer = floating_layer_for(block)
    assert window and layer and layer.get("kind") == "floating", (window, layer)
    rex("-s", LABEL, "send-key", "-b", block, "x")
    wait_for(lambda: block_in(LABEL, "richy.attention.note") is None, "pushed note close")
    assert len(windows(LABEL)) == 1, windows(LABEL)


def run(scratch):
    global SESSION_ID
    home = scratch / "home"
    runtime = scratch / "run"
    home.mkdir(mode=0o700)
    runtime.mkdir(mode=0o700)
    ENV.update(HOME=str(home), PATH=os.environ["PATH"], XDG_RUNTIME_DIR=str(runtime), LANG="C.UTF-8")
    checkout = scratch / "Richy café"
    checkout.mkdir()
    shutil.copy2(ROOT / "richy", checkout)
    shutil.copytree(ROOT / "_tools", checkout / "_tools", ignore=shutil.ignore_patterns(
        "node_modules", "__pycache__", ".venv"))
    shutil.copytree(ROOT / "presentation/rex", checkout / "presentation/rex")
    records = checkout / "03_handoff/records"
    records.mkdir(parents=True)
    for name in ("Earlier", "Latest"):
        subprocess.run([checkout / "richy", "checkpoint", "--goal", name + " fixture",
                        "--done", "test", "--next", "test", "--evidence", "synthetic input"],
                       env=ENV, check=True, capture_output=True, timeout=10)
    init = home / ".config/rex/init.lua"
    init.parent.mkdir(parents=True)
    init.write_text('rex.action { name = "fixture_action", title = "Fixture", '
                    'run = function() return "retained" end }\n')
    subprocess.run([checkout / "richy", "setup", "--presentation", "rex", "--rex-session", LABEL],
                   env=ENV, check=True, capture_output=True, timeout=10)
    rex("config", "check", str(init))
    with (scratch / "server.log").open("w+") as log, subprocess.Popen(
            ["rex", "server", "run", "--restore=false", "--log-level=warn"],
            env=ENV, stdout=log, stderr=log) as server:
        try:
            wait_for(lambda: (runtime / "rex/server.sock").is_socket(), "private Rex socket")
            status = json.loads(rex("server", "status", "--json"))
            assert status["pid"] == server.pid, status
            assert "retained" in rex("do", "fixture_action", "--json")
            SESSION_ID = api("session.create", {"label": LABEL})["session_id"]
            check_handoff()
            check_attention(*open_agent(checkout))
            check_cli_push(checkout)
        except Exception:
            log.seek(0)
            print(log.read(), file=sys.stderr)
            raise
        finally:
            server.terminate()
            server.wait(timeout=10)


def main():
    if not shutil.which("rex"):
        print("Rex presentation check requires rex on PATH.", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="richy-rex-") as directory:
        run(Path(directory))
    print("OK: Rex presentation checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
