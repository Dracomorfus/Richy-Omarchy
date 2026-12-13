from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_tools"))
from worker_claims import Registry, normalize_paths


def git(directory, *args):
    return subprocess.run(["git", *args], cwd=directory, capture_output=True,
                          text=True, check=True).stdout.strip()


class RegistryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.origin = root / "hub.git"
        git(root, "init", "--bare", "--initial-branch=main", str(self.origin))
        self.a, self.b = root / "a", root / "b"
        for clone in [self.a, self.b]:
            git(root, "clone", str(self.origin), str(clone))
            git(clone, "config", "user.email", "worker@example.test")
            git(clone, "config", "user.name", "Worker")
            if clone == self.a:
                git(clone, "commit", "--allow-empty", "-m", "Initial commit")
                git(clone, "push", "origin", "main")
        self.base = git(self.a, "rev-parse", "HEAD")

    def new(self, path):
        job_id = uuid4().hex
        return dict(id=job_id, worker="test", issue="TEST-1", paths=[path],
                    base=self.base, branch="workers/" + job_id)

    def test_scope_and_lifecycle(self):
        a, b = Registry(self.a), Registry(self.b)
        mine = self.new("src")
        row = a.claim(mine)
        self.assertEqual(row, a.claim(mine))
        self.assertEqual(b.list()[mine["id"]], row)
        self.assertEqual("claimed", b.claim(self.new("src2"))["state"])
        a.transition(mine["id"], {"claimed"}, "running")
        with self.assertRaisesRegex(ValueError, "expected"):
            b.transition(mine["id"], {"claimed"}, "released")
        a.transition(mine["id"], {"running"}, "interrupted")
        with self.assertRaisesRegex(ValueError, "overlaps"):
            b.claim(self.new("src/app.py"))
        b.transition(mine["id"], {"interrupted"}, "running")
        b.transition(mine["id"], {"running"}, "review")
        a.transition(mine["id"], {"review"}, "integrated", result=self.base)
        self.assertEqual(b.list()[mine["id"]]["result"], self.base)
        b.claim(self.new("src/app.py"))
        with self.assertRaisesRegex(ValueError, "overlaps"):
            a.claim(self.new("src"))
        self.assertEqual(git(self.a, "status", "--porcelain"), "")
        self.assertEqual(git(self.a, "rev-parse", "HEAD"), self.base)

    def race(self, paths):
        ready = threading.Barrier(2)
        class SimultaneousRegistry(Registry):
            """Force both clients to make their first decision from the same snapshot."""
            first = True

            def _snapshot(self):
                result = super()._snapshot()
                if self.first:
                    self.first = False
                    ready.wait(timeout=10)
                return result

        def claim(pair):
            repo, path = pair
            try:
                return SimultaneousRegistry(repo).claim(self.new(path))["state"]
            except ValueError as e:
                return str(e)
        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(claim, zip([self.a, self.b], paths)))

    def test_concurrent_overlapping_claim(self):
        result = self.race(["src/app.py", "src"])
        self.assertEqual(result.count("claimed"), 1)
        self.assertEqual(sum("overlaps" in outcome for outcome in result), 1)
        self.assertEqual(len(Registry(self.a).list()), 1)

    def test_concurrent_disjoint_claims(self):
        self.assertEqual(self.race(["src", "docs"]), ["claimed", "claimed"])
        self.assertEqual(len(Registry(self.b).list()), 2)

    def test_offline_fails_closed(self):
        a = Registry(self.a)
        mine = self.new("docs")
        a.claim(mine)
        self.origin.rename(self.origin.with_suffix(".offline"))
        with self.assertRaises(RuntimeError):
            a.transition(mine["id"], {"claimed"}, "released")
        with self.assertRaises(RuntimeError):
            a.claim(self.new("docs/readme"))

    def test_path_validation(self):
        (self.a / "alias").symlink_to("src")
        for path in ("", "/", "../here", "./a", "foo/.git/config", ".GIT", "//x", "/abs",
                     ":!glob", "a/*", "x//y", "a\\b", "alias", "alias/app.py"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                normalize_paths(self.a, [path])
        self.assertEqual(normalize_paths(self.a, ["some dir/", ".agents", "some dir"]),
                         [".agents", "some dir"])


if __name__ == "__main__":
    unittest.main()
