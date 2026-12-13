"""Manage the signed-in user's Richy report on a GitHub issue via gh."""
import json
import os
import re
import subprocess


def api(path, *, pages=False, method="GET", body=None):
    command = ["gh", "api", "--hostname", "github.com", "--method", method, path]
    if pages:
        command.extend(["--paginate", "--slurp"])
    if body is not None:
        command.extend(["--input", "-"])
    try:
        payload = {"body": body} if isinstance(body, str) else body
        response = subprocess.run(command, input=json.dumps(payload) if payload is not None else "",
                                  check=False, capture_output=True, text=True, timeout=45,
                                  env={**os.environ, "GH_PROMPT_DISABLED": "1"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("GitHub CLI unavailable or timed out. Check gh and retry.") from exc
    if response.returncode:
        raise RuntimeError("GitHub request failed. Check gh auth status, issue access and permissions.")
    return json.loads(response.stdout)


def identifier(obj):
    if not isinstance(obj, dict) or type(obj.get("id")) is not int or obj["id"] < 1:
        raise ValueError("Incomplete GitHub response.")
    return obj["id"]


def check(repository):
    repo = api(f"repos/{repository}")
    if (not isinstance(repo, dict) or str(repo.get("full_name")).lower() != repository.lower()
            or repo.get("has_issues") is not True or repo.get("archived") is not False):
        raise ValueError("Check the GitHub origin and enable Issues on a writable repository.")
    return repo


def sync(repository, issue, body, *, heading="## Richy worker claims", marker="<!-- richy-worker-claims -->"):
    if not re.fullmatch(r"GH-[1-9][0-9]*", issue):
        raise ValueError("Expected a GitHub issue such as GH-12.")
    prefix = f"{heading}\n{marker}\n"
    if not body.startswith(prefix):
        raise ValueError("Expected a marked Richy report.")
    number = int(issue[3:])
    base = f"repos/{repository}/issues"
    path = f"{base}/{number}"
    author = identifier(api("user"))
    ticket = api(path)
    expected = f"https://api.github.com/repos/{repository}"
    if (not isinstance(ticket, dict) or ticket.get("number") != number or "pull_request" in ticket
            or str(ticket.get("repository_url")).lower() != expected.lower()):
        raise ValueError("Expected a GitHub issue in the selected repository, not a PR or redirect.")
    pages = api(f"{path}/comments?per_page=100", pages=True)
    if not isinstance(pages, list) or not pages or not all(isinstance(p, list) for p in pages):
        raise ValueError("Incomplete GitHub comment history.")
    matches = []
    for page in pages:
        for comment in page:
            identifier(comment)
            if (identifier(comment.get("user")) == author
                    and str(comment.get("body")).replace("\r\n", "\n").startswith(prefix)):
                matches.append(comment)
    if len(matches) > 1:
        raise ValueError("Multiple Richy reports found. Review the issue before retrying.")
    if matches:
        previous = matches[0]
        if previous["body"].replace("\r\n", "\n") == body:
            return previous["id"]
        saved = api(f"{base}/comments/{previous['id']}", method="PATCH", body=body)
    else:
        saved = api(f"{path}/comments", method="POST", body=body)
    comment_id = identifier(saved)
    if ((matches and comment_id != previous["id"]) or identifier(saved.get("user")) != author
            or str(saved.get("body")).replace("\r\n", "\n") != body):
        raise RuntimeError("GitHub did not confirm the expected comment.")
    return comment_id
