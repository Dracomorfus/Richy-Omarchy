"""The evaluation layer must reject false passes, missing checks and stale evidence."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.evals import regress, publish


def report(result):
    return {"targets": {"skill/example": {"cases": [{"status": v, "name": k} for k, v in result.items()]}}}


class RegressionTests(unittest.TestCase):
    def test_issue_summary_shares_only_counts_and_verified_link(self):
        data = report({"private-fixture-name": "pass"})
        data.update(passed=True, failures={}, run="demo", revision="rev",
                    trace={"url": "https://example.org/trace/123", "verified": False})
        text = regress.issue_summary(data)
        self.assertNotIn("private-fixture", text)
        self.assertNotIn("https://", text)
        self.assertIn("unverified", text)
        data["trace"]["verified"] = True
        self.assertIn("https://example.org/trace/123", regress.issue_summary(data))
        data["trace"]["url"] += ")\n@other"
        with self.assertRaises(ValueError):
            regress.issue_summary(data)

    def test_issue_requires_opt_in_and_matching_tracker(self):
        for tracker, flags in [("none", []), ("github", ["--offline"]), ("linear", [])]:
            settings = {"tracker": tracker, "langfuse": False}
            with patch.object(sys, "argv", ["regress", "--issue", "7", *flags]), \
                    patch.object(sys, "stderr"), patch.object(regress.connections, "read", return_value=settings), \
                    patch.object(regress.connections, "publish") as post, self.assertRaises((SystemExit, ValueError)):
                regress.main()
            post.assert_not_called()

    def test_usage_keeps_only_measured_fields(self):
        sample = {"model": "sample-test", "usage_details": {"input": 20, "output": 4},
                  "request": "private input", "response": "private result"}
        usage = regress.generation_usage(sample)
        self.assertEqual(set(usage), {"model", "usage_details"})
        self.assertNotIn("private", json.dumps(usage))
        self.assertEqual(regress.generation_usage(sample | {"cost_usd": .01})["cost_details"], {"total": .01})
        with self.assertRaises(ValueError):
            regress.generation_usage(sample | {"cost_usd": -1})
        with self.assertRaises(ValueError):
            regress.generation_usage(sample | {"usage_details": {"input": 20}})

    def test_offline_excludes_live_actions(self):
        for flag in ("--windows-focus", "--marketplace", "--prepare-windows", "--social", "--show"):
            with patch.object(sys, "argv", ["regress", "--offline", flag]), patch.object(sys, "stderr"), \
                    patch.object(regress, "publish") as publisher, self.assertRaises(SystemExit) as error:
                regress.main()
            self.assertEqual(error.exception.code, 2)
            publisher.assert_not_called()

    def test_inventory_fails_closed(self):
        cases = {"skill/new": [], "tool/old": [1], "tool/ok": [2]}
        self.assertEqual(regress.coverage({"skill/new", "tool/ok", "tool/new"}, cases),
                         ["skill/new", "tool/new", "tool/old"])

    def test_comparison(self):
        before = report({"a": "pass", "b": "fail", "c": "pass"})
        after = report({"a": "blocked", "b": "pass"})
        self.assertEqual(regress.compare(before, after),
                         {"missing": ["c"], "regressed": ["a"], "recovered": ["b"]})

    def test_skipped_and_failing_cases(self):
        def skip():
            raise unittest.SkipTest("no evidence")
        def fail():
            self.fail("fixture content must stay local")
        for fn, status in ((skip, "skipped"), (fail, "fail")):
            row = regress.check(unittest.FunctionTestCase(fn))
            self.assertEqual(row["status"], status)
            self.assertNotIn("fixture content", json.dumps(row))

    def test_readback_checks_hierarchy_and_scores(self):
        client = SimpleNamespace(get_trace_url=lambda trace_id: "link")
        spans, scores = {"child": ("root", "operation", {"n": 5})}, {("child", "pass"): 1}
        with patch.object(publish, "observe", return_value=("trace", spans, scores)), \
                patch.object(publish.time, "sleep"), patch.object(publish, "readback") as read:
            for state in [({}, scores), ({"child": (None, "operation", {"n": 5})}, scores),
                          (spans, {("child", "pass"): 0})]:
                read.return_value = state
                self.assertFalse(publish.deliver(client, {})["verified"])
            read.side_effect = [({}, {}), (spans, scores)]
            self.assertTrue(publish.deliver(client, {})["verified"])

    def test_failed_live_evidence(self):
        with patch.object(regress.subprocess, "run") as call:
            for reply in ({"status": "pass", "listings": [], "attempts": []},
                          {"status": "blocked"}):
                call.return_value = SimpleNamespace(stdout=json.dumps(reply), returncode=0)
                self.assertNotEqual(regress.live_marketplace()["status"], "pass")

    def test_browser_checks_require_focus_workspace_and_query(self):
        reply = dict(status="pass", route="browser", posts=[{"title": "sample"}],
                     source="https://www.reddit.com/search/?q=linux%20kernel",
                     attempts=[dict(name="browser_read", status="pass", ms=2)],
                     desktop=dict(workspace=3, focus_unchanged=True))
        with patch.object(regress.subprocess, "run") as call:
            for change in ({}, {"desktop": {}}, {"desktop": dict(workspace=2, focus_unchanged=True)},
                           {"desktop": dict(workspace=3, focus_unchanged=False)},
                           {"source": "https://www.reddit.com/search/?q=other"}, {"attempts": []}):
                call.return_value = SimpleNamespace(stdout=json.dumps(reply | change), returncode=0)
                result = regress.live_social(["reddit", "search", "linux kernel"])
                self.assertEqual(result["status"], "mismatch" if change else "pass")
                self.assertNotIn("sample", json.dumps(result))
