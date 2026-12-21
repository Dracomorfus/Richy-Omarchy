"""Run one claimed coding task in its own local Git worktree."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import signal
import subprocess
import threading

import connections
import harness


def _git(repo, *args, input=None):
    result = subprocess.run(
        ["git", "--literal-pathspecs", "-C", repo, *args],
        input=input, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace").strip() or f"git {args[0]} failed")
    return result.stdout


def _common(repo):
    return Path(os.fsdecode(_git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").rstrip(b"\n"))).resolve()


def worktree_path(repo: Path, job: dict) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", job["id"]):
        raise ValueError("Invalid worker ID")
    project = hashlib.sha256(os.fsencode(_common(repo))).hexdigest()[:24]
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    if not state.is_absolute():
        raise ValueError("XDG_STATE_HOME must be absolute")
    return state / "richy/worktrees" / project / job["id"]


def _registered(repo):
    entries = _git(repo, "worktree", "list", "--porcelain", "-z").split(b"\0\0")
    return {Path(os.fsdecode(e.split(b"\0", 1)[0][9:])).resolve()
            for e in entries if e.startswith(b"worktree ")}


def _check_checkout(repo, job, tree):
    if tree.is_symlink() or tree.resolve() not in _registered(repo) or _common(tree) != _common(repo):
        raise RuntimeError(f"Unexpected worktree at {tree}")
    top = Path(os.fsdecode(_git(tree, "rev-parse", "--show-toplevel").rstrip(b"\n")))
    if top.resolve() != tree.resolve():
        raise RuntimeError(f"Wrong checkout root at {tree}")
    if _git(tree, "symbolic-ref", "HEAD").rstrip(b"\n") != os.fsencode("refs/heads/" + job["branch"]):
        raise RuntimeError("Worker checkout is on a different branch")
    _git(tree, "merge-base", "--is-ancestor", job["base"], "HEAD")


def prepare(repo: Path, job: dict) -> Path:
    tree = worktree_path(repo, job)
    if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", job["base"]):
        raise ValueError("A worker needs a pinned base commit")
    branch = job["branch"]
    if _git(repo, "check-ref-format", "--branch", branch).rstrip(b"\n") != os.fsencode(branch):
        raise ValueError("Invalid worker branch")
    if not os.path.lexists(tree):
        registered = _registered(repo)
        if any(tree.resolve().is_relative_to(p) for p in registered):
            raise RuntimeError("Worker storage must be outside other worktrees")
        tree.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        _git(repo, "worktree", "add", "-b", branch, str(tree), job["base"])
    _check_checkout(repo, job, tree)
    return tree


def _paths(repo, *args):
    return {os.fsdecode(p) for p in _git(repo, *args).split(b"\0") if p}


def _assert_scope(paths, job):
    outside = sorted(p for p in paths
                     if not any(p == claim or p.startswith(claim + "/") for claim in job["paths"]))
    if outside:
        raise RuntimeError("Changes outside claim: " + ", ".join(map(repr, outside)))


def _inspect(repo, tree, job):
    _check_checkout(repo, job, tree)
    base_range = job["base"] + "..HEAD"
    if _git(tree, "rev-list", "--min-parents=2", base_range):
        raise RuntimeError("Worker branch contains a merge; expected linear history")
    # Include earlier commits even when their changes have since been reverted.
    commits = _git(tree, "rev-list", base_range)
    if commits:
        committed = _git(tree, "diff-tree", "--stdin", "--root", "-r", "--no-commit-id",
                         "--no-renames", "--name-only", "-z", input=commits)
        _assert_scope({os.fsdecode(p) for p in committed.split(b"\0") if p}, job)
    if _git(tree, "ls-files", "--unmerged", "-z"):
        raise RuntimeError("Worker has unresolved conflicts")
    diff = ["diff", "--name-only", "--no-renames", "--ignore-submodules=none", "-z"]
    staged = _paths(tree, *diff, "--cached")
    unstaged = _paths(tree, *diff)
    untracked = _paths(tree, "ls-files", "--others", "--exclude-standard", "-z")
    _assert_scope(staged | unstaged | untracked, job)
    return staged, unstaged | untracked


def verify(repo: Path, job: dict) -> str:
    tree = worktree_path(repo, job)
    staged, pending = _inspect(repo, tree, job)
    if staged or pending:
        raise RuntimeError("Worker has uncommitted changes")
    if not _git(tree, "diff", "--name-only", "--no-renames", "-z", job["base"], "HEAD"):
        raise RuntimeError("Worker produced no changes")
    return _git(tree, "rev-parse", "HEAD").decode().strip()


@contextmanager
def _interrupt_on_termination():
    def stop(signum, frame):
        raise InterruptedError(f"Worker interrupted by signal {signum}")
    previous = {}
    if threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGTERM, signal.SIGHUP):
            previous[sig] = signal.signal(sig, stop)
    try:
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def _execute(tree, prompt):
    lock_fd = os.environ.get("RICHY_WORKER_LOCK_FD")
    args = harness.command(connections.read(tree), worker=True)
    import guard
    child_env = harness.environment(args[0])
    guard.attach(args, child_env, connections.review_settings(tree), tree, worker=True)
    with _interrupt_on_termination():
        proc = subprocess.Popen(args, cwd=tree, env=child_env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True,
                                pass_fds=(int(lock_fd),) if lock_fd else ())
        try:
            proc.communicate(prompt.encode())
        except BaseException:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            # The CLI wrapper may exit while a child still holds the worker lease.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            raise
    if proc.returncode != 0:
        raise RuntimeError(f"{args[0]} exited with status {proc.returncode}; inspect preserved worktree {tree}")


def run(repo: Path, job: dict, task: str) -> str:
    if not task.strip():
        raise ValueError("Worker task must contain instructions")
    tree = prepare(repo, job)
    _inspect(repo, tree, job)
    claims = "\n".join(f"- {p}" for p in job["paths"])
    state_instructions = ""
    if (tree / "_tools/task_state.py").is_file():
        issue = job["issue"]
        state_instructions = (
            f"Read the coordinator's checked facts with `./richy state keys {issue}` and "
            f"`./richy state get {issue} FIELD`. Recheck changeable facts at the source. "
            f"Save your own checked findings with `./richy state --local set {issue} FIELD VALUE --source EVIDENCE`. "
            "Use `state --local capture` to copy a scalar directly from checked JSON. "
            f"After compaction or retry, recover them with `./richy state --local keys {issue}` and "
            f"`./richy state --local get {issue} FIELD`. "
        )
    prompt = (
        f"You are the coding worker for {job['issue']} in this isolated worktree. "
        "The coordinator handles Git commits, pushes, issue updates, and handoffs. "
        f"{state_instructions}"
        "Limit code and project file edits to the literal paths below. Run relevant local checks. "
        "Do not publish, change branches, commit, delegate, or modify external services. "
        "Leave your changes in the worktree for the coordinator.\n\n"
        f"Claimed paths:\n{claims}\n\nTask:\n{task}"
    )
    _execute(tree, prompt)
    staged, pending = _inspect(repo, tree, job)
    if pending:
        # Literal, NUL-delimited pathspecs avoid wildcard expansion and argv size limits.
        names = b"".join(os.fsencode(p) + b"\0" for p in sorted(pending))
        _git(tree, "add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul", input=names)
    if staged or pending:
        if _git(tree, "diff", "--cached", "--name-only", "-z"):
            _git(tree, "commit", "-m", f"{job['issue']}: {job['worker']} worker changes")
    return verify(repo, job)
