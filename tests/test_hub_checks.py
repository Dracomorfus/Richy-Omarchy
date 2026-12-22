"""Hub checks only use synthetic conversations, local profiles and loopback fixtures."""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hub import cli
from hub.client import Project
from hub.files import Problem, atomic, read, scan
from hub.library import Library
from hub.store import Store
from test_hub import Local


class Checks(unittest.TestCase):
    target = "tool/hub"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.store = Store(self.base / "server")
        self.a, self.b = [self.pair(name) for name in ("a", "b")]
        atomic(self.a.root / "CONTEXT.md", b"draft")
        self.a.save(True)

    def pair(self, name):
        c = Local(self.base / name / "profile", self.store)
        self.store.admin("approve", c.pair("https://example.invalid", name)["pending"])
        p = Project(c, "demo", self.base / name / "work")
        p.accept()
        return p

    def test_incoming_case_collision_precedes_any_write(self):
        atomic(self.a.root / "Docs/one.md", b"shared")
        atomic(self.a.root / "Added.md", b"also shared")
        self.a.save(True)
        atomic(self.b.root / "docs/two.md", b"private draft")
        with self.assertRaises(Problem):
            self.b.pull()
        self.assertFalse((self.b.root / "Added.md").exists())
        self.assertEqual(self.b.state["rev"], 0)

    def test_control_input_cannot_enter_the_shared_log(self):
        self.a.acquire()
        lib = Library(self.a)
        key = lib.create("chat", "demo")
        for invalid in ("\x1b[A", "draft\x9bA", "   "):
            with self.assertRaises(Problem):
                lib.append(key, invalid, "hidden")
        self.assertEqual(lib.history(key), [])

    def test_block_append_on_mismatched_history(self):
        self.a.acquire()
        lib = Library(self.a)
        key = lib.create("chat", "example")
        lib.append(key, "first", "answer")
        file = self.a.root / lib.log_path(key)
        atomic(file, [])
        with self.assertRaises(Problem):
            lib.append(key, "second", "response")
        self.assertEqual(read(file), [])
    def test_record_checks_reject_bad_inputs(self):
        from hub import checks
        bad = {
            "connection": {"route": False},
            "navigation": {"focus": "menu"},
            "handoff": {"pending": True},
            "chats": {"unique": 1},
            "paths": {"paths": ["Docs/a.md", "docs/B.md"]},
            "privacy": {"fields": ["topic", "raw_text"]},
        }
        for name, sample in checks.EXAMPLES.items():
            with self.subTest(name=name):
                self.assertIsNone(checks.issue(name, sample))
                self.assertTrue(checks.issue(name, {**sample, **bad[name]}))
                self.assertTrue(checks.issue(name, {**sample, "unreviewed": "sensitive"}))
                self.assertTrue(checks.issue(name, {}))
                self.assertTrue(checks.inspect_input(name, io.BytesIO(b"not-json")))
                self.assertTrue(checks.inspect_input(name, io.BytesIO(b"x" * 65537)))
                self.assertTrue(checks.inspect_input(name, io.BytesIO(b'{"x":1,"x":2}')))
        for path in ("C:/local", "a/../b", "/abs", "a\\b", "NUL.txt", "a. ", "a//b"):
            self.assertTrue(checks.issue("paths", {"paths": [path]}))
        self.assertTrue(checks.issue("navigation", dict(checks.EXAMPLES["navigation"], action="move")))
        self.assertTrue(checks.issue("handoff", dict(checks.EXAMPLES["handoff"], local_rev=True)))
        self.assertTrue(checks.issue("chats", {"indexed": True, "unique": 1, "saved": 1}))

    def test_kit_runs_offline_and_will_not_replace_user_files(self):
        import subprocess
        from hub import checks, diagnostics
        for name in checks.EXAMPLES:
            folder = self.base / name
            diagnostics.kit(name, folder)
            example = (folder / "Examples/input.json").read_bytes()
            runner = [sys.executable, "-IBS", str(folder / "Tools/check.py")]
            self.assertEqual(subprocess.check_output(runner, input=example).strip(), b"OK")
            result = subprocess.run(runner, input=b'{"raw":"hidden-marker"}', capture_output=True)
            self.assertEqual(result.returncode, 1)
            self.assertNotIn(b"hidden-marker", result.stdout + result.stderr)
            template = folder / "Template.md"
            self.assertIn("- [ ]", template.read_text())
            atomic(template, b"saved edit")
            with self.assertRaises(Problem):
                diagnostics.kit(name, folder)
            self.assertEqual(template.read_bytes(), b"saved edit")

    def test_handoff_compares_manifests_without_claiming_or_settling(self):
        from hub.diagnostics import handoff
        self.b.pull()
        head = self.b.rpc("head")
        self.assertTrue(handoff(self.a)["ready"])
        self.assertEqual(self.b.rpc("head"), head)
        self.a.acquire()
        with self.assertRaises(Problem):
            handoff(self.b)
        atomic(self.a.root / "note.md", b"test")
        self.a.save(True)
        with self.assertRaises(Problem):
            handoff(self.b)
        self.b.pull()
        with patch.object(self.b, "rpc", side_effect=AssertionError("unexpected call")):
            self.b.state["pending"] = {"example": 1}
            with self.assertRaises(Problem):
                handoff(self.b)
            self.b.state.pop("pending")
        self.assertTrue(handoff(self.b)["ready"])
        atomic(self.b.root / "local.md", b"draft")
        with self.assertRaises(Problem):
            handoff(self.b)
        self.assertFalse(self.b.rpc("head")["writer"])

    def test_audit_rejects_duplicate_and_unindexed_histories(self):
        from hub.diagnostics import audit
        self.a.acquire()
        book = Library(self.a)
        key = book.create("chat", "example")
        book.append(key, "test", "reply")
        self.assertEqual(audit(self.a, scan(self.a.root)[0])["saved"], 1)
        path = self.a.root / book.log_path(key)
        files = scan(self.a.root)[0]
        with self.assertRaises(Problem):
            audit(self.a, {**files, "State/Hub/Chat-extra.json": b"[]"})
        atomic(path, read(path) * 2)
        book.persist({key: dict(book.items[key], turns=2)})
        with self.assertRaisesRegex(Problem, "duplicate"):
            audit(self.a, scan(self.a.root)[0])

    def test_export_needs_review_and_only_prints_aggregates(self):
        from hub import checks, diagnostics
        self.a.acquire()
        book = Library(self.a)
        key = book.create("chat", "private title")
        book.append(key, "sensitive prompt", "sensitive response")
        with patch.object(diagnostics, "Client", return_value=self.a.client), \
                patch.object(diagnostics, "workspace", return_value=self.a.root.parent), \
                patch("hub.client.workspace", return_value=self.a.root.parent):
            with self.assertRaises(Problem):
                cli.run(cli.parser().parse_args(["audit", "demo", "--export"]))
            row = cli.run(cli.parser().parse_args(["audit", "demo", "--export", "--confirm"]))
            self.assertEqual(set(row), {"topic", "date", "count"})
            self.assertEqual(row["count"], 1)
            self.assertNotIn("sensitive", str(row))
            self.assertNotIn("private title", str(row))
        for fields in (["date", "date"], ["text"], [None], [], [{}]):
            self.assertTrue(checks.issue("privacy", dict(fields=fields, reviewed=True)))
        with self.assertRaises(Problem):
            diagnostics.aggregate(1, False)

    def test_doctor_distinguishes_network_and_service_without_disclosure(self):
        from hub import diagnostics
        import socket
        client = self.a.client
        address = [(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("127.0.0.1", 443))]
        with patch.object(socket, "getaddrinfo", return_value=address) as lookup, \
                patch.object(socket, "socket") as route, patch.object(socket, "create_connection") as tcp:
            summary = diagnostics.doctor(client)
            self.assertTrue(summary["authenticated"])
            self.assertNotIn(client.config["url"], str(summary))
            with patch.object(client, "call", side_effect=Problem("sensitive-marker")):
                with self.assertRaisesRegex(Problem, "HTTPS"):
                    diagnostics.doctor(client)
            tcp.side_effect = OSError
            with self.assertRaisesRegex(Problem, "port"):
                diagnostics.doctor(client)
            route.side_effect = OSError
            with self.assertRaisesRegex(Problem, "route"):
                diagnostics.doctor(client)
            lookup.side_effect = OSError
            with self.assertRaisesRegex(Problem, "DNS"):
                diagnostics.doctor(client)
