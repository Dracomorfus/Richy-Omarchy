"""Disposable peer acceptance cases. Never read a real workspace or start a daemon."""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_tools"))
from peer import cli, transport
from peer.engine import Engine, atomic, digest, read, skill_candidates, wire

DETAILS = dict(goal="Revise report", done="Green", next="Review", evidence="Brief")


class Peer(unittest.TestCase):
    target = "tool/peer"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.a, self.b, self.c = [
            self.make(n, s) for n, s in (("a", "Windows"), ("b", "Linux"), ("c", "Windows"))
        ]

    def make(self, name, os_name):
        peer = Engine(self.base / name, self.base / (name + "-local"), os_name)
        peer.files.mkdir(parents=True)
        with peer.lock():
            peer.cfg.update(enabled=True, device=uuid4().hex)
        return peer

    def put(self, e, key, text):
        path = e.files / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf8")
        return path

    def fact(self, e, key, value):
        p = e.state / "red.json"
        facts = read(p, {})
        facts[key] = {"value": value, "source": "synthetic"}
        atomic(p, wire(facts))

    def sync(self, sender, receiver, omit=None):
        with sender.lock():
            sender.scan()
            if sender.cfg.get("paused"):
                return
        for label in ("Shared", receiver.os):
            dest = receiver.local / "receive" / (sender.home.name + label)
            dest.mkdir(parents=True, exist_ok=True)
            for f in (sender.local / "send" / label).glob("*.json"):
                if omit and read(f)["key"] == omit:
                    continue
                shutil.copyfile(f, dest / f.name)
        with receiver.lock():
            receiver.reconcile()

    def checkpoint(self, e, details=DETAILS):
        with e.lock():
            e.checkpoint("red", details, ["brief.txt"])

    def test_startup_no_transfer_on_skip(self):
        with self.a.lock():
            self.a.cfg.update(enabled=False, skipped=True)
        with (
            patch.object(cli.system, "engine", return_value=self.a),
            patch.object(cli.sys.stdin, "isatty", return_value=True),
            patch.object(cli.sys.stdout, "isatty", return_value=True),
            patch.object(cli, "setup") as setup,
        ):
            self.assertIsNone(cli.prepare_launch())
            setup.assert_not_called()

    def test_handoff_repeat_and_return(self):
        self.put(self.a, "brief.txt", "green")
        self.fact(self.a, "theme", "green")
        self.checkpoint(self.a)
        for _ in range(2):
            self.sync(self.a, self.b)
        with self.b.lock():
            p = self.b.packet("red")
            self.assertEqual(
                (p["files"], p["details"], p["status"]), (["MCPFS/brief.txt"], DETAILS, "ready")
            )
            self.assertEqual(len(self.b.tasks()), 1)
        self.assertFalse((self.b.state / "chats").exists())
        self.assertEqual(read(self.b.state / "red.json")["theme"]["value"], "green")
        self.put(self.b, "brief.txt", "lime")
        self.sync(self.b, self.a)
        self.assertEqual((self.a.files / "brief.txt").read_text(), "lime")

    def test_partial_then_stale(self):
        self.put(self.a, "brief.txt", "green")
        self.checkpoint(self.a)
        self.sync(self.a, self.b, "MCPFS/brief.txt")
        with self.b.lock():
            self.assertEqual(self.b.tasks()[0]["status"], "pending")
            with self.assertRaises(ValueError):
                self.b.packet("red")
        self.sync(self.a, self.b)
        self.put(self.a, "brief.txt", "new")
        self.checkpoint(self.a, dict(DETAILS, next="Check new version"))
        self.sync(self.a, self.b, "MCPFS/brief.txt")
        with self.b.lock():
            p = self.b.packet("red")
            self.assertEqual(p["status"], "last complete")
            self.assertEqual(p["details"], DETAILS)
        self.sync(self.a, self.b)
        with self.b.lock():
            self.assertEqual(self.b.packet("red")["details"]["next"], "Check new version")

    def test_independent_fields_and_withdrawal(self):
        self.fact(self.a, "old", "bad")
        self.sync(self.a, self.b)
        self.fact(self.a, "one", "A")
        self.fact(self.b, "two", "B")
        self.fact(self.b, "old", None)
        for _ in range(2):
            self.sync(self.a, self.b)
            self.sync(self.b, self.a)
        for e in (self.a, self.b):
            data = read(e.state / "red.json")
            self.assertEqual(
                {k: v["value"] for k, v in data.items()}, {"one": "A", "two": "B", "old": None}
            )
            self.assertFalse(read(e.index)["conflicts"])

    def test_conflict_convergence_and_stale_choice(self):
        self.put(self.a, "budget.txt", "10")
        self.sync(self.a, self.b)
        self.put(self.a, "budget.txt", "20")
        self.put(self.b, "budget.txt", "30")
        for n in range(20):
            self.put(self.a, f"safe/{n}.txt", "ok")
        self.fact(self.a, "theme", "green")
        self.sync(self.a, self.b)
        self.assertEqual(len(list((self.b.files / "safe").glob("*.txt"))), 20)
        with self.b.lock():
            issues = list(self.b.conflicts())
            self.assertEqual(len(issues), 1)
            issue = issues[0]
            self.assertEqual((issue["here"], issue["incoming"]), ("30", "20"))
            self.put(self.b, "budget.txt", "40")
            with self.assertRaises(ValueError):
                self.b.resolve(issue["revision"], "incoming", issue["head"])
            self.b.resolve(issue["revision"], "local", list(self.b.conflicts())[0]["head"])
        for _ in range(2):
            self.sync(self.b, self.a)
            self.sync(self.a, self.b)
        for e in (self.a, self.b):
            self.assertEqual((e.files / "budget.txt").read_text(), "40")
            self.assertFalse(read(e.index)["conflicts"])

    def test_local_delete_and_new_edit(self):
        self.put(self.a, "budget", "10")
        self.sync(self.a, self.b)
        (self.b.files / "budget").unlink()
        self.sync(self.b, self.a)
        self.sync(self.a, self.b)
        self.assertFalse((self.b.files / "budget").exists())
        self.assertTrue((self.a.files / "budget").exists())
        self.put(self.a, "budget", "20")
        self.sync(self.a, self.b)
        with self.b.lock():
            issue = list(self.b.conflicts())[0]
            self.assertEqual(issue["here"], "Removed")
            self.b.resolve(issue["revision"], "incoming", issue["head"])
        self.assertEqual((self.b.files / "budget").read_text(), "20")

    def test_explicit_delete_preserves_conflicting_edit(self):
        self.put(self.a, "budget", "10")
        self.sync(self.a, self.b)
        self.sync(self.a, self.c)
        self.put(self.b, "budget", "30")
        with self.a.lock():
            self.a.delete_everywhere("MCPFS/budget")
        self.sync(self.a, self.b)
        self.sync(self.a, self.c)
        self.assertFalse((self.c.files / "budget").exists())
        self.assertEqual((self.b.files / "budget").read_text(), "30")
        self.assertEqual(len(read(self.b.index)["conflicts"]), 1)

    def test_third_peer(self):
        self.put(self.a, "brief.txt", "green")
        self.checkpoint(self.a)
        self.sync(self.a, self.c)
        self.sync(self.c, self.b)
        with self.b.lock():
            self.assertEqual(self.b.packet("red")["status"], "ready")

    def test_skills_and_legacy(self):
        for group in ("Windows", "Linux", "Shared"):
            self.put(self.a, f"Skills/{group}/demo-{group}/SKILL.md", "sample")
        self.put(self.a, "legacy/test/SKILL.md", "draft")
        self.put(self.a, "Skills/Shared/ambiguous/SKILL.md", "draft")
        self.put(self.a, "Skills/Windows/ambiguous/SKILL.md", "draft")
        self.sync(self.a, self.b)
        self.sync(self.a, self.c)
        self.assertEqual(len(read(self.a.index)["holds"]), 3)
        for e in (self.a, self.b, self.c):
            self.assertFalse(skill_candidates(e.files, "test", e.os))
            self.assertEqual(len(skill_candidates(e.files, "demo-Shared", e.os)), 1)
        self.assertFalse((self.b.files / "Skills/Windows").exists())
        self.assertFalse((self.c.files / "Skills/Linux").exists())
        self.assertTrue((self.b.files / "Skills/Linux/demo-Linux/SKILL.md").exists())

    def test_suspected_secret_exclusion(self):
        self.put(self.a, "odd-note", "api_key=not-a-real-secret")
        self.put(self.a, "safe", "ok")
        self.put(self.a, "private/doc", "Some local text")
        self.put(self.a, "machine.json", "local")
        self.put(self.a, "test.pem", "fake")
        with self.a.lock():
            self.a.exclude("MCPFS/private")
            self.assertEqual(self.a.scan(preview=True), ["MCPFS/safe"])
            self.assertFalse((self.a.local / "send").exists())
        self.sync(self.a, self.b)
        self.assertEqual([p.name for p in self.b.files.iterdir()], ["safe"])
        self.assertNotIn("not-a-real-secret", self.a.index.read_text())

    def test_unknown_tampered_and_escape(self):
        dest = self.b.local / "receive" / "in"
        dest.mkdir(parents=True)
        obj = dict(v=1, author=uuid4().hex, at="2026-12-16", key="MCPFS/../bad", parents=[], data="YWJj")
        for event in (obj, dict(obj, v=10), dict(obj, key="MCPFS/con"), dict(obj, key="MCPFS/bad:stream")):
            data = wire(event)
            atomic(dest / (digest(data) + ".json"), data)
        atomic(dest / ("a" * 64 + ".json"), b"fake")
        with self.b.lock():
            self.b.reconcile()
            self.assertEqual(len(self.b.db["pending"]), 5)
        self.assertFalse((self.b.home / "bad").exists())

    def test_control_freshness_and_owner(self):
        f = transport.Freshness()
        metric = "controlclient_map_requests_active 1\ncontrolclient_map_response_message "
        self.assertFalse(f.verify(metric + "5", 0))
        self.assertTrue(f.verify(metric + "6", 1))
        self.assertFalse(f.verify(metric + "6", 68))
        self.assertFalse(f.verify("", 69))
        node = dict(UserID=11, ID="self", Online=True, TailscaleIPs=["100.64.0.1"])
        cfg = dict(node="self", owner="11", revoked={"old": True})
        net = dict(
            Self=node,
            User={"11": {"LoginName": "synthetic"}},
            BackendState="Running",
            Peer=dict(
                a=dict(node, ID="peer", TailscaleIPs=["100.64.0.2"]),
                b=dict(node, ID="other", UserID=23),
                c=dict(node, ID="tag", Tags=["tag:sample"]),
                d=dict(node, ID="old"),
            ),
        )
        self.assertEqual(transport.peers(net, cfg)[1], {"peer": "100.64.0.2"})
        with self.assertRaises(ValueError):
            transport.peers(net, dict(cfg, owner="12"))

    def test_pause(self):
        self.put(self.a, "note", "waiting")
        with self.a.lock():
            self.a.cfg["paused"] = True
        self.sync(self.a, self.b)
        self.assertFalse((self.b.files / "note").exists())
        with self.a.lock():
            self.a.cfg["paused"] = False
        self.sync(self.a, self.b)
        self.assertTrue((self.b.files / "note").exists())

    def test_scoped_checkpoint_and_exclusion(self):
        self.put(self.a, "private/plan.txt", "draft")
        self.put(self.a, "unrelated.txt", "unrelated")
        with self.a.lock():
            self.a.checkpoint("red", dict(DETAILS, evidence="MCPFS/private/plan.txt"))
            self.assertEqual(self.a.packet("red")["files"], ["MCPFS/private/plan.txt"])
            self.a.exclude("MCPFS/private")
            self.assertFalse(
                any(b"private/plan.txt" in f.read_bytes() for f in (self.a.local / "send").glob("*/*.json"))
            )
            with self.assertRaises(ValueError):
                self.a.checkpoint("blue", dict(DETAILS, evidence="private/plan.txt"))

    def test_invalid_dependency_and_metadata(self):
        data = dict(DETAILS, git={}, requires={"../../bad": "0" * 64})
        with self.a.lock():
            with self.assertRaises(ValueError):
                self.a.check("tasks/red", data, incoming=True)
            with self.assertRaises(ValueError):
                self.a.check("tasks/red", dict(data, requires={}, git={"cmd": "bad"}), incoming=True)

    def test_stale_file_and_safe_retry(self):
        f = self.put(self.a, "café.txt", "first")
        self.sync(self.a, self.b)
        f.write_text("second")
        import peer.engine as impl

        replace = impl.os.replace

        def broken(src, dest):
            if dest == self.b.files / "café.txt":
                raise OSError("synthetic disk full")
            return replace(src, dest)

        with patch.object(impl.os, "replace", side_effect=broken):
            self.sync(self.a, self.b)
            self.assertEqual((self.b.files / "café.txt").read_text(), "first")
            self.assertTrue(read(self.b.index)["pending"])
        self.sync(self.a, self.b)
        self.assertEqual((self.b.files / "café.txt").read_text(), "second")
        with self.a.lock():
            with self.assertRaises(ValueError):
                self.a.apply("MCPFS/café.txt", "c2FmZQ==", "Zmlyc3Q=")
        self.assertEqual(f.read_text(), "second")

    def test_source_and_reconnect(self):
        import subprocess

        repo = self.base / "repo"

        def git(*args):
            subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True)

        repo.mkdir()
        git("init", "-b", "main")
        git("remote", "add", "origin", "https://example.invalid/org/project.git")
        git(
            "-c",
            "user.name=fixture",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "--allow-empty",
            "-m",
            "fixture",
        )
        (repo / "local").write_text("local only")
        with self.a.lock():
            self.a.checkpoint("red", DETAILS, repo=repo)
        self.sync(self.a, self.b)
        with self.b.lock():
            packet = self.b.packet("red")
            self.assertTrue(packet["git"]["missing_edits"])
            self.assertEqual(packet["git"]["repository"], "org/project")
            self.assertEqual(packet["files"], [])
            self.assertTrue(packet["git_warning"])
        with patch.object(cli.system, "engine", return_value=self.b):
            cli.main(["reconnect", "red", str(repo)])
        with self.b.lock():
            self.assertEqual(self.b.packet("red")["checkout"], packet["git"])
        self.assertFalse((self.b.files / "local").exists())

    def test_picker_fresh_and_stale(self):
        rows = [
            dict(task=t, local=local, at="2026-12-16", goal="Change", next="Review", status=s)
            for t, local, s in (
                ("red", False, "ready"),
                ("blue", True, "last complete"),
                ("old", True, "ready"),
            )
        ]
        with (
            patch("builtins.print") as out,
            patch("builtins.input", side_effect=["1", "2", "a", "3", "", "1", ""]),
        ):
            self.assertEqual([cli.picker(rows) for _ in range(4)], ["red", "blue", "old", None])
            self.assertIn("Continue red", str(out.call_args_list))
            self.assertIn("Resume blue", str(out.call_args_list))
            self.assertIsNone(cli.picker([dict(rows[0], status="pending")]))
        self.assertIn("wait", cli.instruction("red"))

    def test_decision_conflict_after_restart(self):
        self.fact(self.a, "theme", "blue")
        self.sync(self.a, self.b)
        self.fact(self.a, "theme", "green")
        self.fact(self.b, "theme", "pink")
        self.sync(self.a, self.b)
        with self.b.lock():
            (issue,) = self.b.conflicts()
        self.fact(self.b, "theme", "black")
        with self.b.lock():
            with self.assertRaises(ValueError):
                self.b.resolve(issue["revision"], "incoming", issue["head"])
            (again,) = self.b.conflicts()
            self.assertEqual(again["here"]["value"], "black")
            self.b.resolve(again["revision"], "incoming", again["head"])
        self.sync(self.b, self.a)
        for e in (self.a, self.b):
            self.assertEqual(read(e.state / "red.json")["theme"]["value"], "green")

    def test_join_skip_or_cancel(self):
        with self.a.lock():
            self.a.cfg["enabled"] = False
        from argparse import Namespace

        net = dict(
            Self=dict(ID="self", UserID=11, Online=True),
            User={"11": {"LoginName": "fixture"}},
            BackendState="Running",
        )
        with (
            patch.object(cli.sys.stdin, "isatty", return_value=True),
            patch.object(cli, "install") as install,
            patch.object(cli, "background") as background,
            patch("builtins.print"),
            patch.object(cli, "executable", return_value=None),
            patch.object(transport, "status", return_value=net),
            patch("builtins.input", side_effect=["n", "y", "y", "y", "n"]),
        ):
            cli.setup(self.a, Namespace(exclude=[]))
            self.assertTrue(read(self.a.config)["skipped"])
            cli.setup(self.a, Namespace(exclude=[]))
            self.assertEqual(install.call_count, 2)
            background.assert_not_called()
        self.assertFalse(read(self.a.config)["enabled"])

    def test_unlink_persists_and_requires_explicit_reenrollment(self):
        with self.a.lock():
            self.a.cfg["last_exchange"] = {"lab": "example-time"}
        with patch.object(cli.system, "engine", return_value=self.a), patch("builtins.print"):
            cli.main(["unlink", "lab"])
            self.assertEqual(read(self.a.config)["revoked"]["lab"]["last_exchange"], "example-time")
            cli.main(["reenroll", "lab"])
            self.assertFalse(read(self.a.config)["revoked"])

    def test_no_automatic_activation_of_ambiguous_skills(self):
        for group in ("Windows", "Shared"):
            self.put(self.a, f"Skills/{group}/ambiguous/SKILL.md", "draft")
        self.assertFalse(skill_candidates(self.a.files, "ambiguous", "Windows"))
        self.put(self.b, "Skills/Windows/fromlinux/SKILL.md", "windows")
        self.sync(self.b, self.a)
        self.assertEqual(len(skill_candidates(self.a.files, "fromlinux", "Windows")), 1)
        self.assertFalse(skill_candidates(self.b.files, "fromlinux", "Linux"))

    def test_paused_checkpoint_and_corrected_fact(self):
        self.put(self.a, "brief.txt", "old")
        self.fact(self.a, "theme", "blue")
        self.checkpoint(self.a)
        with self.a.lock():
            self.a.cfg["paused"] = True
        self.fact(self.a, "theme", "green")
        self.put(self.a, "brief.txt", "green")
        self.checkpoint(self.a, dict(DETAILS, next="Examine"))
        with self.a.lock():
            self.a.cfg["paused"] = False
            self.a.reconcile()
            req = self.a.get("tasks/red")["requires"]
            self.assertEqual(req["MCPFS/brief.txt"], self.a.db["heads"]["MCPFS/brief.txt"])
            self.assertEqual(req["facts/red/theme"], self.a.db["heads"]["facts/red/theme"])
        self.sync(self.a, self.b)
        with self.b.lock():
            self.assertEqual(self.b.packet("red")["details"]["next"], "Examine")

    def test_protected_local_edit_cannot_be_overwritten(self):
        self.put(self.a, "note", "old")
        self.sync(self.a, self.b)
        self.put(self.a, "note", "incoming")
        self.put(self.b, "note", "a competing change")
        self.sync(self.a, self.b)
        self.put(self.b, "note", "password=only-a-fixture")
        with self.b.lock():
            (issue,) = self.b.conflicts()
            with self.assertRaises(ValueError):
                self.b.resolve(issue["revision"], "incoming", issue["head"])
        self.assertEqual((self.b.files / "note").read_text(), "password=only-a-fixture")

    def test_independent_corrections_do_not_fork_handoff(self):
        self.put(self.a, "brief.txt", "base")
        self.fact(self.a, "color", "green")
        self.checkpoint(self.a)
        self.sync(self.a, self.b)
        self.fact(self.a, "color", "blue")
        self.fact(self.b, "owner", "author")
        for e in (self.a, self.b):
            with (
                patch.object(cli.system, "engine", return_value=e),
                patch.object(cli.system, "enabled", return_value=True),
            ):
                cli.corrected("red")
        for _ in range(2):
            self.sync(self.a, self.b)
            self.sync(self.b, self.a)
        for e in (self.a, self.b):
            with e.lock():
                self.assertFalse(e.db["conflicts"])
                self.assertEqual(e.packet("red")["status"], "ready")
                records = read(e.state / "red.json")
                self.assertEqual(records["color"]["value"], "blue")
                self.assertEqual(records["owner"]["value"], "author")

    def test_preview_optin_preserves_updates_and_disable_survives_restore(self):
        from argparse import Namespace
        from io import StringIO

        self.put(self.a, "file", "keep")
        self.put(self.a, "private/doc", "exclude")
        with self.a.lock():
            self.a.cfg["enabled"] = False
        net = dict(
            Self=dict(ID="self", UserID=11, Online=True),
            User={"11": {"LoginName": "fixture"}},
            BackendState="Running",
        )
        with (
            patch.object(cli.sys.stdin, "isatty", return_value=True),
            patch.object(cli, "executable", return_value="test"),
            patch.object(cli, "background") as bg,
            patch.object(transport, "status", side_effect=[ValueError(), net]),
            patch.object(transport, "ts", return_value="metrics"),
            patch.object(transport, "binary", return_value="test"),
            patch.object(cli.subprocess, "run") as installer,
            patch("builtins.input", side_effect=["y", "y", "y", "n", "MCPFS/private", "", "y"]),
            patch.object(cli.system, "engine", return_value=self.a),
            patch("sys.stdout", new_callable=StringIO) as log,
        ):
            cli.setup(self.a, Namespace(exclude=[]))
            installer.assert_called_once_with(["test", "up"], check=True)
            self.assertIn("MCPFS/file", log.getvalue())
            self.assertTrue(read(self.a.config)["enabled"])
            self.assertIn("MCPFS/private", read(self.a.config)["exclude"])
            bg.assert_called_once_with()
            backup = self.base / "backup"
            shutil.copytree(self.a.files, backup)
            cli.main(["disable"])
            bg.assert_called_with(False)
            (self.a.files / "file").unlink()
            shutil.copytree(backup, self.a.files, dirs_exist_ok=True)
            self.assertEqual((self.a.files / "file").read_text(), "keep")
            self.assertFalse(read(self.a.config)["enabled"])
            self.assertFalse((backup / "settings.json").exists())
            self.assertFalse((backup / "syncthing").exists())

    def test_unavailable_or_expired_identity(self):
        node = dict(ID="self", UserID=9, Online=True)
        good = dict(Self=node, User={"9": {"LoginName": "fixture"}}, BackendState="Running")
        for net in (
            dict(good, BackendState="Stopped"),
            dict(good, BackendState="NeedsLogin"),
            dict(good, User={}),
            dict(good, Self=dict(node, Expired=True)),
            dict(good, Health=["offline"]),
        ):
            with self.assertRaises(ValueError):
                transport.verified(net)
        profile = type("Local", (), dict(os="Windows", id="test"))
        gate = transport.Gate(profile, "self")
        gate.allowed = {"node": "100.64.0.2"}
        gate.valid_until = transport.time.monotonic() + 30
        gate.identities = {"node": ["old", "Windows"]}
        with self.assertRaises(ValueError):
            gate.remember(transport.Hello("node", "new", "Windows"))

    def test_incompatible_queue_survives_restart_and_safe_retry(self):
        obj = dict(v=1, author=uuid4().hex, at="2026-12-16", key="MCPFS/demo", parents=[], data="YWJj")
        data = wire(obj)
        dest = self.b.local / "receive" / "in" / (digest(data) + ".json")
        atomic(dest, data)
        with patch.object(self.b, "receive", side_effect=ValueError("Update required")):
            with self.b.lock():
                self.b.reconcile()
        self.assertEqual(dest.read_bytes(), data)
        restart = Engine(self.b.home, self.b.local, self.b.os)
        with restart.lock():
            self.assertTrue(restart.db["pending"])
            restart.reconcile()
            restart.reconcile()
            self.assertFalse(restart.db["pending"])
            self.assertEqual(len(restart.db["seen"]), 1)
        self.assertEqual((restart.files / "demo").read_text(), "abc")

    def test_case_collision_and_hardlink(self):
        source = self.put(self.a, "Draft.txt", "first")
        other = self.put(self.b, "draft.txt", "second")
        hard = self.a.files / "copy"
        hard.hardlink_to(source)
        with self.a.lock():
            self.assertFalse(self.a.scan(preview=True))
        hard.unlink()
        self.sync(self.a, self.b)
        self.assertTrue(read(self.b.index)["pending"])
        self.assertEqual(other.read_text(), "second")

    def test_unavailable_deletion_is_never_reported_ready(self):
        self.put(self.a, "brief.txt", "old")
        self.checkpoint(self.a)
        self.sync(self.a, self.b)
        with self.a.lock():
            self.a.delete_everywhere("MCPFS/brief.txt")
        self.sync(self.a, self.b)
        with self.b.lock():
            packet = self.b.packet("red")
            self.assertEqual(packet["status"], "last complete")
            self.assertEqual(Path(packet["files"][0]).read_text(), "old")
            self.assertFalse((self.b.files / "brief.txt").exists())
