"""Verify the checksum-pinned bootstrap using local Git fixtures only."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Bootstrap(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.repo = self.home / "source"
        self.repo.mkdir()
        self.env = dict(os.environ, HOME=str(self.home), GIT_CONFIG_NOSYSTEM="1",
                        GIT_AUTHOR_NAME="Bootstrap test", GIT_AUTHOR_EMAIL="test@example.invalid",
                        GIT_COMMITTER_NAME="Bootstrap test", GIT_COMMITTER_EMAIL="test@example.invalid")
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repo)],
                       env=self.env, check=True)
        (self.repo / "richy").write_text("#!/bin/sh\nexit 0\n")
        (self.repo / "richy").chmod(0o700)
        (self.repo / "_tools").mkdir()
        (self.repo / "_tools/agent").write_text("#!/bin/sh\nexit 0\n")
        (self.repo / "_tools/agent").chmod(0o700)
        subprocess.run(["git", "-C", str(self.repo), "add", "."], env=self.env, check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "bootstrap fixture"],
                       env=self.env, check=True)
        self.commit = subprocess.check_output(
            ["git", "-C", str(self.repo), "rev-parse", "HEAD"], env=self.env, text=True
        ).strip()
        self.dest = self.home / "Projects" / "Richy"

    def run_bootstrap(self, *args, env=None):
        return subprocess.run(
            ["/bin/bash", str(ROOT / "bootstrap.sh"), *map(str, args)],
            env=env or self.env, text=True, capture_output=True, timeout=30
        )

    def test_clones_only_the_requested_verified_commit(self):
        result = self.run_bootstrap(
            "--repo", self.repo, "--commit", self.commit,
            "--dest", self.dest, "--yes", "--no-setup"
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        actual = subprocess.check_output(
            ["git", "-C", str(self.dest), "rev-parse", "HEAD"], env=self.env, text=True
        ).strip()
        self.assertEqual(actual, self.commit)
        self.assertTrue((self.dest / "_tools/agent").is_file())

    def test_wrong_commit_leaves_destination_absent(self):
        wrong = "0" * 40
        result = self.run_bootstrap(
            "--repo", self.repo, "--commit", wrong,
            "--dest", self.dest, "--yes", "--no-setup"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.dest.exists())

    def test_existing_destination_is_never_overwritten(self):
        self.dest.mkdir(parents=True)
        marker = self.dest / "keep.txt"
        marker.write_text("user data")
        result = self.run_bootstrap(
            "--repo", self.repo, "--commit", self.commit,
            "--dest", self.dest, "--yes", "--no-setup"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(marker.read_text(), "user data")

    def test_repository_credentials_are_rejected_without_echoing_them(self):
        result = self.run_bootstrap(
            "--repo", "https://private-token@github.com/demo/Richy.git",
            "--commit", self.commit, "--dest", self.dest, "--yes", "--no-setup"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("private-token", result.stderr)
        self.assertFalse(self.dest.exists())

    def test_noninteractive_setup_requires_explicit_clone_only(self):
        result = self.run_bootstrap(
            "--repo", self.repo, "--commit", self.commit, "--dest", self.dest, "--yes",
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("core setup needs a terminal", result.stderr)
        self.assertFalse(self.dest.exists())

    def test_concurrent_empty_destination_is_not_replaced(self):
        path = self.home / "bin"
        path.mkdir()
        mv = path / "mv"
        mv.write_text('#!/bin/sh\nfor dest do :; done\n'
                      'mkdir -- "$dest" && chmod 711 "$dest" || exit\n'
                      'exec /usr/bin/mv "$@"\n')
        mv.chmod(0o700)
        result = self.run_bootstrap(
            "--repo", self.repo, "--commit", self.commit, "--dest", self.dest,
            "--yes", "--no-setup", env=dict(self.env, PATH=f"{path}:{self.env['PATH']}"),
        )
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual(self.dest.stat().st_mode & 0o777, 0o711)
        self.assertFalse(list(self.dest.parent.glob(".richy-bootstrap.*")))

    def test_missing_git_reports_manual_steps_without_installing(self):
        path = self.home / "empty-bin"
        path.mkdir()
        env = dict(self.env, PATH=str(path))
        result = self.run_bootstrap(
            "--repo", self.repo, "--commit", self.commit,
            "--dest", self.dest, "--no-setup", env=env
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("Manual package names: git", result.stderr)
        self.assertFalse(self.dest.exists())


if __name__ == "__main__":
    unittest.main()
