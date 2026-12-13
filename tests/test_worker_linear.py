import sys
import unittest
from pathlib import Path
from unittest.mock import call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_tools"))
import worker_linear


BODY = "\n".join([worker_linear.HEADING, worker_linear.MARKER, "worker A is running"])


def comment(comment_id, author, body=BODY, parent=None):
    return {"id": comment_id, "author": {"id": author}, "body": body, "parentId": parent}


class LinearReportTest(unittest.TestCase):
    def setUp(self):
        session = patch.object(worker_linear, "LinearSession")
        self.linear = session.start().return_value.__enter__.return_value
        self.addCleanup(session.stop)

    def test_creates_even_if_a_different_author_has_report_or_our_report_is_a_reply(self):
        self.linear.call.side_effect = [
            {"id": "me"}, {"comments": [comment("x", "another"), comment("y", "me", parent="x")],
                          "hasNextPage": False}, {"id": "new"},
        ]
        self.assertEqual(worker_linear.sync("DEMO-42", BODY), "new")
        self.assertEqual(self.linear.call.call_args, call("save_comment", issueId="DEMO-42", body=BODY))

    def test_updates_existing_comment_found_on_another_page(self):
        self.linear.call.side_effect = [
            {"id": "me"}, {"comments": [], "hasNextPage": True, "cursor": "page-two"},
            {"comments": [comment("live", "me", BODY + "\nold result")]}, {"id": "live"},
        ]
        self.assertEqual(worker_linear.sync("DEMO-42", BODY), "live")
        self.assertIn(call("list_comments", issueId="DEMO-42", limit=100, cursor="page-two"),
                      self.linear.call.call_args_list)
        self.assertEqual(self.linear.call.call_args, call("save_comment", id="live", body=BODY))

    def test_no_write_when_linear_strips_marker_from_unchanged_report(self):
        self.linear.call.side_effect = [
            {"id": "me"}, {"comments": [comment("same", "me", worker_linear.report_text(BODY))]},
        ]
        self.assertEqual(worker_linear.sync("DEMO-42", BODY), "same")
        self.assertEqual(self.linear.call.call_count, 2)

    def test_does_not_post_after_incomplete_or_failed_listing(self):
        self.linear.call.side_effect = [{"id": "me"}, {"comments": [], "hasNextPage": True}]
        with self.assertRaisesRegex(RuntimeError, "incomplete"):
            worker_linear.sync("DEMO-42", BODY)
        self.assertEqual(self.linear.call.call_count, 2)
        self.linear.call.side_effect = [{"id": "me"}, RuntimeError("unavailable")]
        with self.assertRaisesRegex(RuntimeError, "unavailable"):
            worker_linear.sync("DEMO-42", BODY)

    def test_plain_comments_cannot_be_published_as_claims(self):
        with self.assertRaises(ValueError):
            worker_linear.sync("DEMO-42", "Unrelated")
        self.linear.call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
