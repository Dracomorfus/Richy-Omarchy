import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


RICHY = Path(__file__).resolve().parents[1] / "richy"


@unittest.skipUnless(shutil.which("desktop-file-validate"), "requires desktop-file-utils")
class LauncherCheckTest(unittest.TestCase):
    def test_warning_is_actionable_even_when_native_validation_succeeds(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "Work Mail.desktop"
            entry = "[Desktop Entry]\nType=Application\nName=Work Mail\nExec=example\n"
            path.write_text(entry + "Comment=Work Mail\n")
            native = subprocess.run(["desktop-file-validate", path], capture_output=True)
            self.assertEqual(native.returncode, 0)
            self.assertIn(b"warning:", native.stdout)
            check = subprocess.run([RICHY, "check-launcher", path], capture_output=True)
            self.assertEqual(check.returncode, 1)
            self.assertEqual(json.loads(check.stdout)["status"], "diagnostics")
            path.write_text(entry)
            check = subprocess.run([RICHY, "check-launcher", path], capture_output=True)
            self.assertEqual(check.returncode, 0)
            self.assertEqual(json.loads(check.stdout), {"status": "clean", "messages": []})
