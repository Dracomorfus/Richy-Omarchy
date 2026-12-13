"""Exercise status transitions and verify issue identity before board writes."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_tools"))
import project_board as board
import workers

CONFIG = {"tracker": "github", "repository": "demo/Richy", "project": 7, "langfuse": False}
OPTIONS = {"Todo": "a", "In Progress": "b", "Done": "c"}


def project():
    return {"id": "board", "number": 7, "url": "https://github.com/users/demo/projects/7",
            "closed": False, "public": False, "viewerCanUpdate": True,
            "field": {"id": "status", "options": [{"name": k, "id": v} for k, v in OPTIONS.items()]}}


class Board(unittest.TestCase):
    def setUp(self):
        for name, value in [("github_origin", "demo/Richy"), ("read", CONFIG)]:
            mock = patch.object(board.connections, name, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)
        self.current = None
        self.archived = False
        self.proj = project()
        self.closed = False
        self.writes = []
        self.acknowledge = True
        api = patch.object(board, "graphql", side_effect=self.answer)
        api.start()
        self.addCleanup(api.stop)

    def answer(self, query, **args):
        repo = {"nameWithOwner": "demo/Richy", "isPrivate": True, "hasIssuesEnabled": True}
        if query == board.PROJECT:
            return {"repository": repo | {"projectsV2": {"nodes": [self.proj]}}}
        if query == board.ITEM:
            items = [] if self.current is None else [{
                "id": "item", "project": {"id": "board"}, "isArchived": self.archived,
                "fieldValueByName": {"name": self.current} if self.current else None}]
            ticket = {"id": "ticket", "number": 12, "state": "CLOSED" if self.closed else "OPEN",
                      "projectItems": {"nodes": items, "pageInfo": {"hasNextPage": False}}}
            return {"repository": repo | {"issue": ticket}}
        self.writes.append(args)
        if query == board.ADD:
            self.current = ""
            return {"addProjectV2ItemById": {"item": {"id": "item"}}}
        self.assertEqual(query, board.SET)
        if self.acknowledge:
            self.current = next(name for name, value in OPTIONS.items() if value == args["option"])
        return {"updateProjectV2ItemFieldValue": {"projectV2Item": {"id": "item"}}}

    def test_create_update_retry_and_regression_do_not_reset_progress(self):
        self.assertEqual(board.sync(None, CONFIG, "GH-12")["status"], "Todo")
        self.assertEqual(self.writes[0], {"project": "board", "issue": "ticket"})
        self.assertEqual(self.writes[1]["option"], "a")
        for status in ["In Progress", "In Progress", None]:
            self.assertEqual(board.sync(None, CONFIG, "GH-12", status)["status"], "In Progress")
        self.assertEqual(len(self.writes), 3)
        self.assertEqual(board.sync(None, CONFIG, "GH-12", "Done")["status"], "Done")
        self.assertEqual(self.writes[-1], {"project": "board", "item": "item", "field": "status", "option": "c"})

    def test_rejects_wrong_owner_public_board_and_bad_options(self):
        for change in ({"url": "https://github.com/users/other/projects/7"}, {"public": True},
                       {"closed": True}, {"viewerCanUpdate": False}, {"field": None}):
            self.proj = project() | change
            with self.assertRaises(ValueError):
                board.sync(None, CONFIG, "GH-12")
        self.assertFalse(self.writes)

    def test_no_move_of_closed_or_archived_issue(self):
        self.current = "Todo"
        self.archived = True
        with self.assertRaises(ValueError):
            board.sync(None, CONFIG, "GH-12", "In Progress")
        self.archived, self.closed = False, True
        with self.assertRaises(ValueError):
            board.sync(None, CONFIG, "GH-12", "In Progress")
        self.assertFalse(self.writes)

    def test_no_false_success_when_status_did_not_change(self):
        self.current = "Todo"
        self.acknowledge = False
        with self.assertRaisesRegex(ValueError, "confirm"):
            board.sync(None, CONFIG, "GH-12", "In Progress")

    def test_only_fully_integrated_claims_can_complete_an_issue(self):
        done = {"state": "integrated", "result": "a" * 40}
        self.assertEqual(board.status_for([done, done]), "Done")
        self.assertIsNone(board.status_for([]))
        for state in ("claimed", "released", "integrated"):
            self.assertEqual(board.status_for([done, {"state": state}]), "Todo")
        for state in ("running", "review", "interrupted"):
            self.assertEqual(board.status_for([done, {"state": state}]), "In Progress")

    def test_workload_counts_reserved_slots_without_fabricating_capacity(self):
        jobs = {i: {"id": str(i), "issue": "GH-12", "worker": "alpha", "state": state,
                    "paths": ["a"], "updated": "sample"}
                for i, state in enumerate(("running", "interrupted", "review", "claimed", "integrated", "released"))}
        self.assertIsNone(workers.capacity(jobs, None)["available"])
        result = workers.capacity(jobs, 3)
        self.assertEqual((result["held"], result["over_capacity"], result["available"]), (4, 1, 0))
        self.assertEqual(len(result["workers"]["alpha"]), 4)
        jobs[0]["state"] = "unknown"
        with self.assertRaises(ValueError):
            workers.capacity(jobs, 3)

    def test_coordinator_uses_all_claims_for_only_the_target_issue(self):
        registry = Mock()
        first = {"issue": "GH-12", "id": "1", "worker": "worker", "paths": ["a"], "state": "claimed", "branch": "one"}
        other = dict(first, issue="GH-33", id="2", state="running")
        registry.list.return_value = {"1": first, "2": other}
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(workers, "local_registry", return_value=Path(directory)), \
                patch.object(workers.connections, "publish", return_value=33):
            for state, expected in [("claimed", "Todo"), ("running", "In Progress"),
                                    ("review", "In Progress"), ("integrated", "Done")]:
                first["state"] = state
                first["result"] = "b" * 40
                self.assertEqual(workers.sync_current(None, registry, "GH-12"), 33)
                self.assertEqual(self.current, expected)
