import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]


class WorkersCLI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "workers@example.invalid")
        origin = self.root / "remote.git"
        self.git("init", "-q", "--bare", str(origin))
        self.git("remote", "add", "origin", str(origin))
        shutil.copy2(ROOT / "richy", self.repo)
        tools = self.repo / "_tools"
        tools.mkdir()
        for name in ("workers.py", "worker_claims.py", "worker_run.py", "task_state.py", "connections.py", "harness.py", "guard.py"):
            shutil.copy2(ROOT / "_tools" / name, tools)
        self.settings = self.repo / ".git/richy-settings.json"
        self.settings.write_text(json.dumps({"tracker": "linear", "langfuse": False}))
        shutil.copy2(ROOT / ".gitignore", self.repo)
        (tools / "worker_linear.py").write_text(
            'import os\nfrom pathlib import Path\ndef sync(issue, body):\n'
            '    if os.environ.get("SYNC_FAIL"): raise RuntimeError("offline")\n'
            '    Path(os.environ["REPORT"]).write_text(body)\n    return "comment-id"\n')
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.git("push", "-qu", "origin", "main")
        binary = self.root / "bin"
        binary.mkdir()
        self.codex = binary / "codex"
        self.shim('echo result > owned')
        self.env = {**os.environ, "PATH": str(binary) + ":" + os.environ["PATH"],
                    "XDG_STATE_HOME": str(self.root / "state"), "REPORT": str(self.root / "report")}

    def shim(self, command):
        self.codex.write_text("#!/bin/sh\ncat >/dev/null\n" + command + "\n")
        self.codex.chmod(0o700)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, capture_output=True,
                              text=True, check=True).stdout.strip()

    def cli(self, *args, ok=True):
        p = subprocess.run(["./richy", "workers", *args], cwd=self.repo, env=self.env,
                           capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode == 0, ok, p.stderr)
        return p.stdout.strip() if ok else p.stderr

    def claim(self):
        return json.loads(self.cli("claim", "--issue", "TEST-1", "--worker", "one", "--path", "owned"))

    def test_review_requires_remote_integration_before_claim_is_free(self):
        job = self.claim()
        self.assertIn("claimed", (self.root / "report").read_text())
        submitted = json.loads(self.cli("run", job["id"], "--task", "write owned"))
        self.assertEqual(submitted["state"], "review")
        self.assertEqual(self.git("ls-remote", "origin", "refs/heads/" + job["branch"]).split()[0],
                         submitted["result"])
        self.assertIn("origin/main", self.cli("finish", job["id"], ok=False))
        self.assertIn("overlaps", self.cli("claim", "--issue", "TEST-1", "--worker", "other",
                                           "--path", "owned", ok=False))
        self.git("merge", "--ff-only", job["branch"])
        self.git("push", "-q", "origin", "main")
        self.assertEqual(json.loads(self.cli("finish", job["id"]))["state"], "integrated")
        self.assertIn("integrated", (self.root / "report").read_text())
        self.assertEqual(self.claim()["state"], "claimed")

    def test_offline_linear_keeps_claim_and_sync_retries(self):
        self.env["SYNC_FAIL"] = "1"
        job = self.claim()
        del self.env["SYNC_FAIL"]
        self.assertEqual(self.cli("sync", "--issue", "TEST-1"), "comment-id")
        self.assertIn(job["id"], (self.root / "report").read_text())

    def test_public_distribution_cannot_receive_claims(self):
        self.settings.unlink()
        public = "https://github.com/Dracomorfus/Richy-Omarchy.git"
        self.git("remote", "set-url", "--push", "origin", public)
        self.env["GIT_ALLOW_PROTOCOL"] = "file"
        self.assertEqual(json.loads(self.cli("capacity"))["held"], 0)
        for flag in ("push", "fetch"):
            if flag == "fetch":
                self.git("remote", "set-url", "--push", "origin", str(self.root / "remote.git"))
                self.git("remote", "set-url", "origin", public)
            error = self.cli("claim", "--issue", "TASK-1", "--worker", "one", "--path", "owned", ok=False)
            self.assertIn("your own", error)
            self.assertFalse((self.repo / ".git/richy-workers").exists())

    def test_unconfigured_claims_use_git_without_publishing(self):
        self.settings.unlink()
        job = self.claim()
        self.assertIn(job["id"], self.cli("report", "--issue", "TEST-1"))
        self.assertIn("publishing is off", self.cli("sync", "--issue", "TEST-1"))
        self.assertFalse((self.root / "report").exists())

    def test_capacity_reads_real_claims_and_release_restores_slot(self):
        job = self.claim()
        self.assertIsNone(json.loads(self.cli("capacity"))["available"])
        result = json.loads(self.cli("capacity", "--slots", "1"))
        self.assertEqual(result["available"], 0)
        self.assertEqual(result["workers"]["one"][0]["id"], job["id"])
        self.cli("release", job["id"], "--reason", "test complete")
        self.assertEqual(json.loads(self.cli("capacity", "--slots", "1"))["available"], 1)

    def test_incorrect_tracker_id_stops_before_claim(self):
        self.assertIn("GitHub", self.cli("claim", "--issue", "12", "--worker", "one",
                                        "--path", "owned", ok=False))
        self.assertEqual(json.loads(self.cli("list")), [])

    def test_worker_recovers_checked_facts_and_keeps_local_findings_out_of_commit(self):
        subprocess.run(["./richy", "state", "set", "test-1", "label", "Cedar", "--source", "run-9"],
                       cwd=self.repo, check=True)
        self.codex.write_text("""#!/bin/sh
set -eu
brief=$(cat)
echo "$brief" | grep -Fq './richy state get TEST-1 FIELD'
echo "$brief" | grep -Fq './richy state --local set TEST-1 FIELD'
./richy state get TEST-1 label > owned
./richy state --local set TEST-1 seen Cedar --source tested
""")
        job = self.claim()
        result = json.loads(self.cli("run", job["id"], "--task", "Check the label"))
        self.assertEqual(json.loads(self.git("show", result["result"] + ":owned")),
                         {"value": "Cedar", "source": "run-9"})
        self.assertEqual(self.git("diff", "--name-only", job["base"], result["result"]), "owned")

    def test_hard_kill_keeps_claim_locked_until_child_exits(self):
        self.shim('echo $$ > "$REPORT.pid"; exec sleep 50')
        job = self.claim()
        proc = subprocess.Popen(["./richy", "workers", "run", job["id"], "--task", "wait"],
                                cwd=self.repo, env=self.env, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
        self.addCleanup(proc.kill)
        child_file = self.root / "report.pid"
        for _ in range(120):
            if child_file.exists() and child_file.read_text().strip(): break
            time.sleep(.05)
        self.assertTrue(child_file.exists())
        child = int(child_file.read_text())
        try:
            proc.kill()
            proc.wait(timeout=5)
            self.assertIn("execution lock", self.cli("recover", job["id"], ok=False))
        finally:
            os.killpg(child, signal.SIGTERM)
        for _ in range(100):
            if not Path(f"/proc/{child}/fd").exists() or not list(Path(f"/proc/{child}/fd").glob("*")):
                break
            time.sleep(.02)
        self.assertEqual(json.loads(self.cli("recover", job["id"]))["state"], "interrupted")
        self.shim("echo recovered > owned")
        self.assertEqual(json.loads(self.cli("run", job["id"], "--task", "resume"))["state"], "review")
