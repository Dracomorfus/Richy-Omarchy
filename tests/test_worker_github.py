"""Exercise GitHub publishing without network access or real issues."""
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_tools"))
import connections
import worker_github as github

REPO = "demo/Richy"
ISSUE = {"number": 7, "repository_url": "https://api.github.com/repos/demo/Richy"}
BODY = "## Richy worker claims\n<!-- richy-worker-claims -->\n\nIssue GH-7\n\nRunning"


def comment(body=BODY, author=12):
    return {"id": 34, "user": {"id": author}, "body": body}


class GitHubReports(unittest.TestCase):
    def setUp(self):
        mocked = patch.object(github, "api")
        self.api = mocked.start()
        self.addCleanup(mocked.stop)

    def history(self, pages):
        self.api.reset_mock()
        self.api.side_effect = [{"id": 12}, ISSUE, pages, comment()]

    def test_creates_without_changing_another_authors_comment(self):
        self.history([[comment(author=99), comment("A note\n" + BODY)]])
        self.assertEqual(github.sync(REPO, "GH-7", BODY), 34)
        self.assertEqual(self.api.call_args, call("repos/demo/Richy/issues/7/comments", method="POST", body=BODY))

    def test_pagination_updates_once_then_no_op(self):
        self.history([[], [comment(BODY + " old")]])
        self.assertEqual(github.sync(REPO, "GH-7", BODY), 34)
        self.assertIn(call("repos/demo/Richy/issues/7/comments?per_page=100", pages=True),
                      self.api.call_args_list)
        self.assertEqual(self.api.call_args, call("repos/demo/Richy/issues/comments/34", method="PATCH", body=BODY))
        self.history([[comment(BODY.replace("\n", "\r\n"))]])
        self.assertEqual(github.sync(REPO, "GH-7", BODY), 34)
        self.assertEqual(self.api.call_count, 3)

    def test_rejects_pull_requests_redirects_and_misrouted_ids(self):
        for ticket in (ISSUE | {"pull_request": {}}, ISSUE | {"repository_url": "another"},
                       ISSUE | {"number": 8}):
            self.api.reset_mock()
            self.api.side_effect = [{"id": 12}, ticket]
            with self.assertRaises(ValueError):
                github.sync(REPO, "GH-7", BODY)
            self.assertEqual(self.api.call_count, 2)
        self.api.reset_mock()
        for wrong in ("DEMO-7", "7", "../7", "GH-0"):
            with self.assertRaises(ValueError):
                github.sync(REPO, wrong, BODY)
        self.api.assert_not_called()

    def test_incomplete_history_or_ambiguous_match_never_writes(self):
        for pages in ([], [None], [[{}]], [[comment()], [comment()]]):
            self.history(pages)
            with self.assertRaises(ValueError):
                github.sync(REPO, "GH-7", BODY)
            self.assertEqual(self.api.call_count, 3)

    def test_unconfirmed_comment_fails(self):
        self.api.side_effect = [{"id": 12}, ISSUE, [[]], comment("unexpected")]
        with self.assertRaises(RuntimeError):
            github.sync(REPO, "GH-7", BODY)

    def test_regression_report_does_not_replace_claims(self):
        settings = {"tracker": "github", "repository": REPO, "langfuse": True}
        summary = "## Richy regression\n<!-- richy-regression -->\n\nPassed"
        self.api.side_effect = [{"id": 12}, ISSUE, [[comment()]], comment(summary)]
        with patch.object(connections, "read", return_value=settings), \
                patch.object(connections, "github_origin", return_value=REPO):
            issue = connections.issue_id("#7")
            self.assertEqual(connections.publish(None, settings, issue, summary, regression=True), 34)
        self.assertEqual(self.api.call_args, call("repos/demo/Richy/issues/7/comments", method="POST", body=summary))


class GitHubCLI(unittest.TestCase):
    def test_gh_receives_only_json_on_stdin(self):
        with patch.object(github.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, '{"id":42}')
            self.assertEqual(github.api("repos/demo/Richy/issues/7/comments", method="POST", body=BODY), {"id": 42})
            cmd = run.call_args.args[0]
            self.assertEqual(cmd[:4], ["gh", "api", "--hostname", "github.com"])
            self.assertNotIn(BODY, cmd)
            self.assertEqual(json.loads(run.call_args.kwargs["input"]), {"body": BODY})
            github.api("user", pages=True)
            self.assertEqual(run.call_args.args[0][-2:], ["--paginate", "--slurp"])
            run.return_value = subprocess.CompletedProcess([], 1, "", "private CLI response")
            with self.assertRaises(RuntimeError) as error:
                github.api("user")
            self.assertNotIn("private", str(error.exception))
