"""Exercise the public Windows setup in temporary homes and a simulated desktop."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from _tools.windows import main as windows
from tests import windows_signin_replay as replay


class WindowsSetup(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.home = Path(sandbox.name) / "Test user"
        self.home.mkdir()
        self.enterContext(patch.dict(os.environ, {"HOME": str(self.home), "PATH": "/usr/bin:/bin",
                         "XDG_CONFIG_HOME": str(self.home / ".config"), "XDG_DATA_HOME": str(self.home / ".local/share")}))
        self.target, self.units, self.apps, self.config = windows.locations()
        self.config.parent.mkdir(parents=True)
        self.original = b"-- Example desktop\n"
        self.config.write_bytes(self.original)
        self.flags = SimpleNamespace(action="setup", dry_run=False, login=False, pause=False, boost=False)
        self.enterContext(patch.object(windows, "COMPOSE", self.home / "system-compose"))
        self.enterContext(patch.object(windows, "SOCKET", self.home / "socket"))

    def simulated_host(self):
        self.enterContext(patch.object(windows, "check", return_value={
            "native_vm_detected": True, "shared_folder": True, "owner_config": True, "missing": []}))
        shim = self.home / "bin/systemctl"
        shim.parent.mkdir()
        shim.write_text('#!/bin/sh\necho "$*" >> "$HOME/services"\n[ "$2" != is-active ]\n')
        shim.chmod(0o700)
        os.environ["PATH"] = str(shim.parent) + ":/usr/bin:/bin"

    def cli(self, *args, ok=True):
        p = subprocess.run([ROOT / "richy", "windows", *args], capture_output=True, text=True, timeout=15)
        self.assertEqual(p.returncode == 0, ok, p.stdout + p.stderr)
        return json.loads(p.stdout) if ok else p.stderr

    def test_native_install_preserves_existing_disk(self):
        (self.home / ".windows").mkdir()
        self.assertIn("Existing Windows VM", self.cli("install", ok=False))
        self.assertFalse(self.target.exists())

    def test_empty_host_delegates_only_to_native_install(self):
        with patch.object(sys, "argv", ["windows", "install"]), patch.object(Path, "exists", return_value=True), \
                patch.object(os, "execvp", side_effect=SystemExit) as run, self.assertRaises(SystemExit):
            windows.main()
        run.assert_called_once_with("omarchy", ["omarchy", "windows", "vm", "install"])

    def test_staging_requires_share_and_protects_existing_data(self):
        self.assertIn("~/Windows", self.cli("guest", ok=False))
        (self.home / "Windows").mkdir()
        folder = Path(self.cli("guest")["folder"])
        self.assertEqual(self.cli("guest")["guest_check"], r"Z:\RichyTools\Check.cmd")
        self.assertEqual((folder / "Richy.cmd").read_bytes(), (windows.HERE / "guest/Richy.cmd").read_bytes())
        (folder / "Richy.cmd").write_text("local")
        self.assertIn("Keeping existing", self.cli("guest", ok=False))
        self.assertEqual((folder / "Richy.cmd").read_text(), "local")

    def test_install_refresh_and_remove(self):
        self.simulated_host()
        self.flags.dry_run = True
        self.assertTrue(windows.configure(self.flags)["dry_run"])
        self.assertFalse(self.target.exists())
        self.assertFalse((self.home / "services").exists())
        self.flags.dry_run = False
        self.flags.login = self.flags.boost = True
        windows.configure(self.flags)
        self.assertIn("enable " + windows.VIEWER, (self.home / "services").read_text())
        self.assertTrue((self.target / "boost").is_file())
        self.assertTrue(os.access(self.target / "bin/xfreerdp3", os.X_OK))
        self.flags.login = self.flags.boost = False
        windows.configure(self.flags)
        self.assertFalse((self.target / "boost").exists())
        self.assertEqual(self.config.read_text().count(windows.BLOCK), 1)
        self.flags.action = "remove"
        windows.configure(self.flags)
        self.assertEqual(self.config.read_bytes(), self.original)
        self.assertFalse((self.target / "launch").exists())
        self.assertFalse((self.units / windows.VIEWER).exists())
        self.assertFalse((self.apps / "richy-windows.desktop").exists())

    def test_collisions_and_edited_files_stop_before_writes(self):
        self.simulated_host()
        self.flags.pause = True
        with self.assertRaisesRegex(ValueError, "pause socket"):
            windows.configure(self.flags)
        self.flags.pause = False
        legacy = self.config.parent / "fakedows-vm.lua"
        legacy.touch()
        with self.assertRaisesRegex(ValueError, "custom VM"):
            windows.configure(self.flags)
        self.assertEqual(self.config.read_bytes(), self.original)
        legacy.unlink()
        windows.configure(self.flags)
        launcher = self.target / "launch"
        launcher.write_text("local changes")
        self.flags.action = "remove"
        with self.assertRaisesRegex(ValueError, "edited"):
            windows.configure(self.flags)
        self.assertEqual(launcher.read_text(), "local changes")
        self.assertTrue((self.target / "manifest.json").is_file())

    def test_paired_guest_gets_local_read_only_helper(self):
        (self.home / "Windows").mkdir()
        info = self.cli("test")
        case = self.home / "Windows/RichyUseTests" / info["case_id"]
        self.assertIn("Richy.cmd", (case / "test.cmd").read_text())
        self.assertEqual((case / "Richy.cmd").read_bytes(), (windows.HERE / "guest/Richy.cmd").read_bytes())
        self.assertNotIn((case / "fixture.txt").read_text(), (case / "request.txt").read_text())
        steps = (case / "request.txt").read_text()
        self.assertIn("Richy.cmd controls passed", steps)
        self.assertIn("same interactive desktop", steps)
        self.assertIn("Match the handle", steps)

    def test_signin_wake_and_power_saver_replay(self):
        # Dependency doubles keep the offline suite independent of GTK and a live display.
        with patch.dict(os.environ), patch.dict(sys.modules, {"gi": MagicMock(), "gi.repository": MagicMock()}), \
                redirect_stdout(StringIO()):
            replay.evaluate(windows.HERE / "viewer", check=True)

    def test_hidden_stock_viewer_does_not_pause(self):
        with patch.dict(os.environ, XDG_RUNTIME_DIR=str(self.home), HYPRLAND_INSTANCE_SIGNATURE="test"):
            state = runpy.run_path(str(windows.HERE / "viewer/workspace-pause.py"))["view_state"]
        win = {"class": "xfreerdp", "title": "Windows VM - Omarchy", "mapped": True, "pid": 42,
               "workspace": {"id": 5}}
        with patch.dict(state.__globals__, snapshot=lambda *_: [win], managed_viewer=lambda: None,
                        visible_workspaces=lambda: {1}):
            self.assertEqual(state(), "console")
        with patch.dict(state.__globals__, snapshot=lambda *_: [win], managed_viewer=lambda: win,
                        visible_workspaces=lambda: {1}):
            self.assertEqual(state(), "hidden")

    def test_shell_and_batch_sources(self):
        for file in ("viewer/launch", "viewer/branding/show-cover", "system/manage", "system/richyvm-vm-pause"):
            subprocess.run(["bash", "-n", windows.HERE / file], check=True)
        for name in ("Check.cmd", "Richy.cmd"):
            self.assertNotIn(b"\n", (windows.HERE / "guest" / name).read_bytes().replace(b"\r\n", b""))

    def test_memory_reclaim_needs_recent_guest_evidence(self):
        mod = runpy.run_path(str(windows.HERE / "system/memory.py"))
        mib = mod["MIB"]
        def target(free, stamp=95, actual=8192):
            stats = {"last-update": stamp, "stats": {"stat-available-memory": free * mib}}
            return mod["target"](actual, stats, 100)
        self.assertEqual(target(4096), 6144)
        self.assertEqual(target(7800), 4096)
        for invalid in (target(1199), target(9000), target(4096, 50), target(4096, 101),
                        target(2500, actual=4096)):
            self.assertIsNone(invalid)

    def test_pause_owns_only_the_original_container_and_restores_memory(self):
        system = windows.HERE / "system"
        binary = self.home / "docker"
        binary.write_text("""#!/bin/bash
echo "$*" >> "$HOME/operations"
shift 2
case "$1" in
    container) echo "$ID $STATE" ;;
    inspect) echo true ;;
    exec) cat >/dev/null; echo 8192 ;;
    pause|unpause) exit 0 ;;
    *) exit 2 ;;
esac
""")
        binary.chmod(0o700)
        helper = (system / "richyvm-vm-pause").read_text().replace("/usr/bin/docker", '"$HOME/docker"')
        helper = helper.replace("/usr/local/libexec/richyvm-memory.py", '"' + str(system / "memory.py") + '"')
        identity = "a" * 64
        def call(action, status, name):
            return subprocess.run(["bash", "-c", helper, "test", action],
                                   env=dict(os.environ, RUNTIME_DIRECTORY=str(self.home), ID=name, STATE=status),
                                   input="", capture_output=True, text=True, timeout=10, check=True).stdout
        self.assertEqual(call("hold", "paused", identity), "")
        self.assertFalse((self.home / "container").exists())
        self.assertEqual(call("hold", "running", identity), "P")
        call("release", "running", "b" * 64)
        record = (self.home / "operations").read_text()
        self.assertIn(" pause " + identity, record)
        self.assertIn(" unpause " + identity, record)
        self.assertIn(" -I - 8192", record)
        self.assertNotIn("b" * 64, record)

    def test_priority_uses_the_active_scope_only(self):
        script = (windows.HERE / "system/priority").read_text()
        script = script.replace("export PATH=/usr/bin:/bin", 'export PATH="$HOME/bin:/usr/bin:/bin"')
        script = script.replace("$EUID == 0", "1 == 1").replace("/usr/bin/docker", "docker")
        output = self.home / "operations"
        (self.home / "bin").mkdir()
        for name, body in {"docker": 'echo "$ID running"',
                           "systemctl": 'echo "$*" >> "$HOME/operations"; echo "$WEIGHT"'}.items():
            shell = self.home / "bin" / name
            shell.write_text("#!/bin/sh\n" + body + "\n")
            shell.chmod(0o700)
        def run(value):
            return subprocess.run(["bash", "-c", script, "test", "lower"],
                                  env=dict(os.environ, ID="c"*64, WEIGHT=value), capture_output=True)
        self.assertNotEqual(run("55").returncode, 0)
        self.assertNotIn("set-property", output.read_text())
        self.assertEqual(run("[not set]").returncode, 0)
        self.assertIn("set-property --runtime docker-" + "c"*64 + ".scope CPUWeight=20", output.read_text())
