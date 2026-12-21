import concurrent.futures
import json
import os
from uuid import uuid4
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class TaskStateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.scratch = Path(tmp.name)
        self.repo = self.scratch / "main with spaces"
        self.git("init", "-q", self.repo, cwd=self.scratch)
        shutil.copy2(ROOT / "richy", self.repo)
        shutil.copy2(ROOT / ".gitignore", self.repo)
        (self.repo / "_tools").mkdir()
        shutil.copy2(ROOT / "_tools/task_state.py", self.repo / "_tools")
        self.git("add", ".")
        self.git("-c", "user.email=test@example.invalid", "-c", "user.name=Test", "commit", "-qm", "initial")

    def git(self, *args, cwd=None):
        return subprocess.check_output(["git", *args], cwd=cwd or self.repo, text=True).strip()

    def cli(self, *args, rc=0, repo=None, stdin=None):
        p = subprocess.run([str((repo or self.repo) / "richy"), *args], input=stdin, capture_output=True, text=True)
        self.assertEqual(p.returncode, rc, p.stderr)
        return p.stdout.strip()

    def test_fresh_reads_create_nothing_and_errors_are_distinct(self):
        for action in [("tasks",), ("keys", "demo")]:
            self.assertEqual(self.cli("state", *action), "")
        self.assertEqual(json.loads(self.cli("state", "get", "demo", "size", rc=1))["status"], "unknown")
        self.assertFalse((self.repo / "memory").exists())
        self.cli("state", "set", "../x", "size", "1", "--source", "test", rc=2)
        self.cli("state", "set", "demo", "size", "1", "--source", " ", rc=2)
        folder = self.repo / "memory/state"
        folder.mkdir(parents=True)
        for damaged in ["{unfinished", '["wrong schema"]', '{"size":{"value":null}}']:
            (folder / "demo.json").write_text(damaged)
            self.cli("state", "get", "demo", "size", rc=2)
            self.cli("state", "set", "demo", "size", "3", "--source", "attempt", rc=2)
            self.assertEqual((folder / "demo.json").read_text(), damaged)

    def test_replacement_withdrawal_and_restoration_are_scoped(self):
        self.cli("state", "set", "Demo", "Size", "10", "--source", "old run")
        self.cli("state", "set", "other", "size", "10", "--source", "sibling")
        self.cli("state", "set", "DEMO", "SIZE", "42 × 9", "--source", "new run")
        self.assertEqual(json.loads(self.cli("state", "get", "demo", "size")), {"value": "42 × 9", "source": "new run"})
        self.cli("state", "forget", "demo", "size", "--source", "retracted")
        self.assertEqual(self.cli("state", "show", "demo"), "{}")
        unknown = json.loads(self.cli("state", "get", "demo", "size", rc=1))
        self.assertEqual(unknown, {"status": "unknown", "value": None, "source": None, "withdrawn_by": "retracted"})
        self.assertEqual(json.loads(self.cli("state", "get", "other", "size"))["source"], "sibling")
        self.cli("state", "set", "demo", "size", "20", "--source", "restored")
        path = self.repo / "memory/state/demo.json"
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        self.git("check-ignore", str(path))
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_concurrent_writes_keep_each_key(self):
        def record(index):
            self.cli("state", "set", "parallel", f"key-{index}", str(index), "--source", "checked")
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(record, range(12)))
        self.assertEqual(len(json.loads(self.cli("state", "show", "parallel"))), 12)

    def test_capture_copies_checked_scalars_and_preserves_last_value_on_missing_data(self):
        capture = ("state", "capture", "demo-14", "width", "terminalWidthLogicalPx", "--source", "snapshot")
        self.cli(*capture, stdin='{"terminalWidthLogicalPx":1280}')
        for inconclusive in ['{}', 'null', '{', '{"terminalWidthLogicalPx":null}', '{"terminalWidthLogicalPx":[720]}']:
            self.cli(*capture, stdin=inconclusive, rc=2)
        result = json.loads(self.cli("state", "get", "demo-14", "width"))
        self.assertEqual(result, {"value": "1280", "source": "snapshot"})
        for value in ["0.01200", "false"]:
            self.cli(*capture, stdin='{"terminalWidthLogicalPx":' + value + '}')
            self.assertEqual(json.loads(self.cli("state", "get", "demo-14", "width"))["value"], value)

    def test_find_matches_complete_names_and_leaves_ambiguity_visible(self):
        for key in ["port", "terminal.width", "terminal_width"]:
            self.cli("state", "set", "task", key, "value", "--source", "checked")
        self.assertEqual(json.loads(self.cli("state", "find", "task", "Which port?")), ["port"])
        self.assertEqual(json.loads(self.cli("state", "find", "task", "Show the TERMINAL width.")),
                         ["terminal.width", "terminal_width"])
        self.assertEqual(json.loads(self.cli("state", "find", "task", "Is it portable?")), [])
        self.cli("state", "forget", "task", "port", "--source", "withdrawn")
        self.assertEqual(json.loads(self.cli("state", "find", "task", "Which port?")), [])

    def test_linked_worker_reads_live_state_and_keeps_local_observations(self):
        tree = self.scratch / "worker"
        self.git("worktree", "add", "-q", "--detach", tree)
        self.cli("state", "set", "issue-10", "width", "12", "--source", "fixture")
        self.assertEqual(self.cli("state", "keys", "issue-10", repo=tree), "width")
        self.cli("state", "--local", "set", "issue-10", "width", "99", "--source", "worker check", repo=tree)
        self.assertEqual(json.loads(self.cli("state", "get", "issue-10", "width", repo=tree))["value"], "12")
        self.assertEqual(json.loads(self.cli("state", "--local", "get", "issue-10", "width", repo=tree))["value"], "99")
        self.assertEqual(self.git("status", "--porcelain", cwd=tree), "")

    def test_resume_is_scoped_to_chat_and_reads_corrected_or_withdrawn_facts(self):
        a, b = str(uuid4()), str(uuid4())

        def run(chat, *args, stdin=None):
            return subprocess.check_output([self.repo / "richy", *args], cwd=self.repo, text=True,
                                           env={**os.environ, "CODEX_THREAD_ID": chat}, input=stdin)

        def checkpoint(chat, label, *args):
            run(chat, "checkpoint", "--goal", label, "--next", "check " + label,
                "--done", "setup", "--evidence", "fixture", *args)

        checkpoint(a, "A", "--task", "alpha", "--field", "size")
        self.assertEqual((self.repo / "memory/state").stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.repo / "memory/state/chats" / (a + ".json")).stat().st_mode & 0o777, 0o600)
        self.cli("state", "set", "alpha", "size", "10", "--source", "old")
        checkpoint(b, "B", "--task", "beta", "--field", "size")
        self.cli("state", "set", "beta", "size", "30", "--source", "B")
        self.cli("state", "set", "alpha", "size", "20", "--source", "corrected")
        self.assertEqual(json.loads(run(a, "resume"))["current_facts"]["size"], {"value": "20", "source": "corrected"})
        self.assertEqual(json.loads(run(b, "resume"))["next"], "check B")
        linked = self.scratch / "linked"
        self.git("worktree", "add", "--detach", linked)
        linked_packet = subprocess.check_output([linked / "richy", "resume"], cwd=linked,
                                               env={**os.environ, "CODEX_THREAD_ID": a}, text=True)
        self.assertEqual(json.loads(linked_packet)["next"], "check A")
        self.assertEqual(json.loads(run(str(uuid4()), "resume"))["status"], "unbound")
        self.cli("state", "forget", "alpha", "size", "--source", "withdrawn")
        checkpoint(a, "A updated")
        event = json.dumps({"hook_event_name": "SessionStart", "source": "compact", "session_id": a})
        hook = json.loads((ROOT / ".claude/settings.json").read_text())["hooks"]["SessionStart"][0]
        self.assertRegex("compact", hook["matcher"])
        self.assertRegex("resume", hook["matcher"])
        replay = subprocess.check_output(["bash", "-c", hook["hooks"][0]["command"]], cwd=self.scratch,
                                         input=event.replace("compact", "resume"), text=True,
                                         env={"CLAUDE_PROJECT_DIR": str(self.repo), "CLAUDE_CODE_SESSION_ID": b})
        packet = json.loads(json.loads(replay)["hookSpecificOutput"]["additionalContext"].split("\n", 1)[1])
        self.assertEqual(packet["task"], "alpha")
        context = json.loads(run(b, "resume", "--hook", stdin=event))["hookSpecificOutput"]["additionalContext"]
        packet = json.loads(context.split("\n", 1)[1])
        self.assertEqual((packet["task"], packet["next"]), ("alpha", "check A updated"))
        self.assertEqual(packet["current_facts"]["size"], {"value": None, "source": "withdrawn"})
        checkpoint(a, "different task", "--task", "beta")
        self.assertEqual(json.loads(run(a, "resume"))["current_facts"]["size"]["value"], "30")

    def test_older_handoffs_work_and_tagged_handoffs_read_current_evidence(self):
        fields = ("--goal", "Test", "--done", "Checked", "--next", "Review", "--evidence", "test log")
        self.cli("checkpoint", *fields)
        self.assertNotIn("Task state", self.cli("status"))
        self.cli("checkpoint", *fields, "--task", "Demo-10")
        handoff = self.cli("status")
        self.assertIn("./richy state keys demo-10", handoff)
        self.cli("state", "set", "demo-10", "width", "20", "--source", "repeat run")
        self.assertEqual(self.cli("status"), handoff)
        self.assertEqual(json.loads(self.cli("state", "get", "demo-10", "width"))["value"], "20")
        self.cli("checkpoint", *fields, "--field", "width", rc=2)
        self.assertEqual(self.cli("status"), handoff)
        self.cli("checkpoint", *fields, "--task", "DEMO-10", "--field", "Width", "--field", "height")
        for key in ["width", "height"]:
            self.assertIn(f"./richy state get demo-10 {key}", self.cli("status"))
