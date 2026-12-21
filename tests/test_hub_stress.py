"""Local Hub integration tests. All identities and projects live in a temporary directory."""

from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hub import picker
from hub.client import Client, Project
from hub.files import Problem, atomic, read
from hub.server import Bounded, Handler
from hub.store import Store


class Network(unittest.TestCase):
    target = "tool/hub"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root / "server")
        self.server = Bounded(("127.0.0.1", 0), Handler)
        self.server.mode = "hub"
        self.server.dispatch = self.store.request
        self.url = "http://127.0.0.1:" + str(self.server.server_port)
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join, 3)
        self.addCleanup(self.server.shutdown)

    def device(self, name):
        client = Client(self.root / name)
        pending = client.pair(self.url, name)["pending"]
        self.store.admin("approve", pending)
        return client

    def test_real_cli_onboarding_and_handoff(self):
        def run(name, *args, fail=False):
            entry = [str(ROOT / "richy.py")] if (ROOT / "richy.py").exists() else [str(ROOT / "richy")]
            env = dict(
                os.environ,
                RICHY_HUB_PROFILE=str(self.root / name),
                RICHY_HUB_WORKSPACE=str(self.root / name / "files"),
            )
            p = subprocess.run(
                [sys.executable, "-X", "utf8", *entry, "hub", *args],
                env=env,
                cwd=ROOT,
                text=True,
                capture_output=True,
                timeout=30,
            )
            self.assertEqual(p.returncode != 0, fail, p.stderr[:180])
            if not fail:
                return json.loads(p.stdout)

        for name in ("first", "second"):
            pending = run(name, "pair", self.url, name)["pending"]
            run(name, "status", fail=True)
            self.store.admin("approve", pending)
        run("first", "init", "sample")
        run("first", "claim", "sample", fail=True)
        run("first", "enable", "sample", "--confirm")
        run("first", "claim", "sample")
        run("second", "enable", "sample", "--confirm")
        run("second", "claim", "sample", fail=True)
        run("first", "release", "sample")
        run("second", "pull", "sample")
        a, b = [self.root / x / "files" / "sample" / "CONTEXT.md" for x in ("first", "second")]
        self.assertEqual(a.read_bytes(), b.read_bytes())
        self.store.admin("revoke", pending)
        run("second", "status", fail=True)

    def test_only_one_writer_under_contention(self):
        devices = [self.device("host" + str(i)) for i in range(6)]
        projects = [Project(c, "shared", c.path / "files") for c in devices]
        for p in projects:
            atomic(p.root / "guide.md", b"same text")
            p.accept()
        gate = threading.Barrier(len(projects), timeout=12)

        def compete(project):
            gate.wait()
            try:
                project.acquire()
                return project
            except Problem as e:
                self.assertIn("use", str(e))

        with ThreadPoolExecutor(len(projects)) as pool:
            for _ in range(3):
                winners = list(filter(None, pool.map(compete, projects)))
                self.assertEqual(len(winners), 1)
                winners[0].save(release=True)
        self.assertEqual({p.rpc("head")["writer"] for p in projects}, {None})

    def test_duplicate_display_name_cannot_mask_an_owner(self):
        self.device("work")
        second = Client(self.root / "other")
        pending = second.pair(self.url, "WORK")["pending"]
        with self.assertRaises(Problem):
            self.store.admin("approve", pending)
        self.assertEqual(len(self.store.members("approved")), 1)

    def test_bad_status_does_not_hide_local_options(self):
        c = self.device("laptop")

        def inspect(menu):
            for _ in range(100):
                menu.poll()
                if menu.status != "Connecting…":
                    break
                time.sleep(0.01)
            self.assertEqual(menu.status, "Hub offline")
            self.assertIn("resume", [r.value for r in menu.visible()])
            return "back", None

        with (
            patch.object(c, "call", return_value={"device": "demo", "projects": {"demo": {}}}),
            patch.object(picker, "choose", side_effect=inspect),
        ):
            picker.menu(c, {"provider": "codex"})

    def test_status_stays_responsive_during_network_delay(self):
        c = self.device("laptop")
        release = threading.Event()
        self.addCleanup(release.set)

        def wait(op):
            release.wait(3)
            return {}

        with (
            patch.object(c, "call", side_effect=wait),
            patch.object(picker, "choose", return_value=("open", "local")),
        ):
            self.assertEqual(picker.menu(c, {"provider": "codex"}), "local")
            self.assertFalse(release.is_set())

    def test_malformed_saved_entry_does_not_hide_other_sessions(self):
        from hub.session import Bookmarks

        c = self.device("local")
        with patch.dict(os.environ, {"RICHY_HUB_WORKSPACE": str(c.path / "files")}):
            p = Project(c, "demo")
            atomic(p.root / "guide.md", b"working")
            p.accept()
            p.save(release=True)
            marks = Bookmarks(p, "opencode", "fixture/model", False)
            for name in ["good", "damaged"]:
                key = marks.save(type("Turn", (), {"thread": "ses_" + name})())
                marks.update(key, title=name)
            bad = read(marks.location(key))
            bad["at"] = 10**250
            atomic(marks.location(key), bad)
            visible = picker.rows(c, c.call("status"), None)[0][1]
            self.assertIn("good", [r.title for r in visible])
            self.assertNotIn("damaged", [r.title for r in visible])

    def test_offline_recovery_and_untrusted_terminal_text(self):
        for w, h in [(24, 9), (48, 15), (85, 24), (120, 36)]:
            menu = picker.Menu(
                [("Sessions", [picker.Row(i, "é漢字 \x1b[31m" + str(i)) for i in range(80)])]
            )
            for _ in range(160):
                menu.key("down")
            self.assertEqual(menu.current().value, 0)
            menu.key("end")
            frame = picker.render(menu, w, h)
            self.assertNotIn("\x1b[31m", frame)
            self.assertLessEqual(len(frame.splitlines()), h)

    def test_rejected_browser_request_creates_no_device(self):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        self.addCleanup(conn.close)
        conn.request(
            "POST",
            "/v1/pair",
            json.dumps({"name": "sample", "fingerprint": "0" * 64}),
            {"Origin": "https://example.invalid", "Content-Type": "application/json"},
        )
        self.assertEqual(conn.getresponse().status, 409)
        self.assertEqual(self.store.members("pending"), [])
