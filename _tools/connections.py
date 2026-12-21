"""Private, per-clone connection choices, shared by linked Git worktrees."""
import json
import os
import re
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import unquote, urlsplit

TRACKERS = ("github", "linear", "none")
DEFAULTS = {"tracker": "none", "langfuse": False}
PUBLIC_SOURCE = "dracomorfus/richy-omarchy"
OWN_ORIGIN = ("The public Richy download is read-only for this workflow. "
              "Use your own private repository as origin or choose tracker none for local use. "
              "See README.md under Connect services.")


def public_source(url):
    """Recognize the distribution repository in GitHub HTTPS and SSH remotes."""
    url = re.sub(r"^(?:[^/@:]+@)?github\.com:", "ssh://github.com/", url.strip(), flags=re.I)
    parsed = urlsplit(url)
    path = unquote(parsed.path).strip("/").lower().removesuffix(".git")
    return parsed.hostname in ("github.com", "ssh.github.com") and path == PUBLIC_SOURCE


def check_worker_origin(repo):
    # Git can use different fetch and push URLs, including multiple push targets.
    for mode in ([], ["--push"]):
        urls = subprocess.run(["git", "remote", "get-url", *mode, "--all", "origin"],
                              cwd=repo, capture_output=True, text=True, check=False)
        if urls.returncode or not urls.stdout.strip():
            raise ValueError("Set origin to your own Git repository before starting workers.")
        if any(public_source(url) for url in urls.stdout.splitlines()):
            raise ValueError(OWN_ORIGIN)


def settings_file(repo):
    result = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                            cwd=repo, capture_output=True, text=True, check=False)
    if result.returncode:
        raise ValueError("Run setup in a Git clone of Richy.")
    return Path(result.stdout.strip()) / "richy-settings.json"


PROVIDERS = ("codex", "claude", "opencode", "grok")


def client(provider):
    if provider not in PROVIDERS:
        raise ValueError("Choose codex, claude, opencode or grok.")
    return "opencode" if provider == "grok" else provider


def set_provider(settings, provider, model=None):
    previous = settings.get("provider", "codex")
    client(provider)
    if provider == "codex":
        settings.pop("provider", None)
    else:
        settings["provider"] = provider
    if previous != provider or model == "default":
        settings.pop("model", None)
    if model and model != "default":
        settings["model"] = model_id(model)
    validate(settings)


def model_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/+-]{0,127}", value):
        raise ValueError("Enter a model ID without spaces or flags, or use default.")
    return value


def validate(data):
    if (not isinstance(data, dict) or data.get("tracker") not in TRACKERS
            or type(data.get("langfuse")) is not bool):
        raise ValueError("Invalid Richy connection settings.")
    if data["tracker"] == "github" and (not isinstance(data.get("repository"), str) or not re.fullmatch(
            r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", data["repository"])):
        raise ValueError("Missing GitHub repository. Run ./richy setup.")
    provider = data.get("provider", "codex")
    binary = client(provider)
    if "model" in data:
        model = model_id(data["model"])
        if binary == "opencode" and not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9][A-Za-z0-9._:/+-]*", model):
            raise ValueError("Use provider/model from opencode models.")
    if provider == "grok" and not data.get("model", "").startswith("xai/grok-"):
        raise ValueError("Choose an explicit xai/grok-... ID from opencode models for Grok.")
    for key in ("project", "slots"):
        if key in data and (type(data[key]) is not int or data[key] < 1):
            raise ValueError(f"Invalid {key} in Richy settings.")
    if "auto_file" in data and type(data["auto_file"]) is not bool:
        raise ValueError("Invalid automatic issue setting.")
    if ("project" in data or data.get("auto_file")) and data["tracker"] != "github":
        raise ValueError("Board sync and automatic filing require the GitHub tracker.")
    return data


def read(repo):
    try:
        return validate(json.loads(settings_file(repo).read_text()))
    except FileNotFoundError:
        return DEFAULTS.copy()


REVIEW_KEYS = ("guarded_tools", "opencode_review", "codex_auto_review", "claude_auto_review", "opencode_ask")


def review_settings(repo):
    # Never import approval grants through backups, remote updates or worker settings.
    try:
        data = json.loads(settings_file(repo).with_name("richy-review.json").read_text())
    except FileNotFoundError:
        return {}
    if (not isinstance(data, dict) or any(key not in REVIEW_KEYS or type(flag) is not bool
                                        for key, flag in data.items())):
        raise ValueError("Invalid local reviewer settings.")
    return data


def save_review(repo, changes):
    data = {**review_settings(repo), **changes}
    _write(settings_file(repo).with_name("richy-review.json"), data)


def save(repo, data):
    validate(data)
    _write(settings_file(repo), data)


def _write(path, data):
    with NamedTemporaryFile("w", dir=path.parent, delete=False) as temp:
        json.dump(data, temp, indent=2)
        temp.write("\n")
    try:
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def github_origin(repo):
    """Only accept a plain github.com URL, never embedded tokens or arbitrary hosts."""
    result = subprocess.run(["git", "remote", "get-url", "origin"], cwd=repo,
                            capture_output=True, text=True, check=False)
    match = re.fullmatch(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
                         r"([A-Za-z0-9-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?", result.stdout.strip())
    if result.returncode or not match or match[1].split("/")[1] in (".", ".."):
        raise ValueError("GitHub Issues requires an HTTPS or SSH github.com origin without credentials.")
    if public_source(result.stdout):
        raise ValueError(OWN_ORIGIN)
    return match[1]


def issue_id(text):
    if re.fullmatch(r"#?[1-9][0-9]*", text):
        return "GH-" + text.lstrip("#")
    if not re.fullmatch(r"[A-Z][A-Z0-9]*-[1-9][0-9]*", text):
        raise ValueError("Use a GitHub number, GH-12, a Linear ID or TASK-1.")
    return text


def validate_issue(repo, issue, config):
    if config["tracker"] == "github" and not re.fullmatch(r"GH-[1-9][0-9]*", issue):
        raise ValueError("Use GH-123 or 123 for GitHub Issues. Historical Linear claims remain readable.")
    if config["tracker"] == "linear" and issue.startswith("GH-"):
        raise ValueError("GitHub identifiers require the GitHub tracker. Run ./richy setup.")
    if config["tracker"] == "github" and github_origin(repo) != config["repository"]:
        raise ValueError("GitHub origin changed. Review the destination in ./richy setup.")


def publish(repo, config, issue, body, *, regression=False):
    validate_issue(repo, issue, config)
    if config != read(repo):
        raise ValueError("Tracker settings changed. Review them before publishing.")
    options = ({"heading": "## Richy regression", "marker": "<!-- richy-regression -->"}
               if regression else {})
    if config["tracker"] == "github":
        import worker_github
        return worker_github.sync(config["repository"], issue, body, **options)
    if config["tracker"] == "linear":
        import worker_linear
        return worker_linear.sync(issue, body, **options)
    raise ValueError("Use ./richy setup to connect an issue tracker first.")
