"""Private Hub launcher boundaries. No real account or tmux server needed."""

import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "_tools"))
import hub_launch
import harness


class HubLauncher(unittest.TestCase):
    def test_explicit_toggle_is_private_and_reversible(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            subprocess.run(["git", "init", "-q", d], check=True)
            with (
                patch.object(hub_launch, "ROOT", root),
                patch.object(hub_launch, "mux", return_value=""),
                patch("sys.stdout", new=io.StringIO()),
            ):
                self.assertEqual(hub_launch.config(), {})
                hub_launch.configure()
                self.assertEqual(json.loads(hub_launch.preference().read_text()), {"enabled": True})
                self.assertTrue(hub_launch.config()["enabled"])
                hub_launch.configure(disable=True)
                self.assertFalse(hub_launch.config()["enabled"])
                self.assertFalse((root / ".git" / "richy-settings.json").exists())

    def test_interactive_resume_and_pipe_are_separate(self):
        with (
            patch.object(harness.connections, "read", return_value={}),
            patch.object(harness.connections, "review_settings", return_value={}),
            patch.object(harness.shutil, "which", return_value="/bin/codex"),
            patch.object(hub_launch, "config", return_value={"enabled": True}),
            patch.object(hub_launch, "browse", return_value="resume") as choose,
            patch("sys.stdin.isatty", return_value=True) as tty,
            patch("sys.stdout.isatty", return_value=True),
            patch.object(os, "execvpe") as execute,
        ):
            harness.launch()
            args = execute.call_args.args[1]
            self.assertEqual(args[:2], ["codex", "resume"])
            self.assertNotIn("--last", args)
            self.assertNotIn(harness.START, args)
            self.assertIn("workspace-write", args)
            choose.return_value = None
            execute.reset_mock()
            harness.launch()
            execute.assert_not_called()
            tty.return_value = False
            harness.launch()
            self.assertEqual(choose.call_count, 2)
            self.assertEqual(execute.call_args.args[1][-1], harness.START)

    def test_shortcut_never_overwrites_custom_key(self):
        def tmux(*args):
            return {"show-environment": "RICHY_ROOT=" + str(ROOT), "list-keys": "custom action"}[args[0]]

        with (
            patch.object(hub_launch, "mux", side_effect=tmux),
            patch.object(hub_launch, "config", return_value={"enabled": True}),
        ):
            self.assertEqual(hub_launch.sync_key(), "F9 already in use")

    def test_guarded_hub_targets_only_selected_project(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"CODEX_THREAD_ID": "unrelated"}):
            flags, env = hub_launch.protected_launch({"guarded_tools": True}, "claude", Path(d))
            self.assertNotIn("CODEX_THREAD_ID", env)
            self.assertNotIn("RICHY_CHAT_ID", env)
            self.assertNotIn("Bash", " ".join(flags))
            mcp = json.loads(flags[flags.index("--mcp-config") + 1])["mcpServers"]["richy"]
            self.assertIn(d, mcp["args"])
            self.assertIn("--worker", mcp["args"])

    def test_plain_terminal_uses_numbered_menu_for_explicit_hub(self):
        with (
            patch.object(sys, "argv", ["richy"]),
            patch.dict(os.environ, {"TERM": "dumb"}),
            patch("sys.stdin.isatty", return_value=True),
            patch("sys.stdout.isatty", return_value=True),
            patch.object(harness, "launch") as launch,
            patch.object(hub_launch, "load") as load,
        ):
            load.return_value = (unittest.mock.Mock(), unittest.mock.Mock())
            hub_launch.main()
            load.return_value[0].main.assert_called_once()
            launch.assert_not_called()

    def test_concurrent_toggle_reserves_one_window(self):
        import fcntl

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            subprocess.run(["git", "init", "-q", folder], check=True)
            pref = root / ".git" / "richy-hub.json"
            pref.write_text(json.dumps({"enabled": True, "path": folder}))
            with (
                patch.object(hub_launch, "ROOT", root),
                patch.object(hub_launch, "ours", return_value=True),
                patch.object(hub_launch, "mux", side_effect=["", "@7", ""]) as mux,
            ):
                with pref.open("rb") as held:
                    fcntl.flock(held, fcntl.LOCK_EX)
                    hub_launch.toggle()
                    mux.assert_not_called()
                hub_launch.toggle()
                self.assertEqual(mux.call_args_list[1].args[0], "new-window")
                self.assertIn("-P", mux.call_args_list[1].args)
                mux.assert_called_with("set-option", "-w", "-t", "@7", "@richy_picker", "yes")

    def isolated_terminal(self):
        """Always address a fresh socket, independent of any running Richy server."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        socket = str(Path(directory.name) / "test.sock")

        def mux(*args):
            result = subprocess.run(
                ["tmux", "-S", socket, "-f", str(ROOT / "_tools/tmux.conf"), *args],
                capture_output=True, text=True, timeout=5,
            )
            return result.stdout.rstrip("\n") if not result.returncode else ""

        self.addCleanup(mux, "kill-server")
        self.assertEqual(
            mux("new-session", "-dP", "-F", "#{session_name}", "-s", "richy", "-x", "88",
                "-e", f"RICHY_ROOT={ROOT}", "sleep", "120"),
            "richy",
        )
        self.enterContext(patch.object(hub_launch, "mux", side_effect=mux))
        self.enterContext(patch.object(hub_launch, "config", return_value={"enabled": True}))
        return mux

    def test_status_hints_fit_terminal(self):
        mux = self.isolated_terminal()
        mux("set-option", "status-right", " F9  Hub   |   F8  Speak   |   Enter  Send ")
        self.assertEqual(hub_launch.sync_key(), "F9")
        for width in (167, 88, 55, 36, 21):
            mux("resize-window", "-x", str(width))
            full = mux("display-message", "-p", "#{T:status-right}")
            shown = mux("display-message", "-p", "#{T;=/#{status-right-length}:status-right}")
            self.assertEqual(shown, full)
            self.assertRegex(shown, r"F9 +Hub")
            self.assertLessEqual(len(shown) + 12, width)  # Leave space for Richy and a window name.
            if width >= 55:
                self.assertRegex(shown, r"Enter +Send")
                self.assertRegex(shown, r"F8 +Speak")

    def test_extra_right_is_scoped_to_the_codex_composer(self):
        mux = self.isolated_terminal()
        self.assertEqual(hub_launch.sync_key(), "F9")
        right = mux("list-keys", "-T", "root", "Right")
        self.assertIn("if-shell", right)
        self.assertIn("send-keys Right", right)
        self.assertIn("send-keys C-x o", right)
        self.assertNotIn("Enter", right)
        self.assertFalse(mux("list-keys", "-T", "root", "Left"))
        with patch.object(hub_launch, "config", return_value={"enabled": False}):
            self.assertEqual(hub_launch.sync_key(), "inactive")
            self.assertFalse(mux("list-keys", "-T", "root", "Right"))
            self.assertEqual(mux("show-options", "-A", "-v", "status-right"), hub_launch.NORMAL)

    def test_custom_right_and_status_survive_sync(self):
        mux = self.isolated_terminal()
        mux("bind-key", "-n", "Right", "display-message", "custom")
        mux("set-option", "status-right", "custom")
        for enabled in (True, False):
            with patch.object(hub_launch, "config", return_value={"enabled": enabled}):
                hub_launch.sync_key()
            self.assertIn("custom", mux("list-keys", "-T", "root", "Right"))
            self.assertEqual(mux("show-options", "-A", "-v", "status-right"), "custom")

    def test_right_requires_a_matching_live_prompt(self):
        import time

        mux = self.isolated_terminal()
        # The fixture uses a Python process, never a signed-in Codex client.
        height = int(mux("display-message", "-p", "#{pane_height}"))
        header = "  Command Center  by Project        │"
        prompt = " " * 36 + "│ › Ask Codex to do anything"
        footer = "  ^x a focus Command Center         │"
        check = hub_launch.right_condition()
        fixture = check.replace("#{pane_current_command}", "codex")

        def render(line=prompt, bottom=footer, cursor=41):
            screen = (
                "\033[?1049h\033[2J\033[H" + header
                + "\033[10;1H" + line + f"\033[{height};1H" + bottom
                + f"\033[10;{cursor}H"
            )
            code = f"import time; print({screen!r}, end='', flush=True); time.sleep(60)"
            mux("new-window", "-n", "input", sys.executable, "-c", code)
            for _ in range(80):
                if mux("display-message", "-p", "#{alternate_on}") == "1":
                    break
                time.sleep(0.01)
            self.assertEqual(mux("display-message", "-p", "#{alternate_on}"), "1")
            self.assertEqual(mux("display-message", "-p", check), "0")
            return mux("display-message", "-p", fixture)

        self.assertEqual(render(), "1")
        self.assertEqual(render(line=prompt.replace("Ask Codex to do anything", "A draft")), "0")
        self.assertEqual(render(bottom="  ? help · esc back"), "0")
        self.assertEqual(render(cursor=42), "0")
        self.assertEqual(render(line=prompt + "  │ Side conversation"), "0")
