import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from _tools import terminal_width as width


def window(**changes):
    # Example horizontal geometry in hyprctl's native two-axis format.
    return {"class": "org.richy.Terminal.Startup", "mapped": True, "hidden": False,
            "workspace": {"id": 1}, "monitor": 0, "at": [0, 30], "size": [1280, 651], **changes}


def monitor(**changes):
    return {"id": 0, "name": "eDP-1", "x": 0, "width": 1920, "height": 1080,
            "scale": 1.5, "transform": 0, "reserved": [0, 0, 0, 39], **changes}


class TerminalWidth(unittest.TestCase):
    def test_first_trace(self):
        result = width.measure([window()], [monitor()])
        self.assertEqual(result["status"], "measured")
        self.assertEqual(result["scope"], "Current desktop session")
        self.assertEqual((result["workspace"], result["monitor"], result["leftLogicalPx"],
                          result["terminalWidthLogicalPx"], result["displayWidthLogicalPx"],
                          result["fullWidth"]), (1, "eDP-1", 0, 1280, 1280, True))

    def test_edges_at_various_scales_and_display_origins(self):
        for scale, pixels, origin, x, size, expected_width, full in [
            (1, 1280, 0, 0, 1100, 1280, False),
            (1.25, 2560, -2048, -2048, 2048, 2048, True),
            (1.5, 1920, 1280, 1285, 1280, 1280, False),
            (2, 1365, 0, 0, 683, 683, True),
            (2, 3840, -1920, -1930, 1940, 1920, False),
        ]:
            with self.subTest(scale=scale, pixels=pixels):
                out = width.measure([window(at=[x, 30], size=[size, 700])],
                                    [monitor(x=origin, width=pixels, scale=scale)])
                self.assertEqual(out["displayWidthLogicalPx"], expected_width)
                self.assertIs(out["fullWidth"], full)
                self.assertIs(out["fillsUsableWidth"], full)

    def test_rotations_and_side_reservations(self):
        for transform in range(8):
            logical = 720 if transform % 2 else 1280
            with self.subTest(transform=transform):
                data = [monitor(x=-400, transform=transform, reserved=[20, 15, 10, 0])]
                full = width.measure([window(at=[-400, 20], size=[logical, 500])], data)
                self.assertTrue(full["fullWidth"])
                self.assertFalse(full["fillsUsableWidth"])
                reserved = width.measure([window(at=[-380, 20], size=[logical-30, 500])], data)
                self.assertFalse(reserved["fullWidth"])
                self.assertTrue(reserved["fillsUsableWidth"])

    def test_selects_by_class_workspace_visibility_and_output_id(self):
        distractors = [window(**{"class": "other"}), window(workspace={"id": 2}),
                       window(hidden=True), window(mapped=False)]
        chosen = window(monitor=7)
        result = width.measure([*distractors, chosen], [monitor(), monitor(id=7, name="external")])
        self.assertEqual(result["monitor"], "external")
        self.assertTrue(result["fullWidth"])

    def test_incomplete_evidence_leaves_verdict_open(self):
        for clients, monitors, reason in [
            ([], [monitor()], "window_missing"),
            ([window(workspace={"id": 3}), window(hidden=True)], [monitor()], "window_missing"),
            ([window(), window()], [monitor()], "multiple_windows"),
            ([window()], [monitor(id=9)], "monitor_missing"),
            ([window()], [monitor(), monitor()], "multiple_monitors"),
            ([window(size=[])], [monitor()], "invalid_geometry"),
            ([window(mapped="false")], [monitor()], "invalid_geometry"),
            ([window()], [monitor(scale=0)], "invalid_geometry"),
            ([window()], [monitor(scale=float("nan"))], "invalid_geometry"),
            ([window()], [monitor(transform=8)], "invalid_geometry"),
            ([window()], [monitor(reserved=[1200, 0, 100, 0])], "invalid_geometry"),
            ({"unavailable": True}, [monitor()], "invalid_geometry"),
        ]:
            with self.subTest(reason=reason, monitors=monitors):
                result = width.measure(clients, monitors)
                self.assertEqual(result["reason"], reason)
                self.assertIsNone(result["fullWidth"])
                self.assertIsNone(result["fillsUsableWidth"])
        self.assertEqual(width.measure([window(workspace={"id": 3})], [])["mappedWorkspaces"], [3])

    def test_cli_one_invocation_uses_two_read_only_queries(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "clients").write_text(json.dumps([window(size=[1200, 651])]))
            (path / "monitors").write_text(json.dumps([monitor()]))
            command = path / "hyprctl"
            command.write_text('#!/bin/sh\necho "$*" >> "$FIXTURES/calls"\nexec /bin/cat "$FIXTURES/$2"\n')
            command.chmod(0o700)

            def invoke():
                process = subprocess.run([ROOT / "richy", "terminal-width"], capture_output=True,
                                         env={**os.environ, "PATH": directory, "FIXTURES": directory})
                return process.returncode, json.loads(process.stdout)

            code, measured = invoke()
            self.assertEqual(code, 0)
            self.assertIs(measured["fullWidth"], False)
            self.assertEqual((path / "calls").read_text().splitlines(), ["-j clients", "-j monitors"])
            (path / "monitors").write_text("broken")
            code, failed = invoke()
            self.assertEqual((code, failed["reason"], failed["query"]), (1, "query_failed", "monitors"))
            command.write_text("#!/bin/sh\nexit 7\n")
            code, failed = invoke()
            self.assertEqual((code, failed["query"], failed["exitCode"]), (1, "clients", 7))
            command.unlink()
            code, failed = invoke()
            self.assertEqual((code, failed["error"], failed["fullWidth"]), (1, "FileNotFoundError", None))

    def test_timeout_is_inconclusive(self):
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("hyprctl", 5)), \
                patch("builtins.print") as printed:
            self.assertEqual(width.main(), 1)
            self.assertEqual(json.loads(printed.call_args.args[0])["error"], "TimeoutExpired")


if __name__ == "__main__":
    unittest.main()
