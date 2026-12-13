"""Replay the improvement CLI with private run receipts and a local GitHub test double."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "_tools"))
import improve

FAKE_GH = '''#!/usr/bin/python3
import json, pathlib, sys
method, path = sys.argv[5:7]
assert sys.argv[1:5] == ["api", "--hostname", "github.com", "--method"]
data = json.load(sys.stdin) if "--input" in sys.argv else {}
cache = pathlib.Path("github.json")
state = json.loads(cache.read_text()) if cache.exists() else {"tickets": [], "comments": [], "writes": 0}
url = "https://api.github.com/repos/demo/Richy"
if path == "repos/demo/Richy":
    result = dict(full_name="demo/Richy", private=True, has_issues=True, archived=False)
elif path == "user":
    result = {"id": 42}
elif path.endswith("/issues?state=open&per_page=100"):
    result = [state["tickets"]]
elif path.endswith("/issues") and method == "POST":
    result = dict(data, number=len(state["tickets"])+1, id=1234, repository_url=url, state="open")
    state["tickets"].append(result)
elif path.endswith("/issues/1"):
    result = state["tickets"][0]
elif path.endswith("/issues/1/comments?per_page=100"):
    result = [state["comments"]]
elif (path.endswith("/issues/1/comments") and method=="POST") or (
        path.endswith("/issues/comments/201") and method=="PATCH"):
    result = dict(data, id=201, user={"id":42})
    state["comments"] = [result]
else:
    sys.exit(1)
state["writes"] += int(method != "GET")
cache.write_text(json.dumps(state))
print(json.dumps(result))
'''


class Improvements(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.folder = self.repo / ".richy-runtime/regression"
        self.settings = self.repo / ".git/richy-settings.json"
        self.external = self.repo / "github.json"
        self.clock = datetime.now(UTC) - timedelta(days=1)
        self.env = {"PATH": f"{self.repo}:/usr/bin:/bin", "HOME": str(self.repo), "GIT_CONFIG_NOSYSTEM": "1"}
        (self.repo / "_tools").mkdir()
        shutil.copy2(ROOT / "richy", self.repo)
        for module in ("improve", "connections", "worker_github", "project_board"):
            shutil.copy2(ROOT / "_tools" / (module + ".py"), self.repo / "_tools")
        (self.repo / "gh").write_text(FAKE_GH)
        (self.repo / "gh").chmod(0o700)
        for args in [["init", "-qb", "main"], ["remote", "add", "origin", "https://github.com/demo/Richy.git"]]:
            subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True)
        self.settings.write_text(json.dumps({"tracker": "github", "repository": "demo/Richy", "langfuse": False}))

    def receipt(self, status, rev="b", second=None, *, mode="replay", issue=None, verified=False):
        self.clock += timedelta(minutes=1)
        run = str(uuid4())
        path = self.folder / run
        path.mkdir(parents=True)
        cases = [{"name": "test.sample", "status": status, "mode": mode}]
        if second:
            cases.append({"name": "test.other", "status": second, "mode": mode})
        failed = {c["name"]: c["status"] for c in cases if c["status"] != "pass"}
        report = {"run": run, "started": self.clock.isoformat(), "revision": rev * 16, "passed": not failed,
                  "targets": {"tool/replay": {"cases": cases, "revision": rev * 16}}, "failures": failed,
                  "trace": {"verified": verified, "url": "https://example.org/project/demo/traces/verified"}}
        if issue:
            report["issue"] = {"scope": "demo/Richy", "id": issue}
        (path / "report.json").write_text(json.dumps(report))
        (path / "check.md").write_text("fail: see report.json for failed cases or delivery errors\n" if failed else "pass\n")
        return path

    def cli(self, *args, ok=True):
        result = subprocess.run(["./richy", "improve", *args], cwd=self.repo, env=self.env,
                                capture_output=True, text=True, check=False, timeout=12)
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        return json.loads(result.stdout) if ok else result.stderr

    def test_confirmation_requires_pass_and_consecutive_same_revision(self):
        self.receipt("fail")
        self.receipt("fail")
        self.assertFalse(self.cli("--file")["ranked"][0]["confirmed"])
        self.receipt("pass")
        self.receipt("fail")
        self.assertFalse(self.cli("--file")["ranked"][0]["confirmed"])
        self.receipt("fail", rev="c")
        self.assertFalse(self.cli("--file")["ranked"][0]["confirmed"])
        self.receipt("blocked", rev="c")
        self.receipt("fail", rev="c")
        self.assertFalse(self.cli("--file")["ranked"][0]["confirmed"])
        self.assertFalse(self.external.exists())

    def test_confirmed_failure_file_retry_and_recovery(self):
        self.receipt("pass", rev="a")
        self.receipt("fail")
        self.receipt("fail", verified=True)
        self.assertTrue(self.cli()["ranked"][0]["confirmed"])
        self.assertFalse(self.external.exists())
        self.assertTrue(self.cli("--file")["ranked"][0]["created"])
        self.assertFalse(self.cli("--file")["ranked"][0]["created"])
        state = json.loads(self.external.read_text())
        self.assertEqual((len(state["tickets"]), state["writes"]), (1, 2))
        self.assertIn("Verified Langfuse trace", state["comments"][0]["body"])
        self.assertNotIn(str(self.repo), self.external.read_text())
        self.receipt("pass", rev="c", issue="GH-1")
        summary = self.cli("--issue", "1")
        self.assertEqual(len(summary["runs"]), 4)
        self.assertEqual([r["tracked_cases"]["test.sample"] for r in summary["runs"]],
                         ["pass", "fail", "fail", "pass"])
        self.assertEqual(summary["since_previous"]["recovered"], 1)
        self.assertIsNone(summary["runs"][0]["trace"])
        self.assertTrue(summary["runs"][2]["trace"])
        self.assertEqual(self.cli("--file")["ranked"], [])

    def test_frequency_and_severity_are_visible(self):
        self.receipt("pass", second="pass")
        self.receipt("fail", second="pass")
        self.receipt("fail", second="fail")
        self.receipt("fail", second="fail")
        ranked = self.cli()["ranked"]
        self.assertEqual([(r["priority"], r["failures"]) for r in ranked], [("P1", 3), ("P2", 2)])
        ranked = self.cli("--severity", "test.other=critical")["ranked"]
        self.assertEqual((ranked[0]["case"], ranked[0]["priority"]), ("test.other", "P0"))
        self.cli("--file", "--severity", "nonexistent=high", ok=False)
        self.assertFalse(self.external.exists())

    def test_live_failure_cannot_file_a_replay_issue(self):
        self.receipt("pass", mode="live")
        self.receipt("fail", mode="live")
        self.receipt("fail", mode="live")
        self.assertFalse(self.cli("--file")["ranked"][0]["confirmed"])
        self.assertFalse(self.external.exists())

    def test_target_revision_must_match_even_when_runner_is_unchanged(self):
        self.receipt("pass")
        self.receipt("fail")
        path = self.receipt("fail") / "report.json"
        data = json.loads(path.read_text())
        data["targets"]["tool/replay"]["revision"] = "e" * 16
        path.write_text(json.dumps(data))
        self.assertFalse(self.cli("--file")["ranked"][0]["confirmed"])
        self.assertFalse(self.external.exists())

    def test_incomplete_and_contradictory_receipts_break_confirmation(self):
        self.receipt("pass")
        self.receipt("fail")
        latest = self.receipt("fail")
        (latest / "check.md").write_text("fail: incomplete run\n")
        self.assertIn("incomplete", self.cli("--file", ok=False))
        (latest / "check.md").write_text("pass\n")
        self.assertEqual(self.cli()["incomplete"], 1)
        self.assertFalse(self.external.exists())

    def test_missing_case_does_not_count_as_recovery(self):
        self.receipt("fail", second="fail", issue="GH-3")
        self.receipt("pass", issue="GH-3")
        self.assertEqual(self.cli("--issue", "#3")["change"],
                         {"compared": 1, "missing": 1, "recovered": 1, "regressed": 0, "added": 0})
        self.assertEqual(self.cli("--issue", "4")["runs"], [])

    def test_unconfigured_tracker_stays_offline(self):
        self.settings.unlink()
        self.assertEqual(self.cli()["ranked"], [])
        self.assertIn("Select GitHub", self.cli("--file", ok=False))
        self.assertFalse(self.external.exists())

    def test_rejects_stale_run_and_changed_origin(self):
        stale = self.receipt("pass")
        self.receipt("fail")
        self.receipt("fail")
        with self.assertRaisesRegex(ValueError, "newer"):
            improve.analyze(self.repo, apply=True, run=stale.name)
        subprocess.run(["git", "remote", "set-url", "origin", "https://github.com/other/demo"],
                       cwd=self.repo, env=self.env, check=True)
        self.assertIn("origin changed", self.cli("--file", ok=False))
        self.assertFalse(self.external.exists())

    def test_runner_automates_filing_and_reports_recovery_for_linked_issue(self):
        # Substitute a one-case plan to avoid recursively running the full suite.
        directory = self.repo / "tests/evals"
        directory.mkdir(parents=True)
        (directory.parent / "__init__.py").touch()
        shutil.copy2(ROOT / "tests/evals/navigation.py", directory)
        shutil.copy2(ROOT / "tests/evals/regress.py", directory / "runner.py")
        (directory / "regress.py").write_text("""import unittest
import runner
class Sample(unittest.TestCase):
    def id(self):
        return 'test.sample'
    def runTest(self):
        self.assertFalse((runner.ROOT / 'failure').exists())
runner.plan = lambda: {'tool/sample': [Sample()]}
runner.inventory = lambda: {'tool/sample'}
runner.digest = lambda files: 'b' * 16
raise SystemExit(runner.main())
""")
        def run(*args, code=0):
            proc = subprocess.run(["./richy", "regress", *args], cwd=self.repo, env=self.env,
                                  text=True, capture_output=True, check=False, timeout=12)
            self.assertEqual(proc.returncode, code, proc.stderr)
            return json.loads(proc.stdout)
        settings = json.loads(self.settings.read_text())
        self.settings.write_text(json.dumps(settings | {"auto_file": True}))
        run("--offline")
        flag = self.repo / "failure"
        flag.touch()
        run("--offline", code=1)
        run("--offline", code=1)
        self.assertFalse(self.external.exists())
        self.assertEqual(run(code=1)["filing"]["ranked"][0]["issue"], "GH-1")
        self.assertFalse(run("--file-regressions", code=1)["filing"]["ranked"][0]["created"])
        flag.unlink()
        self.assertEqual(run("--issue", "1")["issue"]["comment"], 201)
        self.assertEqual(self.cli("--issue", "1")["since_previous"]["recovered"], 1)
        self.assertIn("1 recovered", json.loads(self.external.read_text())["comments"][0]["body"])
