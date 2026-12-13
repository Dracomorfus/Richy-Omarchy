"""Coordinate literal path reservations across clones through one Git ref on origin."""

import json
import os
from pathlib import Path
import re
import subprocess


REF = "refs/heads/richy/claims"
ACTIVE = {"claimed", "running", "interrupted", "review"}
TERMINAL = {"released", "integrated"}
IDENTITY = {"id", "issue", "worker", "paths", "base", "branch"}


def normalize_paths(repo, paths):
    """Validate literal repository-relative paths and return one spelling for each."""
    if isinstance(paths, (str, bytes)) or not paths:
        raise ValueError("Supply at least one repository-relative claim path.")
    normalized = set()
    for path in paths:
        if not isinstance(path, str) or not path:
            raise ValueError("Each claim path must be a nonempty string.")
        path = path.removesuffix("/")
        parts = path.split("/")
        if (any(part in {"", ".", ".."} or part.lower() == ".git" for part in parts)
                or any(c in path for c in "\\:*?[]")
                or any(ord(c) < 32 or ord(c) == 127 for c in path)):
            raise ValueError(f"Invalid literal repository-relative path: {path!r}")
        here = Path(repo)
        for part in parts:
            here /= part
            if here.is_symlink():
                raise ValueError(f"Claim path crosses a symlink: {path!r}")
        normalized.add(path)
    if not normalized:
        raise ValueError("Supply at least one claim path.")
    return sorted(normalized)


def overlaps(left, right):
    return left == right or left.startswith(right + "/") or right.startswith(left + "/")


class Registry:
    def __init__(self, repo):
        self.repo = Path(repo)

    def _git(self, *args, data=None, check=True):
        result = subprocess.run(["git", *args], cwd=self.repo, input=data,
                                capture_output=True, text=True,
                                env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        if check and result.returncode:
            raise RuntimeError(result.stderr.strip() or f"git {args[0]} failed")
        return result

    def _snapshot(self):
        # Never substitute a possibly stale local tracking ref if origin is offline.
        row = self._git("ls-remote", "--refs", "origin", REF).stdout.strip()
        if not row:
            return None, {}
        head, ref = row.split()
        if ref != REF:
            raise RuntimeError(f"Unexpected remote registry ref: {ref}")
        if self._git("cat-file", "-e", head + "^{commit}", check=False).returncode:
            self._git("fetch", "--no-write-fetch-head", "--no-tags", "--refmap=", "origin", REF)
        records = json.loads(self._git("show", head + ":claims.json").stdout)
        if not isinstance(records, dict) or any(
            not isinstance(record, dict) or record.get("id") != key
            or not IDENTITY.issubset(record) or record.get("state") not in ACTIVE | TERMINAL
            or not isinstance(record["paths"], list) or not record["paths"]
            or not all(isinstance(path, str) and path for path in record["paths"])
            for key, record in records.items()
        ):
            raise RuntimeError("Invalid claims.json on origin; repair the registry before continuing.")
        return head, records

    def list(self):
        return self._snapshot()[1]

    def _write(self, message, change):
        head, records = self._snapshot()
        for _ in range(12):
            record = change(records)
            if records.get(record["id"]) == record:
                return record
            records[record["id"]] = record
            body = json.dumps(records, indent=2, sort_keys=True) + "\n"
            blob = self._git("hash-object", "-w", "--stdin", data=body).stdout.strip()
            tree = self._git("mktree", data=f"100644 blob {blob}\tclaims.json\n").stdout.strip()
            parent = ["-p", head] if head else []
            commit = self._git("commit-tree", tree, *parent, "-m", message).stdout.strip()
            # The new commit descends from our snapshot. The lease also protects
            # creation races and detects deletion or replacement of the remote ref.
            push = self._git("push", "--porcelain", f"--force-with-lease={REF}:{head or ''}",
                             "origin", f"{commit}:{REF}", check=False)
            if push.returncode == 0:
                return record
            previous = head
            head, records = self._snapshot()
            if head == previous:
                raise RuntimeError(push.stderr.strip() or "Origin rejected the registry update.")
            if head and not self._git("merge-base", "--is-ancestor", commit, head, check=False).returncode:
                return record  # Origin accepted the update before the connection failed.
        raise RuntimeError("The claims registry kept changing. Retry this operation.")

    def claim(self, job):
        if not IDENTITY.issubset(job):
            raise ValueError("Missing claim fields: " + ", ".join(sorted(IDENTITY - job.keys())))
        job = {**job, "paths": normalize_paths(self.repo, job["paths"])}
        if not re.fullmatch(r"[0-9a-f]{32}", job["id"]):
            raise ValueError("A job ID must be a lowercase UUID hex string.")
        if job.get("state", "claimed") != "claimed":
            raise ValueError("A new job starts in the claimed state.")
        job["state"] = "claimed"

        def reserve(records):
            existing = records.get(job["id"])
            if existing is not None:
                if existing == job:
                    return existing
                raise ValueError(f"Job ID {job['id']} is already registered.")
            for record in records.values():
                if record["state"] not in ACTIVE:
                    continue
                for proposed in job["paths"]:
                    for owned in record["paths"]:
                        if overlaps(proposed, owned):
                            raise ValueError(f"{proposed!r} overlaps {owned!r} held by "
                                             f"{record['worker']} ({record['issue']}, {record['id']}).")
            return job

        return self._write(f"Claim paths for {job['issue']} ({job['worker']})", reserve)

    def transition(self, job_id, expected, state, **updates):
        if state not in ACTIVE | TERMINAL or IDENTITY.intersection(updates):
            raise ValueError("Invalid claim state or an attempt to change its identity.")

        def move(records):
            if job_id not in records:
                raise ValueError(f"Unknown claim {job_id}.")
            record = records[job_id]
            if record["state"] not in expected or record["state"] in TERMINAL:
                raise ValueError(f"Claim {job_id} is {record['state']}; expected {sorted(expected)}.")
            return {**record, **updates, "state": state}

        return self._write(f"Mark claim {job_id} {state}", move)
