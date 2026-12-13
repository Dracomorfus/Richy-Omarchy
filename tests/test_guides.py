"""Exercise the skill's documented route against controlled inputs."""
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class GuideChecks(unittest.TestCase):
    def setUp(self):
        name = self._testMethodName.removeprefix("test_").replace("_", "-")
        self.skill = ROOT / ".agents/skills" / name
        self.guide = (self.skill / "SKILL.md").read_text()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.fixture = Path(tmp.name)

    def test_show_me(self):
        commands = [shlex.split(line) for line in re.findall(r"`(\./richy show (?:chart|flow|web) [^`]+)`", self.guide)]
        self.assertTrue({"chart", "flow", "web"}.issubset({c[2] for c in commands}))
        (self.fixture / "phases.csv").write_text("Phase,Minutes\nPlan,8\nBuild,21\nVerify,13\n")
        for i, command in enumerate(commands):
            command[0] = ROOT / "richy"
            if command[2] != "web":
                command.extend(["--output", str(self.fixture / str(i))])
            data = json.loads(subprocess.check_output([*command, "--prepare"], cwd=self.fixture))
            self.assertEqual(data["status"], "prepared")
            if data["viewer"] == "browser":
                self.assertEqual(data["workspace"], 3)
            if command[2] == "chart":
                self.assertIn("Build", Path(data["path"]).read_text())

    def test_blast_radius(self):
        self.assertIn("actual consumer", self.guide)
        self.assertIn("isolated fixture", self.guide)
        # If a CLI route breaks, does the real desktop entry surface the error?
        launcher = self.fixture / "_tools/terminal"
        launcher.parent.mkdir()
        shutil.copy2(ROOT / "_tools/terminal", launcher)
        shutil.copy2(ROOT / "richy", self.fixture)
        self.assertEqual(subprocess.check_output([launcher, "skills"]), b"")
        (self.fixture / "richy").write_text("#!/bin/sh\nexit 17\n")
        self.assertEqual(subprocess.run([launcher, "skills"]).returncode, 17)

    def test_icm_architect(self):
        self.assertIn("links.py", self.guide)
        check = self.skill / "scripts/links.py"
        (self.fixture / "AGENTS.md").write_text("[Start](CONTEXT.md)\n")
        def validate():
            return subprocess.run([sys.executable, "-I", check, self.fixture], capture_output=True).returncode
        self.assertNotEqual(validate(), 0)
        (self.fixture / "CONTEXT.md").write_text("# Start here\n")
        self.assertEqual(validate(), 0)

    def test_diagnosing_bugs(self):
        command = shlex.split(re.search(r"\x60(\./richy [^\x60]+)\x60", self.guide)[1])
        self.assertEqual(command, ["./richy", "terminal-width"])
        # Missing compositor evidence must stay inconclusive.
        result = subprocess.run(command, cwd=ROOT, env={"PATH": "/nonexistent"}, capture_output=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["status"], "inconclusive")
        self.assertIsNone(json.loads(result.stdout)["fullWidth"])

    def test_omarchy(self):
        command = shlex.split(re.search(r"run \x60(\./richy check-launcher .+?)\x60", self.guide)[1])
        self.assertEqual(command[:2], ["./richy", "check-launcher"])
        path = self.fixture / "Example App.desktop"
        for extra, expected in [("", "clean"), ("Comment=Example\n", "diagnostics")]:
            path.write_text("[Desktop Entry]\nType=Application\nName=Example\nExec=example\n" + extra)
            run = subprocess.run([*command[:2], path], cwd=ROOT, capture_output=True)
            self.assertEqual(json.loads(run.stdout)["status"], expected)
