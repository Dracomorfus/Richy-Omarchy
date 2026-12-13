"""Rank reproducible regressions, optionally file them, and measure issue outcomes."""
import argparse
import fcntl
import hashlib
import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID

import connections
import project_board
import worker_github as github

ROOT = Path(__file__).resolve().parents[1]
LEVELS = ("low", "medium", "high", "critical")
CORE = {"tool/state", "tool/resume", "tool/checkpoint", "tool/workers", "tool/setup",
        "tool/improve", "tool/regress"}
# Only explicit assertion failures qualify. A blocked service or a test error needs diagnosis.
CASES = re.compile(r"[A-Za-z0-9_.-]{1,180}")
TRACE = re.compile(r"https://[a-zA-Z0-9.:-]+/[a-zA-Z0-9_./-]+")


def trace_url(report):
    trace = report.get("trace", {})
    url = trace.get("url")
    if trace.get("verified") is True and isinstance(url, str) and TRACE.fullmatch(url):
        return url
    return None


def snapshot(report):
    values = {}
    for target, group in report["targets"].items():
        if not re.fullmatch("[0-9a-f]{16}", group["revision"]):
            raise ValueError("Invalid target revision.")
        for case in group["cases"]:
            key = (target, case["mode"], case["name"])
            if key in values or not isinstance(case["status"], str):
                raise ValueError("Duplicate or invalid case.")
            values[key] = case["status"]
    if not values:
        raise ValueError("Empty report.")
    return values


def history(folder):
    """Read completed local receipts only. A corrupt run must not produce a ticket."""
    rows = []
    for directory in folder.glob("*"):
        if not directory.is_dir() or not re.fullmatch("[0-9a-f-]{36}", directory.name):
            continue
        try:
            verdict = (directory / "check.md").read_text().strip()
            if verdict != "pass" and not verdict.startswith("fail: see report.json"):
                raise ValueError("Incomplete run")
            row = json.loads((directory / "report.json").read_text())
            if (row["run"] != directory.name or str(UUID(row["run"])) != directory.name
                    or not re.fullmatch("[0-9a-f]{16}", row["revision"])
                    or datetime.fromisoformat(row["started"]).tzinfo is None
                    or type(row["passed"]) is not bool or not isinstance(row["trace"], dict)):
                raise ValueError("Invalid receipt")
            results = snapshot(row)
            failed = {k[2]: v for k, v in results.items() if v != "pass"}
            failed.update({k: "missing" for k in row.get("comparison", {}).get("missing", [])})
            if (row["failures"] != failed or row["passed"] != (not failed)
                    or (verdict == "pass" and failed)):
                raise ValueError("Contradictory receipt")
            row["_values"] = results
            row["_ok"] = verdict == "pass"
            rows.append(row)
        except (KeyError, OSError, ValueError, TypeError, AttributeError):
            # An interrupted run breaks a confirmation streak, but older receipts
            # must not permanently block all subsequent analysis.
            stamp = datetime.fromtimestamp(directory.stat().st_mtime, UTC)
            rows.append({"run": directory.name, "started": stamp.isoformat(), "_gap": True})
    return sorted(rows, key=lambda r: datetime.fromisoformat(r["started"]))


def rank(rows, overrides):
    if not rows:
        return []
    now = rows[-1]
    ranked = []
    for key, status in now["_values"].items():
        if status != "fail":
            continue
        target, mode, case = key
        if not CASES.fullmatch(case) or not re.fullmatch(r"(tool|skill)/[a-z0-9-]+", target):
            continue
        samples = [r for r in rows[-10:] if r["_values"].get(key) in {"pass", "fail"}]
        failures = sum(r["_values"][key] == "fail" for r in samples)
        level = overrides.get(case, "high" if target in CORE else "medium")
        # Frequent failures can raise the priority by one level.
        promoted = int(failures >= 3 and failures * 2 >= len(samples))
        priority = max(0, 3 - LEVELS.index(level) - promoted)
        previous = rows[-2] if len(rows) > 1 else None
        baseline = next((r for r in reversed(rows[:-2]) if r["_ok"] and r["_values"].get(key) == "pass"), None)
        reason = None
        if not baseline:
            reason = "no passing baseline"
        elif (previous["revision"] != now["revision"] or previous["_values"].get(key) != "fail"
              or previous["targets"][target]["revision"] != now["targets"][target]["revision"]):
            reason = "repeat the failure on the same revision"
        elif any(r.get("comparison", {}).get("missing") for r in (previous, now)):
            reason = "missing comparison cases"
        elif mode != "replay":
            reason = "live failures require manual confirmation"
        elif not (datetime.fromisoformat(baseline["started"]) < datetime.fromisoformat(previous["started"])
                  < datetime.fromisoformat(now["started"])):
            reason = "ambiguous run order"
        ranked.append({"case": case, "target": target, "severity": level, "priority": f"P{priority}",
                       "severity_source": "override" if case in overrides else "target",
                       "frequency_promotion": bool(promoted and level != "critical"),
                       "failures": failures, "samples": len(samples), "confirmed": reason is None,
                       "reason": reason, "baseline": baseline["run"] if baseline else None,
                       "previous": previous["run"] if previous else None, "run": now["run"]})
    return sorted(ranked, key=lambda x: (x["priority"], -x["failures"] / x["samples"], -x["failures"], x["case"]))


def scope(config):
    return config.get("repository") or config["tracker"]


def change(before, after):
    shared = before.keys() & after.keys()
    return {"compared": len(shared), "missing": len(before.keys() - after.keys()),
            "added": len(after.keys() - before.keys()),
            "recovered": sum(before[k] == "fail" and after[k] == "pass" for k in shared),
            "regressed": sum(before[k] == "pass" and after[k] == "fail" for k in shared)}


def metrics(folder, rows, issue, config):
    """Run associations are private and scoped to the configured repository."""
    runs = {r["run"] for r in rows if r.get("issue") and r["issue"].get("id") == issue
            and r["issue"].get("scope") == scope(config)}
    tracked = set()
    for path in folder.glob("*/filing-*.json"):
        link = json.loads(path.read_text())
        if link["id"] == issue and link["scope"] == scope(config):
            runs.update(link["runs"])
            tracked.add((link["target"], "replay", link["case"]))
    linked = [r for r in rows if r["run"] in runs and not r.get("_gap")]
    if runs - {r["run"] for r in linked}:
        raise ValueError("A linked run is missing. Restore it before comparing.")
    timeline = []
    for r in linked:
        values = r["_values"]
        passed = sum(v == "pass" for v in values.values())
        timeline.append({"run": r["run"], "started": r["started"], "cases": len(values),
                         "passed": passed, "pass_percent": round(100 * passed / len(values), 2),
                         "failures": len(r["failures"]), "trace": trace_url(r),
                         "tracked_cases": {k[2]: values.get(k, "missing") for k in sorted(tracked)}})
    return {"issue": issue, "scope": scope(config), "runs": timeline,
            "change": change(linked[0]["_values"], linked[-1]["_values"]) if len(linked) > 1 else None,
            "since_previous": change(linked[-2]["_values"], linked[-1]["_values"]) if len(linked) > 1 else None}


def existing(repo):
    pages = github.api(f"repos/{repo}/issues?state=open&per_page=100", pages=True)
    if not isinstance(pages, list) or not pages or not all(isinstance(p, list) for p in pages):
        raise ValueError("Incomplete GitHub issue listing.")
    found = {}
    for page in pages:
        for ticket in page:
            github.identifier(ticket)
            if "pull_request" in ticket:
                continue
            if ticket.get("state") != "open" or type(ticket.get("number")) is not int or "body" not in ticket:
                raise ValueError("Invalid issue listing.")
            marker = (ticket["body"] or "").splitlines()[:1]
            if marker and marker[0].startswith("<!-- richy-failure-"):
                found.setdefault(marker[0], []).append(ticket["number"])
    return found


def remember(folder, key, issue, config, result):
    link = {"id": issue, "scope": scope(config), "target": result["target"], "case": result["case"],
            "runs": [result[k] for k in ("baseline", "previous", "run")]}
    parent = folder / result["run"]
    with NamedTemporaryFile("w", dir=parent, delete=False) as out:
        json.dump(link, out)
    os.replace(out.name, parent / f"filing-{key}.json")


def file_cases(root, folder, config, rows, ranked):
    selected = [item for item in ranked if item["confirmed"]]
    if not selected:
        return
    repo = config["repository"]
    connections.validate_issue(root, "GH-1", config)
    if connections.read(root) != config or github.check(repo).get("private") is not True:
        raise ValueError("Check the destination. Automatic filing requires the configured private repository.")
    if config.get("project"):
        project_board.inspect(root, config)
    tickets = existing(repo)
    for result in selected:
        key = hashlib.sha256((result["target"] + "/" + result["case"]).encode()).hexdigest()[:24]
        marker = f"<!-- richy-failure-{key} -->"
        matches = tickets.get(marker, [])
        if len(matches) > 1:
            raise ValueError("Multiple matching issues. Reconcile them before retrying.")
        if matches:
            number = matches[0]
        else:
            body = (f"{marker}\nRichy observed two consecutive failures of \x60{result['case']}\x60 "
                    f"on the same revision after a passing baseline.\n\nTarget \x60{result['target']}\x60")
            created = github.api(f"repos/{repo}/issues", method="POST",
                                 body={"title": f"Regression in {result['case']}", "body": body})
            number = created.get("number")
            if (type(number) is not int or number < 1 or str(created.get("body")).replace("\r\n", "\n") != body
                    or created.get("repository_url", "").lower() != f"https://api.github.com/repos/{repo}".lower()):
                raise ValueError("GitHub did not confirm the created issue.")
        issue = f"GH-{number}"
        remember(folder, key, issue, config, result)
        heading = "## Richy triage"
        tag = "<!-- richy-triage -->"
        summary = (f"{heading}\n{tag}\n\n**{result['priority']}** · {result['severity']} severity · "
                   f"{result['failures']} failures in {result['samples']} recent checks\n\n"
                   f"Passing run \x60{result['baseline']}\x60\n\nFailed runs \x60{result['previous']}\x60 and \x60{result['run']}\x60")
        url = trace_url(rows[-1])
        if url:
            summary += f"\n\n[Verified Langfuse trace]({url})"
        github.sync(repo, issue, summary, heading=heading, marker=tag)
        result.update(issue=issue, created=not matches, board=project_board.sync(root, config, issue))


def analyze(root, *, apply=False, run=None, issue=None, overrides=None, config=None):
    config = config if config is not None else connections.read(root)
    folder = root / ".richy-runtime/regression"
    if apply and config["tracker"] != "github":
        raise ValueError("Select GitHub Issues before filing regressions.")
    if issue:
        connections.validate_issue(root, issue, config)
        return metrics(folder, history(folder), issue, config)
    if not folder.is_dir():
        return {"run": None, "ranked": []}
    # Serialize creation across simultaneous CLI retries in the same clone.
    with (folder / ".filing.lock").open("a") if apply else open(os.devnull) as lock:
        if apply:
            fcntl.flock(lock, fcntl.LOCK_EX)
        rows = history(folder)
        gaps = [index for index, row in enumerate(rows) if row.get("_gap")]
        if gaps:
            rows = rows[gaps[-1] + 1:]
            if not rows and apply:
                raise ValueError("The latest run is incomplete or invalid. Nothing was filed.")
        if run and (not rows or rows[-1]["run"] != run):
            raise ValueError("A newer run exists. Review the latest results before filing.")
        ranked = rank(rows, overrides or {})
        if overrides and set(overrides) - {r["case"] for r in ranked}:
            raise ValueError("A severity override did not match a failing case.")
        if apply:
            file_cases(root, folder, config, rows, ranked)
        return {"run": rows[-1]["run"] if rows else None, "incomplete": len(gaps), "ranked": ranked}


def main():
    parser = argparse.ArgumentParser(prog="richy improve", description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--issue", type=connections.issue_id, help="show local issue history and changes")
    mode.add_argument("--file", action="store_true", help="file confirmed failures on the private GitHub origin")
    parser.add_argument("--severity", action="append", default=[], metavar="CASE=LEVEL",
                        help="override severity for a failing case (low, medium, high or critical)")
    args = parser.parse_args()
    overrides = {}
    for option in args.severity:
        case, _, level = option.partition("=")
        if args.issue or not case or level not in LEVELS:
            parser.error("Use --severity CASE=LEVEL with a regression ranking.")
        overrides[case] = level
    os.umask(0o077)
    print(json.dumps(analyze(ROOT, apply=args.file, issue=args.issue, overrides=overrides), indent=2))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, TypeError, ValueError, OSError, RuntimeError) as error:
        sys.exit(f"Improvement check failed: {error}")
