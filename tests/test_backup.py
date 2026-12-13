"""Encrypted round trips using temporary homes and isolated provider fixtures."""
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "_tools"))
import backup as b
sys.path.pop(0)

KEY = b"example fixture passphrase"
NOTE = "memory/entries/20261211T123456000000Z-" + "a" * 32 + ".md"


class Backup(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(StringIO()))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.repo = self.home / "workspace"
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        self.enterContext(patch.dict(os.environ, HOME=temp.name))
        self.enterContext(patch.multiple(b, ROOT=self.repo, LOCAL=self.home / "local"))
        self.local = dict(b.LOCAL_ONLY, workspace=False)

    def test_real_encryption_and_wrong_key(self):
        data = b.encode(b.capture(False))
        blob = b.crypt(data, KEY)
        self.assertNotIn(b"preferences", blob)
        self.assertEqual(b.crypt(blob, KEY, True), data)
        with self.assertRaises(ValueError):
            b.crypt(blob, b"wrong", True)
        with self.assertRaises(ValueError):
            b.crypt(blob[:-5], KEY, True)

    def test_local_restore_and_recovery_copy(self):
        with patch.object(b, "password_for", return_value=KEY):
            b.transfer(self.local, "save", None, lambda prompt: True)
            first, = b.listing(self.local)
            self.assertEqual((b.LOCAL / first).stat().st_mode & 0o777, 0o600)
            b.connections.save(self.repo, dict(b.connections.DEFAULTS, slots=7))
            b.transfer(self.local, "restore", first, lambda prompt: False)
            self.assertEqual(b.connections.read(self.repo)["slots"], 7)
            b.transfer(self.local, "restore", first, lambda prompt: True)
            self.assertEqual(b.connections.read(self.repo), b.connections.DEFAULTS)
            second, = set(b.listing(self.local)) - {first}
            recovery = b.crypt(b.read(self.local, second), KEY, True)
            self.assertEqual(json.loads(recovery)["preferences"]["slots"], 7)

    def test_scope_and_symlinks(self):
        note = self.repo / NOTE
        note.parent.mkdir(parents=True)
        note.write_text("fixture")
        (self.repo / ".env").write_text("private")
        note.with_name(note.name.replace("a", "b")).symlink_to(self.repo / ".env")
        self.assertEqual(b.capture(False)["notes"], {})
        self.assertEqual(b.capture(True)["notes"], {NOTE: "fixture"})
        self.assertNotIn(b"private", b.encode(b.capture(True)))
        with self.assertRaises(ValueError):
            b.check(dict(b.capture(False), notes={"../../outside": "data"}))
        with self.assertRaises(ValueError):
            b.read(self.local, "../outside")

    def test_record_conflicts_and_bad_shortcut(self):
        note = self.repo / NOTE
        note.parent.mkdir(parents=True)
        note.write_text("changed locally")
        data = b.capture(True)
        data["notes"][NOTE] = "other"
        with self.assertRaises(ValueError):
            b.restore(data, b.capture(True), KEY, lambda prompt: True)
        self.assertEqual(note.read_text(), "changed locally")
        data["desktop"] = dict(shortcut="bad", global_command=False, autostart=False,
                               replace_quake=False, terminal_shortcut=None)
        with self.assertRaises(ValueError):
            b.check(data)

    def test_private_github_setup_and_readback(self):
        calls, objects = [], {}
        def api(path, data=None, method="POST"):
            calls.append((path, data, method))
            if path == "user":
                return dict(login="tester")
            if "/contents/" in path:
                if data:
                    objects[path] = data["content"]
                return dict(type="file", encoding="base64", content=objects[path])
            return dict(private=True, full_name="tester/richy-backups", owner=dict(login="tester"))
        with patch.object(b, "github", side_effect=api), patch.object(b.shutil, "which", return_value="fixture"), \
                patch("builtins.input", side_effect=["github", ""]):
            b.configure(lambda text: text.startswith("Create"))
            cfg = json.loads(b.config_path().read_text())
            self.assertEqual(cfg["target"], "tester/richy-backups")
            self.assertTrue(calls[1][1]["private"])
            name = b.store(cfg, b"ciphertext")
            self.assertEqual(b.read(cfg, name), b"ciphertext")
            self.assertTrue(any(row[2] == "PUT" for row in calls))

    def test_public_repository_refused(self):
        with patch.object(b, "github", return_value=dict(private=False)) as api, self.assertRaises(ValueError):
            b.store(dict(kind="github", target="tester/public"), b"test")
        api.assert_called_once_with("repos/tester/public")

    def test_drive_copy_is_immutable_and_read_back(self):
        objects = {}
        def external(*args):
            if args[1] == "listremotes":
                self.assertIn("drive", args)
                return b"demo:\n"
            if args[1] == "copyto":
                self.assertIn("--immutable", args)
                objects[args[-1]] = Path(args[-2]).read_bytes()
            if args[1] == "lsf":
                return "\n".join(x.split("/")[-1] for x in objects).encode()
            if args[1] == "cat":
                return objects[args[-1]]
        with patch.object(b, "external", side_effect=external):
            cfg = dict(kind="drive", target="demo")
            name = b.store(cfg, b"encrypted")
            self.assertEqual(b.listing(cfg), [name])
            self.assertEqual(objects["demo:Richy-Backups/" + name], b"encrypted")
            with self.assertRaises(ValueError):
                b.destination(dict(kind="drive", target="local"))

    def test_sync_refuses_lost_notes_and_detects_changes(self):
        cfg = dict(self.local, workspace=True)
        data = dict(b.capture(True), notes={NOTE: "remote"})
        b.store(cfg, b.crypt(b.encode(data), KEY))
        with patch.object(b, "password_for", return_value=KEY), patch("builtins.input", return_value="save"):
            with self.assertRaisesRegex(ValueError, "merge"):
                b.transfer(cfg, "sync", None, lambda prompt: True)
            with patch.object(b, "listing", side_effect=[b.listing(cfg), []]), self.assertRaisesRegex(ValueError, "changed"):
                b.transfer(cfg, "restore", None, lambda prompt: True)

    def test_noninteractive_never_prompts_or_writes(self):
        p = subprocess.run([ROOT / "richy", "backup", "save"], capture_output=True, stdin=subprocess.DEVNULL)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn(b"terminal", p.stderr)

    def test_model_roundtrip_without_timer_authorization(self):
        b.connections.save(self.repo, dict(b.connections.DEFAULTS, model="example-1"))
        prefs = b.capture(False)
        self.assertEqual(prefs["preferences"]["model"], "example-1")
        with self.assertRaises(ValueError):
            b.check(dict(prefs, preferences=dict(prefs["preferences"], auto_updates=True)))
        with self.assertRaises(ValueError):
            b.check(dict(prefs, preferences=dict(prefs["preferences"], model="--flag")))
