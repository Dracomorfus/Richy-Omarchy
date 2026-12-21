"""Report interactive launch policies without importing accounts or modifying grants."""
import json
import subprocess
import tempfile
from pathlib import Path


def rules(agents):
    """Summarize ordered client rules. Never echo paths, shell text or credentials."""
    actions = ("edit", "external_directory", "shell")
    result = {}
    if not isinstance(agents, list):
        raise ValueError("Missing OpenCode agent list.")
    for agent in agents:
        if not isinstance(agent, dict) or agent.get("id") not in ("build", "plan", "richy-ask"):
            continue
        entries = agent.get("permissions")
        if not isinstance(entries, list):
            raise ValueError("Missing OpenCode permissions.")
        view = {a: [] for a in actions}
        for entry in entries:
            if (not isinstance(entry, dict) or entry.get("effect") not in ("ask", "allow", "deny")
                    or not isinstance(entry.get("resource"), str) or not isinstance(entry.get("action"), str)):
                raise ValueError("Unrecognized OpenCode permission.")
            for action in actions:
                if entry["action"] in (action, "*"):
                    if entry["resource"] == "*":
                        view[action] = [entry["effect"] + " *"]
                    else:
                        view[action].append(entry["effect"] + " pattern")
        result[agent["id"]] = view
    if not result:
        raise ValueError("No recognized agent rules found.")
    return result


def agent_list():
    proc = subprocess.run(["opencode", "debug", "agents", "--standalone"], capture_output=True,
                          text=True, encoding="utf-8", timeout=25, check=True, stdin=subprocess.DEVNULL)
    return json.loads(proc.stdout)


def check_ask():
    # A later broad ask could replace an earlier deny. Refuse that transition.
    try:
        agents = agent_list()
        view = rules(agents)
        if "build" not in view or "richy-ask" not in view:
            raise ValueError
        if any(v != ["ask *"] for v in view["richy-ask"].values()):
            raise ValueError
        for agent in agents:
            if agent.get("id") in ("build", "richy-ask"):
                for rule in agent["permissions"]:
                    if rule["effect"] == "deny" and rule["action"] in ("*", "edit", "external_directory", "shell"):
                        raise ValueError
    except (OSError, ValueError, subprocess.SubprocessError):
        raise ValueError("Cannot verify ask-first rules or found a conflicting deny. Review --permissions.") from None


def mode(lines):
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if (isinstance(event, dict) and event.get("type") == "system" and event.get("subtype") == "init"
                and event.get("permissionMode") in ("default", "acceptEdits", "auto", "plan", "dontAsk", "bypassPermissions")):
            return event["permissionMode"]
    return "unknown"


def report(machine, settings, probe=False):
    claude = "auto" if machine.get("claude_auto_review") is True else "default"
    result = {
        "provider": settings.get("provider", "codex"),
        "model": settings.get("model", "default"),
        "codex_requested": "auto_review" if machine.get("codex_auto_review") is True else "client reviewer",
        "codex_sandbox": "workspace-write",
        "claude_requested": claude,
        "guarded_tools": machine.get("guarded_tools") is True,
        "opencode_review_requested": machine.get("opencode_review") is True,
        "claude_worker": "file tools and sandbox_run" if machine.get("guarded_tools") is True else "file tools only",
        "opencode_and_grok": "richy-ask" if machine.get("opencode_ask") is True else "client rules",
    }
    try:
        result["rules"] = rules(agent_list())
    except (ValueError, OSError, subprocess.SubprocessError):
        result["rules"] = "unavailable"
    if probe:
        args = ["claude", "-p", "--permission-mode", claude, "--tools", "", "--strict-mcp-config",
                "--disable-slash-commands", "--no-session-persistence", "--output-format", "stream-json", "--verbose"]
        if settings.get("provider") == "claude" and settings.get("model"):
            args.extend(["--model", settings["model"]])
        with tempfile.TemporaryDirectory() as scratch:
            try:
                proc = subprocess.run(args, cwd=Path(scratch), input="Reply only OK.", capture_output=True,
                                      text=True, encoding="utf-8", timeout=90, check=True)
                effective = mode(proc.stdout.splitlines())
            except (OSError, ValueError, subprocess.SubprocessError):
                effective = "unknown"
        result["claude_observed"] = effective
        result["claude_matches"] = effective == claude
    print(json.dumps(result, indent=2))
    return 2 if probe and not result["claude_matches"] else 0
