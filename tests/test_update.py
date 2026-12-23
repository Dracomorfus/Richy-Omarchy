"""Use local Git mirrors and throwaway checkouts. Never install a real timer."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from _tools import updater

ROOT = Path(__file__).resolve().parents[1]


class Update(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.remote = self.home / "source"
        self.local = self.home / "Richy checkout"
        self.remote.mkdir()
        self.enterContext(patch.dict(os.environ, {
            "HOME": temp.name, "XDG_CONFIG_HOME": str(self.home / "conf"),
            "GIT_AUTHOR_NAME": "Tester", "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Tester", "GIT_COMMITTER_EMAIL": "test@example.invalid",
            "GIT_CONFIG_NOSYSTEM": "1",
        }))
        self.git(self.remote, "init", "-q", "-b", "main")
        (self.remote / ".gitignore").write_text(".richy-runtime/\nlocal-only\n")
        tool = self.remote / "richy"
        tool.write_text("""#!/bin/sh
case "$*" in
  "setup --check --config-only") exit 0 ;;
  "regress --offline") test ! -f broken ;;
  skills) test ! -f fail-installed ;;
  *) exit 5 ;;
esac
""")
        tool.chmod(0o700)
        self.base = self.commit("first")
        self.git(self.home, "clone", "-q", str(self.remote), str(self.local))

    def git(self, repo, *args):
        return subprocess.check_output(["git", "-C", repo, *args], text=True, stderr=subprocess.PIPE).strip()

    def commit(self, file):
        (self.remote / file).write_text(file)
        self.git(self.remote, "add", "-f", ".")
        self.git(self.remote, "commit", "-qm", file)
        return self.git(self.remote, "rev-parse", "HEAD")

    def cli(self, action, ok=True):
        script = self.local / "_tools/updater.py"
        script.parent.mkdir(exist_ok=True)
        if not script.exists():
            shutil.copy2(ROOT / "_tools/updater.py", script)
            (self.local / ".git/info/exclude").write_text("/_tools/updater.py\n")
        p = subprocess.run(["/usr/bin/python3", script, action], text=True, capture_output=True, timeout=15)
        self.assertEqual(ok, p.returncode == 0, p.stderr)
        return (json.loads(p.stdout) if p.stdout else None) if ok else p.stderr

    def head(self):
        return self.git(self.local, "rev-parse", "HEAD")

    def automatic(self):
        updater.save(self.local, dict(source=updater.origin(self.local)))

    def test_preview_apply_and_explicit_rollback(self):
        self.assertEqual(self.cli("check")["status"], "current")
        new = self.commit("second")
        self.assertEqual(self.cli("check")["target"], new)
        self.assertEqual(self.head(), self.base)
        self.assertEqual(self.cli("apply")["commit"], new)
        self.assertEqual(self.head(), new)
        self.assertEqual(self.cli("rollback")["commit"], self.base)
        self.assertEqual(self.head(), self.base)
        self.automatic_with_hold(new)
        self.assertIn("held", self.cli("stage")["status"])

    def automatic_with_hold(self, target):
        with patch.object(updater, "systemctl"):
            updater.configure(self.local, True)
        self.assertEqual(self.cli("status")["held"], target)

    def test_daily_check_waits_for_fresh_chat(self):
        self.assertIn("disabled", self.cli("stage", False))
        self.automatic()
        new = self.commit("tested")
        self.assertEqual(self.cli("stage")["commit"], new)
        self.assertEqual(self.head(), self.base)
        self.commit("untested")
        self.assertEqual(self.cli("activate")["commit"], new)
        self.assertIsNone(self.cli("activate"))
        self.assertEqual(self.head(), new)

    def test_failed_candidate_and_failed_installed_checks(self):
        self.commit("broken")
        self.assertIn("regress", self.cli("apply", False))
        self.assertEqual(self.head(), self.base)
        (self.remote / "broken").unlink()
        self.commit("fail-installed")
        self.assertIn("Rolled back", self.cli("apply", False))
        self.assertEqual(self.head(), self.base)
        self.assertFalse((self.local / "fail-installed").exists())

    def test_dirty_branch_changed_origin_and_pending_lock(self):
        self.automatic()
        self.commit("new")
        self.cli("stage")
        (self.local / "first").write_text("my changes")
        self.assertIn("changes", self.cli("activate", False))
        self.assertEqual((self.local / "first").read_text(), "my changes")
        (self.local / "first").write_text("first")
        with updater.lock(self.local):
            self.assertIn("running", self.cli("activate", False))
        self.git(self.local, "switch", "-qc", "feature")
        self.assertIn("main", self.cli("activate", False))
        self.git(self.local, "switch", "-q", "main")
        self.git(self.local, "remote", "set-url", "origin", str(self.home))
        self.assertIn("Origin changed", self.cli("activate", False))
        self.assertEqual(self.head(), self.base)

    def test_ignored_file_collision_and_private_history(self):
        self.commit("local-only")
        protected = self.local / "local-only"
        protected.write_text("private")
        self.assertIn("local file", self.cli("apply", False))
        self.assertEqual(protected.read_text(), "private")
        (self.remote / ".richy-runtime").mkdir()
        self.commit(".richy-runtime/config")
        self.assertIn("private runtime", self.cli("apply", False))

    def test_divergence_and_credential_urls_refused(self):
        self.commit("upstream")
        self.git(self.local, "commit", "--allow-empty", "-qm", "mine")
        self.assertIn("fast-forward", self.cli("apply", False))
        self.git(self.local, "remote", "set-url", "origin", "https://secret@github.com/sample/repo.git")
        self.assertNotIn("secret", self.cli("check", False))

    def test_timer_setup_repeatable_and_reversible(self):
        service, timer = updater.units(self.local)
        with patch.object(updater, "systemctl") as ctl:
            updater.configure(self.local, True)
            updater.configure(self.local, True)
            ctl.assert_called_with("enable", "--now", timer.name)
            self.assertIn("OnCalendar=daily", timer.read_text())
            self.assertIn("updater.py\" stage", service.read_text())
            self.assertTrue(updater.enabled(self.local))
            self.commit("candidate")
            self.cli("stage")
            updater.configure(self.local, False)
            self.assertFalse(updater.enabled(self.local))
            self.assertFalse(timer.exists() or service.exists())
            self.assertIsNone(self.cli("activate"))
            self.assertEqual(self.head(), self.base)

    def test_preserve_custom_unit_and_failed_enable(self):
        service, timer = updater.units(self.local)
        with patch.object(updater, "systemctl", side_effect=OSError("no user manager")):
            with self.assertRaises(OSError):
                updater.configure(self.local, True)
            self.assertFalse(updater.enabled(self.local))
            self.assertFalse(timer.exists() or service.exists())
            service.write_text("custom")
            with self.assertRaisesRegex(ValueError, "edited"):
                updater.configure(self.local, True)
            self.assertEqual(service.read_text(), "custom")
