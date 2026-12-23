"""Connect accounts using their native clients. Listing is local and read-only."""
import argparse
import getpass
import json
import os
import shutil
import subprocess
import sys

import connections
import development
import harness
import package_setup
import worker_github

BROWSER = {"instagram": "https://www.instagram.com/accounts/login/",
           "reddit": "https://www.reddit.com/login/",
           "marketplace": "https://www.facebook.com/marketplace/"}
ACCOUNTS = (*connections.PROVIDERS, "github", "langfuse", "linear", *BROWSER)


def inventory(app, settings):
    provider = settings.get("provider", "codex")
    return {"provider": provider, "model": settings.get("model", "default"),
            "clients": {key: {"command": connections.client(key),
                              "installed": bool(shutil.which(connections.client(key)))}
                        for key in connections.PROVIDERS},
            "github": {"gh": bool(shutil.which("gh")), "tracker": settings["tracker"] == "github"},
            "linear": {"codex": bool(shutil.which("codex")), "tracker": settings["tracker"] == "linear"},
            "langfuse": {"private_file": app.credentials_ready(), "enabled": settings["langfuse"]},
            "browser_sign_in": {key: "check manually" for key in BROWSER},
            "next": "./richy integrations connect NAME or ./richy integrations verify NAME"}


def catalog():
    harness.require_opencode()
    result = subprocess.run(["opencode", "models", "--standalone"], capture_output=True,
                            timeout=60, check=True, text=True)
    models = []
    for line in result.stdout.splitlines():
        try:
            model = connections.model_id(line.strip())
        except ValueError:
            continue
        if "/" in model:
            models.append(model)
    return models


def login(name):
    if name in ("opencode", "grok"):
        harness.require_opencode()
        return ["opencode", "auth", "login", "--standalone", *(["xai"] if name == "grok" else [])]
    return {"codex": ["codex", "login"], "claude": ["claude", "auth", "login"],
            "github": ["gh", "auth", "login", "--hostname", "github.com", "--web"]}[name]


def offer_provider(app, provider):
    if provider in ("opencode", "grok"):
        if not shutil.which("opencode"):
            print("Run ./richy setup --dev --provider " + provider + " to install OpenCode.")
        elif app.yes("Open the OpenCode provider sign-in menu?"):
            subprocess.run(login(provider), check=True)
    else:
        command = login(provider)
        check = ["auth", "status"] if provider == "claude" else ["login", "status"]
        app.offer_login(command[0], check, command[1:])


def choose_provider(current):
    print("Chat and worker client: codex (ChatGPT), claude (Claude Code), opencode (many providers), grok (xAI via OpenCode).")
    while True:
        value = input(f"Provider [{current}] ").strip().lower() or current
        if value in connections.PROVIDERS:
            return value
        print("Choose one of " + ", ".join(connections.PROVIDERS))


def choose_model(app, provider, current):
    if provider == "codex":
        return app.choose_model(current)
    if provider == "claude":
        print("Use a Claude ID or alias such as sonnet or opus.")
    else:
        print("Enter provider/model from opencode models. Grok requires xai/grok-…")
        if shutil.which("opencode") and app.yes("List available model IDs now?"):
            print("\n".join(m for m in catalog() if provider != "grok" or m.startswith("xai/grok-")))
    while True:
        model = input(f"Model ID [{current or ('required' if provider == 'grok' else 'default')}] ").strip()
        candidate = connections.DEFAULTS.copy()
        try:
            connections.set_provider(candidate, provider, model or current)
            return candidate.get("model")
        except ValueError as exc:
            print(exc)


def verify(app, name, settings):
    if name in BROWSER:
        print("Manual check required in your browser. Public searches do not verify personal sign-in.")
        return 2
    if name in ("opencode", "grok"):
        models = catalog()
        model = settings.get("model") if settings.get("provider") == name else None
        if name == "grok":
            models = [m for m in models if m.startswith("xai/grok-")]
        if not models or (model and model not in models):
            raise ValueError("Model unavailable. Check opencode models and your provider connection.")
        result = subprocess.run(["opencode", "auth", "list", "--format", "json", "--standalone"],
                                capture_output=True, text=True, timeout=60, check=True)
        entries = json.loads(result.stdout)
        if not isinstance(entries, list):
            raise ValueError("Unexpected OpenCode credential report.")
        providers = {row["id"] for row in entries if isinstance(row, dict)
                     and isinstance(row.get("id"), str) and row.get("connections")}
        expected = "xai" if name == "grok" else model.split("/")[0] if model else None
        if not providers or (expected and expected not in providers):
            print("Model catalog available. No matching OpenCode account was reported. "
                  "Free or local endpoints may work without one.")
            return 2
        print("OpenCode model catalog and credential source found. A real prompt is needed to confirm access.")
        return 0
    if name in ("codex", "claude"):
        check = ["codex", "login", "status"] if name == "codex" else ["claude", "auth", "status"]
        if subprocess.run(check, capture_output=True, timeout=25).returncode:
            raise ValueError(f"Check sign-in with ./richy integrations connect {name}.")
    elif name == "langfuse":
        if not app.verified_langfuse():
            raise ValueError("Langfuse verification failed. Check your endpoint, SDK and keys.")
    elif name == "github" and settings["tracker"] != "github":
        worker_github.identifier(worker_github.api("user"))
    else:
        app.verify_tracker(settings if name == "github" else {"tracker": "linear"})
    print(f"{name} account check passed. No model request, issue or trace was sent.")
    return 0


def connect(app, name, settings):
    if name in BROWSER:
        print("Sign in or register in your browser. Richy's public tools use separate sessions.")
        print("For private content use a signed-in browser integration. Richy does not import cookies.")
        subprocess.run(["xdg-open", BROWSER[name]], check=True)
        print("Browser opened. Confirm the account there.")
        return 0
    if name == "langfuse":
        app.ensure_langfuse(True)
    elif name == "linear":
        print("Connect Linear in Codex Apps first. Run ./richy setup to opt into tracker comments.")
    else:
        binary = "gh" if name == "github" else connections.client(name)
        if not shutil.which(binary):
            package = "github-cli" if binary == "gh" else development.CLIENTS[binary]
            if not package_setup.install_missing(
                    [package], purpose=name, review=True):
                raise ValueError(f"Install {package} and retry.")
            if not shutil.which(binary):
                raise ValueError(f"{binary} is still missing after installation.")
        subprocess.run(login(name), check=True)
    if name in ("opencode", "grok"):
        print("Check model access with ./richy integrations verify " + name + " after selecting a model.")
    else:
        verify(app, name, settings)
    if name in connections.PROVIDERS and app.yes(f"Use {name} for new Richy chats and workers?"):
        previous = settings.get("model") if name == settings.get("provider", "codex") else None
        model = choose_model(app, name, previous)
        connections.set_provider(settings, name, model or "default")
        connections.save(app.ROOT, settings)
    if name == "langfuse" and not settings["langfuse"] and app.yes("Send sanitized regression metrics to this project?"):
        connections.save(app.ROOT, dict(settings, langfuse=True))
    if name == "github":
        print("Use ./richy setup to opt into Issues or Projects on your own repository.")
    return 0


def main(app):
    parser = argparse.ArgumentParser(prog="richy integrations", description=__doc__)
    actions = parser.add_subparsers(dest="action")
    actions.add_parser("list", help="show local status without signing in")
    actions.add_parser("models", help="list provider/model IDs from OpenCode")
    for action in ("connect", "verify"):
        actions.add_parser(action, help=f"{action} a named integration").add_argument("name", choices=ACCOUNTS)
    use = actions.add_parser("use", help="persist a provider and optional model for new chats and workers")
    use.add_argument("name", choices=connections.PROVIDERS)
    use.add_argument("model", nargs="?", type=connections.model_id)
    args = parser.parse_args()
    settings = connections.read(app.ROOT)
    if args.action == "models":
        print("\n".join(catalog()))
    elif args.action == "use":
        connections.set_provider(settings, args.name, args.model)
        connections.save(app.ROOT, settings)
        print("Saved for new chats and workers. Use ./richy integrations verify " + args.name + " to check access.")
    elif args.action == "verify":
        return verify(app, args.name, settings)
    elif args.action == "connect":
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            parser.error("Connect accounts from an interactive terminal.")
        os.umask(0o077)
        return connect(app, args.name, settings)
    else:
        print(json.dumps(inventory(app, settings), indent=2))
    return 0


if __name__ == "__main__":
    import setup
    try:
        sys.exit(main(setup))
    except (EOFError, KeyboardInterrupt):
        sys.exit("Connection cancelled.")
    except (OSError, ValueError, RuntimeError, getpass.GetPassWarning, subprocess.SubprocessError) as error:
        sys.exit(f"Integration failed: {error}")
