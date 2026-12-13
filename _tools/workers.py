"""Coordinate isolated coding workers against shared claims on origin."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from uuid import uuid4

from worker_claims import Registry, normalize_paths
import connections
import worker_run


def git(repo, *args):
    result = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True,
                            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"git {args[0]} failed")
    return result.stdout.strip()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def issue_id(text):
    try:
        return connections.issue_id(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def arguments(argv):
    p = argparse.ArgumentParser(prog="richy workers", description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    claim = sub.add_parser("claim", help="reserve one worker's literal repo paths")
    claim.add_argument("--issue", required=True, type=issue_id)
    claim.add_argument("--worker", required=True, help="short lowercase worker name")
    claim.add_argument("--path", dest="paths", action="append", required=True)
    ls = sub.add_parser("list", help="read shared claims from origin as JSON")
    ls.add_argument("--issue", type=issue_id)
    load = sub.add_parser("capacity", help="show open work and available claim slots across issues")
    load.add_argument("--slots", type=int, help="override the planned capacity for this report")
    for action in ("report", "sync"):
        cmd = sub.add_parser(action, help="format a status comment" if action == "report" else
                             "publish the current status comment to the chosen tracker")
        cmd.add_argument("--issue", type=issue_id, required=True)
    for action, desc in [
        ("run", "start or resume the coding task in its worktree"),
        ("submit", "publish already committed, scope-checked work for review"),
        ("recover", "mark a stopped local supervisor's run interrupted"),
        ("finish", "close a reviewed claim after its commit reaches origin/main"),
        ("release", "abandon a claim while preserving its local work"),
    ]:
        cmd = sub.add_parser(action, help=desc)
        cmd.add_argument("id", help="claim ID")
        if action == "run":
            cmd.add_argument("--task", required=True)
        if action == "release":
            cmd.add_argument("--reason", required=True)
    return p.parse_args(argv)


def local_registry(repo):
    common = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    directory = common / "richy-workers"
    directory.mkdir(mode=0o700, exist_ok=True)
    return directory


@contextmanager
def ownership(repo, job_id):
    if not re.fullmatch(r"[0-9a-f]{32}", job_id):
        raise ValueError("Supply the full claim ID from richy workers list.")
    try:
        file = (local_registry(repo) / job_id).open("rb")
    except FileNotFoundError:
        raise ValueError("Manage this claim from the Git clone that reserved it.") from None
    with file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("This worker still holds its local execution lock.") from None
        yield file.fileno()


def reserve(repo, registry, args):
    if not re.fullmatch("[a-z][a-z0-9-]{0,39}", args.worker):
        raise ValueError("Use a lowercase worker name of at most 40 letters, digits or hyphens.")
    paths = normalize_paths(repo, args.paths)
    job_id = uuid4().hex
    job = dict(id=job_id, issue=args.issue, worker=args.worker, paths=paths,
               branch=f"richy/work/{args.issue.lower()}-{args.worker}-{job_id[:12]}",
               base=git(repo, "rev-parse", "--verify", "HEAD^{commit}"), updated=now())
    marker = local_registry(repo) / job_id
    marker.touch(mode=0o600, exist_ok=False)
    try:
        return registry.claim(job)
    except ValueError:
        marker.unlink()
        raise


def render_report(issue, records):
    jobs = sorted((j for j in records.values() if j["issue"] == issue),
                  key=lambda j: (j["worker"], j["id"]))
    def escape(s):
        return re.sub(r"([^\w ./-])", r"\\\1", s.replace("\n", " "))

    lines = ["## Richy worker claims", "<!-- richy-worker-claims -->", "", f"Issue {issue}", ""]
    for j in jobs:
        paths = ", ".join(escape(path) for path in j["paths"])
        lines += [f"- **{j['worker']}** · {j['state']} · {paths}",
                  f"  - Branch `{j['branch']}` · claim `{j['id']}`"]
        if j.get("result"):
            lines.append(f"  - Result `{j['result']}`")
        if j.get("reason"):
            lines.append("  - " + escape(j["reason"]))
    if not jobs:
        lines.append("No claims have been registered for this issue.")
    return "\n".join(lines)


def capacity(records, slots):
    if slots is not None and slots < 1:
        raise ValueError("Use a positive slot count.")
    counts = dict.fromkeys(("claimed", "running", "review", "interrupted"), 0)
    workers = {}
    for record in records.values():
        state = record["state"]
        if state in ("released", "integrated"):
            continue
        if state not in counts:
            raise ValueError("Unknown claim state. Cannot estimate capacity.")
        counts[state] += 1
        workers.setdefault(record["worker"], []).append({
            k: record[k] for k in ("issue", "id", "state", "paths", "updated")
        })
    held = sum(counts.values())
    return {"slots": slots, "held": held, "available": None if slots is None else max(0, slots - held),
            "over_capacity": None if slots is None else max(0, held - slots),
            "states": counts, "workers": workers}


def sync_current(repo, registry, issue):
    config = connections.read(repo)
    if config["tracker"] == "none":
        return "Issue publishing is off. Use ./richy setup to connect a tracker."
    # Parallel workers can finish in either order. Read the current snapshot
    # inside the publishing lock so an older local report can't arrive last.
    with (local_registry(repo) / f"{issue}.sync").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        records = registry.list()
        comment = connections.publish(repo, config, issue, render_report(issue, records))
        if config.get("project"):
            import project_board
            jobs = [r for r in records.values() if r["issue"] == issue]
            if jobs:
                project_board.sync(repo, config, issue, project_board.status_for(jobs))
        return comment


def announce(repo, registry, record):
    try:
        sync_current(repo, registry, record["issue"])
    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        print(f"Claim recorded on origin. Tracker sync needs a retry: {exc}\n"
              f"Run ./richy workers sync --issue {record['issue']}", file=sys.stderr)
    return record


def publish(repo, job, sha):
    verified = worker_run.verify(repo, job)
    if verified != sha:
        raise ValueError("The worker branch changed during review. Inspect the worktree.")
    git(repo, "push", "origin", f"{sha}:refs/heads/{job['branch']}")


def execute(repo, registry, args, job, lock_fd):
    job_id = job["id"]

    def move(expected, state, **updates):
        record = registry.transition(job_id, expected, state, updated=now(), **updates)
        return announce(repo, registry, record)

    if args.action == "recover":
        return move({"running"}, "interrupted", reason="Supervisor stopped. Worktree retained.")
    if args.action == "release":
        reason = args.reason.strip()
        if not reason or len(reason) > 350:
            raise ValueError("Provide a shareable reason between 1 and 350 characters.")
        return move({"claimed", "interrupted", "review"}, "released", reason=reason)
    if args.action == "finish":
        if job["state"] == "integrated":
            return job
        if job["state"] != "review" or not job.get("result"):
            raise ValueError("Only a reviewed worker result can be marked integrated.")
        ref = "refs/heads/main"
        head = git(repo, "ls-remote", "--exit-code", "origin", ref).split()[0]
        git(repo, "fetch", "--no-write-fetch-head", "--no-tags", "origin", head)
        try:
            git(repo, "merge-base", "--is-ancestor", job["result"], head)
        except RuntimeError:
            raise ValueError("The reviewed commit has not reached origin/main.") from None
        return move({"review"}, "integrated")
    if not getattr(args, "task", "submit").strip():
        raise ValueError("Give the worker a task with an acceptance check.")
    running = move({"claimed", "interrupted"}, "running", reason="")
    try:
        if args.action == "run":
            os.environ["RICHY_WORKER_LOCK_FD"] = str(lock_fd)
            sha = worker_run.run(repo, running, args.task)
        else:
            sha = worker_run.verify(repo, running)
        publish(repo, running, sha)
        return move({"running"}, "review", result=sha)
    except (Exception, KeyboardInterrupt):
        try:
            move({"running"}, "interrupted", reason="Run or submission stopped. Inspect the retained worktree.")
        except (OSError, RuntimeError, ValueError) as exc:
            print(f"Could not record interruption. Retry recover after checking origin: {exc}", file=sys.stderr)
        raise


def main(argv):
    args = arguments(argv)
    repo = Path(__file__).resolve().parents[1]
    registry = Registry(repo)
    if args.action not in {"capacity", "list", "report"}:
        connections.check_worker_origin(repo)
    if args.action == "claim":
        connections.validate_issue(repo, args.issue, connections.read(repo))
        result = announce(repo, registry, reserve(repo, registry, args))
    elif args.action == "capacity":
        slots = args.slots if args.slots is not None else connections.read(repo).get("slots")
        result = capacity(registry.list(), slots)
    elif args.action == "sync":
        print(sync_current(repo, registry, args.issue))
        return
    elif args.action in {"list", "report"}:
        records = registry.list()
        if args.action == "report":
            print(render_report(args.issue, records))
            return
        result = [j for j in records.values() if not args.issue or j["issue"] == args.issue]
    else:
        with ownership(repo, args.id) as lock_fd:
            job = registry.list().get(args.id)
            if not job:
                raise ValueError("This claim is missing from the shared registry.")
            result = execute(repo, registry, args, job, lock_fd)
            if args.action in {"run", "submit", "recover"}:
                print("Worktree:", worker_run.worktree_path(repo, result), file=sys.stderr)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        sys.exit(str(error))
    except KeyboardInterrupt:
        sys.exit(130)
