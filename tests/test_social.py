"""Regression cases for public reads. No live traffic or desktop input."""
import argparse
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _tools.marketplace import social, browser


def parse(site, *argv):
    with redirect_stderr(StringIO()):
        return social.arguments(argparse.ArgumentParser(), site, list(argv))


class Reddit(unittest.TestCase):
    def test_feed_selection(self):
        action, args, _, _ = parse("reddit", "feed", "r/python", "--sort", "top", "--time", "week")
        self.assertEqual(args, {"sub": "python", "sort": "top", "t": "week"})
        row = {"title": "Python news", "subreddit": "r/Python", "permalink": "/r/Python/comments/123/news/"}
        result = {"ok": True, "data": [row]}
        status, posts = social.grade("reddit", action, args, result)
        self.assertEqual(status, "pass")
        self.assertEqual(posts[0]["url"], "https://www.reddit.com" + row["permalink"])
        row["subreddit"] = "rust"
        self.assertEqual(social.grade("reddit", action, args, result)[0], "wrong_subreddit")
        row["permalink"] = "https://example.org/r/python/comments/1/a"
        self.assertEqual(social.grade("reddit", action, args, result)[0], "unexpected_link")

    def test_validation(self):
        for argv in [("feed", "../not-a-sub"), ("search", "x", "--sort", "new"),
                     ("feed", "test", "--time", "week"), ("search", "")]:
            with self.assertRaises(SystemExit):
                parse("reddit", *argv)

    def test_challenge_is_not_a_success(self):
        for result in ({"ok": False, "class": "blocked"}, {"ok": True, "wall": "captcha"}):
            self.assertEqual(social.grade("reddit", "search", {}, result), ("blocked", []))
        self.assertEqual(social.grade("reddit", "search", {}, {"ok": True, "data": []})[0], "unverified_empty")

    def test_profile_is_exclusive(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(browser, "REDDIT", Path(folder)):
            with browser.reddit_access():
                with self.assertRaisesRegex(browser.Unavailable, "reddit_profile_busy"), browser.reddit_access():
                    self.fail()
            (Path(folder) / "SingletonLock").symlink_to("chrome-1234")
            with patch.object(browser, "prepare") as launch:
                result, _ = social.invoke(dict(browse=True, url="https://www.reddit.com/search/"), folder, True)
                self.assertEqual(result.get("reason"), "close_reddit_window_first")
                launch.assert_not_called()

    def test_verify_has_no_debugging_and_allows_manual_focus(self):
        window = {"pid": 42, "mapped": True, "class": browser.VERIFY_CLASS, "workspace": {"id": 3}}
        with tempfile.TemporaryDirectory() as folder, patch.object(browser, "REDDIT", Path(folder)), \
                patch.object(browser, "prepare", return_value="first"), \
                patch.object(browser, "safe_desktop", return_value="first"), \
                patch.object(browser, "hypr", return_value=[window]) as hypr, \
                patch.object(browser.os, "readlink", return_value="chrome-42"), patch.object(browser.time, "sleep"):
            self.assertEqual(browser.verify_reddit()["status"], "awaiting_verification")
            launch = hypr.call_args_list[0].args[1]
            for flag in ("--user-data-dir=" + folder, "no_initial_focus=true", "3 silent", "www.reddit.com"):
                self.assertIn(flag, launch)
            self.assertNotIn("remote-debugging", launch)
            self.assertNotIn("no_focus=true", launch)

    def test_only_direct_reddit_reads_use_private_profile(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(browser, "REDDIT", Path(folder)), \
                patch.object(browser, "chrome") as isolated, patch.object(browser, "reddit_reader") as dedicated, \
                patch.object(social.subprocess, "run") as node:
            node.return_value.returncode = 0
            node.return_value.stdout = '{"ok":true}'
            data = dict(browse=True, url="https://www.reddit.com/search/")
            result, _ = social.invoke(data, folder, True)
            dedicated.assert_called_once()
            self.assertEqual(result.get("reason"), "missing_placement_evidence")
            social.invoke(data | {"browse":False, "learn":True}, folder, True)
            social.invoke(data | {"url":"https://www.instagram.com/nasa/"}, folder, True)
            dedicated.assert_called_once()
            self.assertEqual(isolated.call_count, 2)


class Instagram(unittest.TestCase):
    def test_private_wrong_and_public(self):
        action, args, _, _ = parse("instagram", "profile", "@NASA")
        self.assertEqual(args["username"], "nasa")
        for handle, private, verdict in [("other", False, "wrong_profile"), ("nasa", True, "private_or_unverified"),
                                         ("nasa", False, "pass")]:
            payload = {"ok": True, "data": {"username": handle, "is_private": private, "profile_pic_url": "signed"}}
            status, cards = social.grade("instagram", action, args, payload)
            self.assertEqual(status, verdict)
            self.assertNotIn("signed", str(cards))

    def test_posts_and_broken_tables(self):
        data = {"columns": ["node.code", "node.caption.text"], "rows": [["xyz_123", "hello"]]}
        status, posts = social.grade("instagram", "posts", {}, {"ok": True, "data": data})
        self.assertEqual(status, "pass")
        self.assertEqual(posts[0]["url"], "https://www.instagram.com/p/xyz_123/")
        self.assertIsNone(social.records(data | {"rows": [["short"]]}))
        for handle in ("../", "a..b", "photos?token=bad", "https://instagram.com/nasa/"):
            with self.assertRaises(SystemExit):
                parse("instagram", "profile", handle)


class Browser(unittest.TestCase):
    def test_visible_workspace_does_not_launch(self):
        with patch.object(browser, "hypr", side_effect=[{"locked": False}, [{"activeWorkspace": {"id": 3}}]]):
            with self.assertRaisesRegex(browser.Unavailable, "workspace_3_visible"):
                browser.safe_desktop()
        self.assertIn('workspace="3 silent"', browser.RULES)
        self.assertIn("no_focus=true", browser.RULES)
        self.assertIn("no_initial_focus=true", browser.RULES)
        self.assertIn("focus_on_activate=false", browser.RULES)

    def test_locked_gate(self):
        with patch.object(browser, "hypr", return_value={"locked": True}):
            with self.assertRaisesRegex(browser.Unavailable, "desktop_locked"):
                browser.safe_desktop()

    def test_transient_cleanup_error(self):
        remove = browser.shutil.rmtree
        calls = []
        def delayed(path):
            calls.append(path)
            if len(calls) == 1:
                raise OSError("late cache write")
            remove(path)
        with patch.object(browser.shutil, "rmtree", side_effect=delayed), patch.object(browser.time,"sleep"):
            with browser.temporary_profile() as folder:
                self.assertTrue(Path(folder).is_dir())
        self.assertFalse(Path(folder).exists())
        self.assertEqual(len(calls), 2)

    def test_fixed_target_and_failed_refresh(self):
        recipe, _, url = social.operation("marketplace", "search", {"query": "desk&city=other"})
        self.assertEqual(url, "https://www.facebook.com/marketplace/chicago/search/?query=desk%26city%3Dother")
        with tempfile.TemporaryDirectory() as folder, patch.object(social, "CACHE", Path(folder)), \
                patch.object(social, "invoke", return_value=({"ok": False, "class":"learning_failed"}, {})):
            with patch.object(Path, "is_file", return_value=True):
                self.assertEqual(social.read("marketplace", "search", recipe["args"], refresh=True)["status"], "learning_failed")
            self.assertEqual(list(Path(folder).iterdir()), [])
