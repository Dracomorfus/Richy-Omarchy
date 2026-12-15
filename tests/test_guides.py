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

    def test_web_designer(self):
        command = next(shlex.split(line) for line in self.guide.splitlines() if line.startswith("node "))
        self.assertEqual((ROOT / command[1]).resolve(strict=True), self.skill / "scripts/check-flow.mjs")
        self.assertEqual(command[2:], ["demo", "Save trail", "Trail saved"])
        demo = (self.skill / "scripts/demo.html").read_text()
        for text in command[-2:]:
            self.assertIn(text, demo)
        # Reject invalid targets before importing Playwright or opening a browser.
        for url in ("https://example.org", "file:///demo.html", "http://user@localhost"):
            with self.subTest(url=url):
                result = subprocess.run([*command[:2], url, *command[-2:]], cwd=ROOT,
                                        capture_output=True, text=True, timeout=10)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Use a local development server", result.stderr)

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

    def test_richy_navigation(self):
        phone = self.skill.parent / "richy-phone/SKILL.md"
        targets = re.findall(r"\[Richy Phone\]\(([^)]+)\)", self.guide)
        self.assertTrue(targets)
        for link in targets:
            self.assertEqual((self.skill / link).resolve(strict=True), phone)
        status = shlex.split(re.search(r"`(\./richy phone status)`", self.guide)[1])
        result = subprocess.check_output(status, cwd=ROOT, env={"XDG_DATA_HOME": str(self.fixture)})
        self.assertEqual(json.loads(result), {"state": "uninstalled"})

    def test_richy_phone(self):
        """Exercise the documented CLI selectors on a small Settings hierarchy."""
        import contextlib
        import io
        import runpy
        from unittest.mock import patch

        commands = [
            shlex.split(line)[2:] for line in self.guide.splitlines() if line.startswith("./richy phone ")
        ]
        actions = [cmd for cmd in commands if cmd[0] in ("select", "expect")]
        self.assertEqual([cmd[0] for cmd in actions], ["select", "expect", "expect", "expect"])
        package = "com.android.settings"
        focus = "mCurrentFocus=Window{a42 u0 com.android.settings/.Settings}"

        def item(label, resource):
            return (
                f'<hierarchy><node package="{package}" enabled="true" clickable="true" '
                f'text="{label}" resource-id="{resource}" bounds="[24,80][84,120]"/></hierarchy>'
            )

        screens = [
            item("Network &amp; internet", "android:id/title"),
            item("Network &amp; internet", "com.android.settings:id/collapsing_toolbar"),
            item("Airplane mode", "android:id/title"),
            item("Search Settings", "com.android.settings:id/search_bar_title"),
        ]
        with patch.object(sys, "path", [str(ROOT / "_tools/phone"), *sys.path]), patch.dict(sys.modules):
            import android
            import web

            cli = runpy.run_path(str(ROOT / "_tools/phone/main.py"))["main"]

            def run(cmd):
                out = io.StringIO()
                with (
                    patch.object(sys, "argv", ["phone", *cmd]),
                    patch("os.umask"),
                    contextlib.redirect_stdout(out),
                ):
                    self.assertIsNone(cli())
                return json.loads(out.getvalue())

            with (
                patch.object(android, "ready", return_value={"state": "ready"}),
                patch.object(android, "display_state", return_value=focus),
                patch.object(android, "adb", side_effect=screens),
                patch.object(android, "input_event") as send,
            ):
                self.assertEqual(run(actions[0])["sent"], "select")
                send.assert_called_once_with("tap", [54, 100])
                for cmd in actions[1:]:
                    self.assertTrue(run(cmd)["matched"])
            web_cmd = next(cmd for cmd in commands if cmd[0] == "web" and "--tap-button" in cmd)
            with patch.object(web, "Browser") as factory, patch.object(web, "screenshot", return_value={}):
                request = factory.return_value.request
                request.return_value = (
                    b"image",
                    {"layout": 360, "width": 360, "viewport": 360, "touch": True},
                )
                self.assertTrue(run(web_cmd)["passed"])
                self.assertEqual(
                    [(c.args[0], c.kwargs) for c in request.call_args_list],
                    [
                        ("new", {"url": "demo", "profile": "compact", "landscape": False}),
                        ("tap-button", {"name": "Save trail"}),
                        ("expect-text", {"text": "Trail saved"}),
                    ],
                )
