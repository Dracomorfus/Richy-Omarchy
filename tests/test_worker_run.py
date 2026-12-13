import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / "_tools"
sys.path.insert(0, str(TOOLS))
import worker_run


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True, stderr=subprocess.PIPE).strip()


class WorkerRunTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        env = patch.dict(os.environ, {"PATH": f"{self.bin}:{os.environ['PATH']}",
                                      "XDG_STATE_HOME": str(self.root / "state")})
        env.start()
        self.addCleanup(env.stop)
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.email", "worker@example.invalid")
        git(self.repo, "config", "user.name", "Test")
        (self.repo / ".gitignore").write_text("*.cache\n")
        (self.repo / "outside").write_text("existing\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "base")
        self.job = {"id": "b"*32, "branch": "richy/test-worker", "issue": "TEST-1",
                    "base": git(self.repo, "rev-parse", "HEAD"), "worker": "one", "paths": ["owned"]}
        self.tree = worker_run.prepare(self.repo, self.job)

    def codex(self, script):
        shim = self.bin / "codex"
        shim.write_text("#!/bin/sh\nset -eu\n" + script + "\n")
        shim.chmod(0o700)


    def alternate(self, provider, model, binary, args):
        worker_run.connections.save(self.repo, dict(worker_run.connections.DEFAULTS, provider=provider, model=model))
        executable = self.bin / binary
        executable.write_text(f"""#!/bin/sh
set -eu
if [ "$1" = --version ]; then echo 'opencode v2.5.1'; exit; fi
test "$*" = '{args}'
test -n "$RICHY_CHAT_ID"
test -z "${{CODEX_THREAD_ID:-}}"
grep -q 'Claimed paths' /dev/stdin
echo tested > owned
""")
        executable.chmod(0o700)
        commit = worker_run.run(self.repo, self.job, "Write owned")
        self.assertEqual(commit, worker_run.verify(self.repo, self.job))

    def test_claude_worktree(self):
        self.alternate("claude", "opus", "claude", "--model opus --print --no-session-persistence "
                       "--permission-mode acceptEdits --tools Read,Glob,Grep,Edit,Write")

    def test_opencode_worktree(self):
        self.alternate("opencode", "google/test", "opencode", "run --standalone --model google/test")

    def test_grok_worktree(self):
        self.alternate("grok", "xai/grok-test", "opencode", "run --standalone --model xai/grok-test")

    def test_prepare_same_path_from_linked_tree(self):
        self.assertEqual(worker_run.prepare(self.tree, self.job), self.tree)
        self.assertEqual(worker_run.worktree_path(self.repo, self.job), self.tree)
        self.assertFalse(self.tree.is_relative_to(self.repo))
        self.assertEqual(git(self.tree, "rev-parse", "HEAD"), self.job["base"])

    def test_reject_unregistered_existing_directory(self):
        job = dict(self.job, id="a"*32)
        target = worker_run.worktree_path(self.repo, job)
        target.mkdir()
        with self.assertRaisesRegex(RuntimeError, "Unexpected worktree"):
            worker_run.prepare(self.repo, job)
        self.assertTrue(target.is_dir())

    def test_commits_scoped_files_and_excludes_ignored_output(self):
        self.codex("""test "$*" = '--ask-for-approval never exec --sandbox workspace-write --ephemeral -'
grep -F -q 'Write the file' /dev/stdin
mkdir -p owned
touch owned/'file [v1]' owned/'two
lines' owned/build.cache
""")
        commit = worker_run.run(self.repo, self.job, "Write the file")
        self.assertEqual(commit, worker_run.verify(self.repo, self.job))
        diff = subprocess.check_output(["git", "-C", self.tree, "diff", "--name-only", "-z",
                                        self.job["base"], commit])
        self.assertEqual(diff.split(b"\0"), [b"owned/file [v1]", b"owned/two\nlines", b""])
        self.assertFalse((self.repo / "owned").exists())

    def test_reject_cross_boundary_rename(self):
        self.codex("mkdir owned; mv outside owned/moved")
        with self.assertRaisesRegex(RuntimeError, "outside"):
            worker_run.run(self.repo, self.job, "Move")
        self.assertTrue((self.tree / "owned/moved").exists())
        self.assertEqual(git(self.tree, "rev-parse", "HEAD"), self.job["base"])

    def test_reject_committed_then_reverted_outside_change(self):
        self.codex("""echo 'bad' >>outside
git commit -qam outside
git revert --no-edit HEAD
mkdir owned; touch owned/good
""")
        with self.assertRaisesRegex(RuntimeError, "outside"):
            worker_run.run(self.repo, self.job, "Make scoped change")

    def test_reject_dirty_result_changed_branch_or_no_changes(self):
        with self.assertRaisesRegex(RuntimeError, "no changes"):
            worker_run.verify(self.repo, self.job)
        (self.tree / "owned").write_text("wip\n")
        with self.assertRaisesRegex(RuntimeError, "uncommitted"):
            worker_run.verify(self.repo, self.job)
        git(self.tree, "switch", "-qc", "different")
        with self.assertRaisesRegex(RuntimeError, "different branch"):
            worker_run.prepare(self.repo, self.job)

    def test_interrupted_worker_keeps_partial_edit_and_can_resume(self):
        self.codex('cat >/dev/null; echo partial > owned; exec sleep 60')
        code = ("import sys; from pathlib import Path; "
                f"sys.path.insert(0, {str(TOOLS)!r}); import worker_run; "
                f"worker_run.run(Path({str(self.repo)!r}), {self.job!r}, 'Work')")
        proc = subprocess.Popen([sys.executable, "-c", code],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(200):
                if (self.tree / "owned").exists() or proc.poll() is not None:
                    break
                time.sleep(.025)
            self.assertTrue((self.tree / "owned").exists())
            proc.send_signal(signal.SIGTERM)
            self.assertNotEqual(proc.wait(timeout=8), 0)
            self.assertEqual((self.tree / "owned").read_text(), "partial\n")
            self.codex('echo completed >> owned')
            result = worker_run.run(self.repo, self.job, "Finish the existing edit")
            self.assertEqual(result, worker_run.verify(self.repo, self.job))
            self.assertEqual((self.tree / "owned").read_text(), "partial\ncompleted\n")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


    def test_shared_model_reaches_worker_without_overriding_approval_flags(self):
        worker_run.connections.save(self.repo, dict(worker_run.connections.DEFAULTS, model="demo-model"))
        self.codex("""test "$*" = '--model demo-model --ask-for-approval never exec --sandbox workspace-write --ephemeral -'
cat >/dev/null
echo ok >owned
""")
        worker_run.run(self.repo, self.job, "Test model")
        self.assertEqual((self.tree / "owned").read_text(), "ok\n")


if __name__ == "__main__":
    unittest.main()
