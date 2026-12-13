import importlib.util
import json
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "tests/by_use/windows.py"
spec = importlib.util.spec_from_file_location("windows_use", SCRIPT)
windows_use = importlib.util.module_from_spec(spec)
spec.loader.exec_module(windows_use)


class WindowsUseTest(unittest.TestCase):
    def test_staged_guest_requests_automatic_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with patch.object(windows_use, "SHARE", base / "shared"), patch.object(windows_use, "RECEIPTS", base / "private"):
                out = StringIO()
                with redirect_stdout(out):
                    windows_use.send(SimpleNamespace(task="navigation", steps="Observe Notepad", fixture=None, expect=None))
                stage = base / "shared" / json.loads(out.getvalue())["case_id"]
                script = (stage / "test.cmd").read_text()
                calls = [line for line in script.splitlines() if " <request.txt" in line]
                self.assertEqual(len(calls), 1)
                self.assertIn('"%cli%" exec --approve-for-me ', calls[0])
                for flag in ("--ask-for-approval", "--sandbox", "--dangerously", "--yolo"):
                    self.assertNotIn(flag, calls[0])
                self.assertIn("--output-schema result-schema.json", calls[0])

    def test_guest_report_is_matched_to_case_and_host_expectation(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with patch.object(windows_use, "SHARE", base / "shared"), patch.object(windows_use, "RECEIPTS", base / "private"):
                out = StringIO()
                with redirect_stdout(out):
                    windows_use.send(SimpleNamespace(task="test", steps="Observe the app", fixture=None, expect="corrected"))
                case = json.loads(out.getvalue())["case_id"]
                folder = base / "shared" / case
                self.assertNotIn("corrected", (folder / "request.txt").read_text())
                args = SimpleNamespace(case=case, wait=0)
                with redirect_stdout(StringIO()):
                    self.assertEqual(windows_use.collect(args), 3)
                    path = folder / "result.json"
                    report = {"case_id": case, "status": "pass", "actions": ["Used the app"], "observation": "old"}
                    path.write_text(json.dumps(report))
                    self.assertEqual(windows_use.collect(args), 1)
                    path.write_text(json.dumps(dict(report, observation="corrected")))
                    self.assertEqual(windows_use.collect(args), 0)
                    path.write_text(json.dumps(dict(report, status="blocked")))
                    self.assertEqual(windows_use.collect(args), 2)
                    path.write_text(json.dumps(dict(report, status="blocked", observation="",
                                                    actions=["Access denied before opening the guest app"])))
                    self.assertEqual(windows_use.collect(args), 2)
                    path.write_text(json.dumps(dict(report, observation="")))
                    with self.assertRaises(ValueError):
                        windows_use.collect(args)
                    path.write_text(json.dumps(dict(report, case_id="another-case")))
                    with self.assertRaises(ValueError):
                        windows_use.collect(args)
