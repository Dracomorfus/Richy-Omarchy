"""Exercise both provisioning paths without invoking a live installer."""
from pathlib import Path
import json
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import call, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "_tools"))
import vm
sys.path.pop(0)


class Provision(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(StringIO()))

    def test_plan_without_installs(self):
        data = json.loads(subprocess.check_output([ROOT / "richy", "vm", "plan"]))
        self.assertEqual(set(data["blocked"]), {"android", "windows"})
        self.assertIn("available_mib", data["host"])

    def test_host_headroom(self):
        size = vm.performance.budgets
        self.assertIsNone(size(2, 65536, 50000)["android"])
        self.assertIsNone(size(12, 65536, 3000)["android"])
        self.assertIsNone(size(4, 8192, 5000)["windows"])
        self.assertEqual(size(4, 8192, 4096)["android"], dict(cores=2, ram_mib=2048))
        self.assertFalse(size(8, 32000, 16000)["simultaneous"])
        self.assertTrue(size(16, 64000, 32000)["simultaneous"])

    def test_low_disk_and_no_kvm(self):
        with patch.object(vm, "run", side_effect=[dict(android=False, sdk="/tmp", kvm=False),
                dict(native_vm_detected=False, missing=["/dev/kvm"])]), patch.object(vm, "space", return_value=1):
            plan = vm.inspect()
        for guest in ("windows", "android"):
            self.assertGreaterEqual(len(plan["blocked"][guest]), 2)
            with patch.object(vm, "inspect", return_value=plan), self.assertRaises(ValueError):
                vm.guide(guest, lambda prompt: True)

    def flow(self, guest, installed, approve):
        plan = vm.performance.budgets(8, 32000, 16000)
        plan.update(installed={guest: installed}, blocked={guest: []})
        status = dict(native_vm_detected=True, owner_config=True, shared_folder=True,
                      missing=[], installed=False, guest_tools=False, android=True)
        with patch.object(vm, "inspect", return_value=plan), patch.object(vm, "run", return_value=status) as run:
            vm.guide(guest, lambda prompt: approve)
        return run.call_args_list

    def test_reuse_vm_and_preview_before_install(self):
        calls = self.flow("windows", True, True)
        self.assertNotIn(call("windows", "install"), calls)
        self.assertEqual(calls[1:3], [call("windows", "setup", "--dry-run", "--pause", "--boost"),
                                      call("windows", "setup", "--pause", "--boost")])
        self.assertEqual(calls[-1], call("windows", "guest"))

    def test_native_windows_opt_in(self):
        self.assertFalse(self.flow("windows", False, False))
        self.assertEqual(self.flow("windows", False, True)[0], call("windows", "install"))

    def test_android_keeps_license_prompt_and_test_ownership(self):
        self.assertFalse(self.flow("android", False, False))
        self.assertFalse(self.flow("android", True, False))
        calls = self.flow("android", False, True)
        self.assertEqual(calls[0], call("phone", "setup", "android"))
        self.assertEqual(calls[-1], call("test-use", "run", "android"))
