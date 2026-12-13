import base64
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.by_use import workflow


class TestUseWorkflow(unittest.TestCase):
    def test_android_waits_for_the_app_without_repeating_the_tap(self):
        args = workflow.parse(
            ["run", "android", "--package", "test.app", "--select", "Open", "--expect-label", "Ready"]
        )
        with (
            patch.object(workflow.android, "test_device", return_value=nullcontext("started")),
            patch.object(workflow.android, "open_app"),
            patch.object(
                workflow.android,
                "display_state",
                side_effect=[
                    "mCurrentFocus=null",
                    "mCurrentFocus=Window{cc u0 test.app/.Main}",
                    "mCurrentFocus=Window{cc u0 test.app/.Main}",
                    "mCurrentFocus=Window{cc u0 test.app/.Main}",
                    "mCurrentFocus=Window{cc u0 test.app/.Next}",
                    "mCurrentFocus=Window{cc u0 test.app/.Next}",
                ],
            ),
            patch.object(workflow.android, "identify"),
            patch.object(workflow.time, "sleep"),
            patch.object(
                workflow.controls, "operate", side_effect=[{"sent": "select"}, {"matched": True}]
            ) as control,
            patch.object(workflow.controls, "window", return_value="window"),
            patch.object(workflow.android, "frame", return_value=b"image"),
            patch.object(workflow, "screenshot", return_value={"path": "example.png"}),
        ):
            self.assertEqual(workflow.android_case(args)["status"], "pass")
            self.assertGreaterEqual(workflow.android.display_state.call_count, 3)
            self.assertEqual([c.args[0] for c in control.call_args_list], ["select", "expect"])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        for obj, key, path in [
            (workflow, "RUNS", "runs"),
            (workflow.windows, "RECEIPTS", "receipts"),
            (workflow.windows, "SHARE", "shared"),
        ]:
            p = patch.object(obj, key, self.base / path)
            p.start()
            self.addCleanup(p.stop)

    def invoke(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch("os.umask"):
            result = workflow.main(list(argv))
        return result, json.loads(out.getvalue())

    def test_combined_run_waits_for_verified_guest_and_never_replays_input(self):
        case = str(uuid4())
        guest = {"case_id": case, "status": "pending"}
        workflow.windows.RECEIPTS.mkdir()
        folder = workflow.windows.SHARE / case
        folder.mkdir(parents=True)
        value = "Richy-123456789abc"
        receipt = {"task": workflow.navigation.task(), "expected": value}
        (workflow.windows.RECEIPTS / (case + ".json")).write_text(json.dumps(receipt))
        with (
            patch.object(workflow, "windows_case", return_value=guest) as stage,
            patch.object(workflow, "android_case", return_value={"status": "pass"}) as mobile,
            patch.object(workflow, "mobile_web", return_value={"status": "pass"}) as web,
        ):
            code, run = self.invoke("run", "all")
            self.assertEqual(code, 3)
            self.assertEqual(set(run["results"]), {"android", "windows", "web"})
            run_id = run["run_id"]
            path = workflow.RUNS / (run_id + ".json")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn(value, path.read_text())
            self.assertEqual(self.invoke("collect", run_id)[0], 3)
            result = {
                "case_id": case,
                "status": "pass",
                "actions": ["Explorer", "Richy.cmd controls passed", "Notepad visible document"],
                "observation": value,
            }
            (folder / "result.json").write_text(json.dumps(result))
            code, job = self.invoke("collect", run_id)
            self.assertEqual((code, job["status"]), (0, "pass"))
            self.assertEqual(self.invoke("collect", run_id)[0], 0)
            stage.assert_called_once()
            mobile.assert_called_once()
            web.assert_called_once()

    def test_unverified_guest_is_blocked_and_partial_success_cannot_pass(self):
        case = str(uuid4())
        with patch.object(workflow, "windows_case", return_value={"case_id": case, "status": "pending"}):
            _, run = self.invoke("run", "windows")
        workflow.windows.RECEIPTS.mkdir()
        folder = workflow.windows.SHARE / case
        folder.mkdir(parents=True)
        (workflow.windows.RECEIPTS / (case + ".json")).write_text(
            json.dumps({"task": workflow.navigation.task(), "expected": "Richy-000000000000"})
        )
        (folder / "result.json").write_text(
            json.dumps(
                {
                    "case_id": case,
                    "status": "pass",
                    "actions": ["read a file"],
                    "observation": "Richy-000000000000",
                }
            )
        )
        self.assertEqual(self.invoke("collect", run["run_id"])[0], 2)
        self.assertEqual(
            workflow.verdict({"target": "all", "results": {"android": {"status": "pass"}}}), "blocked"
        )

    def test_missing_android_does_not_skip_web_or_windows(self):
        with (
            patch.object(workflow, "android_case", side_effect=workflow.PhoneError("No KVM")),
            patch.object(workflow, "mobile_web", return_value={"status": "pass"}),
            patch.object(workflow, "windows_case", return_value={"status": "pending"}),
        ):
            code, run = self.invoke("run", "all")
            self.assertEqual(code, 2)
            self.assertEqual(
                [run["results"][k]["status"] for k in ("android", "web", "windows")],
                ["blocked", "pass", "pending"],
            )

    def test_guest_legacy_send_collect_uses_case_id_and_private_expectation(self):
        _, receipt = self.invoke(
            "send", "--task", "case", "--steps", "Observe Notepad", "--expect", "host value"
        )
        case = receipt["case_id"]
        self.assertEqual(self.invoke("collect", case)[0], 3)
        job = workflow.windows.SHARE / case
        self.assertNotIn("host value", (job / "request.txt").read_text())
        (job / "result.json").write_text(
            json.dumps({"case_id": case, "status": "pass", "observation": "other", "actions": ["Notepad"]})
        )
        self.assertEqual(self.invoke("collect", case)[0], 1)

    def test_real_entry_rejects_missing_or_unsafe_inputs_before_boot(self):
        for args in (
            ["android", "--package", "test.app"],
            ["web", "--url", "file:///tmp/x"],
            ["all", "--select", "Next"],
            ["all", "--tap-button", "Next", "--url", "demo"],
        ):
            proc = subprocess.run(
                [ROOT / "richy", "test-use", "run", *args],
                env={**os.environ, "HOME": str(self.base), "XDG_DATA_HOME": str(self.base)},
                capture_output=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 2)
        self.assertFalse((self.base / "Windows").exists())

    def test_existing_device_is_opt_in_and_never_stopped(self):
        a = workflow.android
        with (
            patch.object(a, "state", return_value={"state": "ready", "profile": "phone"}),
            patch.object(a, "stop") as stop,
        ):
            for profile, allow in [("phone", False), ("compact", True)]:
                with self.assertRaises(workflow.PhoneError), a.test_device(profile, allow):
                    self.fail("unexpected access")
            with a.test_device("phone", True) as ownership:
                self.assertEqual(ownership, "reused")
            stop.assert_not_called()

    def test_test_device_cleans_up_on_failure(self):
        a = workflow.android
        child = unittest.mock.Mock()
        child.poll.side_effect = [None, None, 0]

        def boot(profile, window, timeout, gpu, owned):
            owned.append(child)

        with (
            patch.object(
                a, "state", side_effect=[{"state": "stopped"}, {"profile": "phone", "state": "ready"}]
            ),
            patch.object(a, "_start", side_effect=boot),
            patch.object(a, "stop") as stop,
        ):
            with self.assertRaisesRegex(workflow.PhoneError, "failed"), a.test_device("phone", boost=False):
                raise workflow.PhoneError("failed")
            stop.assert_called_once()
            child.wait.assert_called_once()
            child.terminate.assert_not_called()

    def test_failed_boot_with_unreachable_adb_reaps_only_the_owned_process(self):
        a = workflow.android
        child = unittest.mock.Mock()
        child.poll.return_value = None

        def boot(profile, window, timeout, gpu, owned):
            owned.append(child)
            raise workflow.PhoneError("Boot not confirmed")

        with (
            patch.object(a, "state", side_effect=[{"state": "stopped"}, workflow.PhoneError("ADB gone")]),
            patch.object(a, "_start", side_effect=boot),
            patch.object(a, "stop") as stop,
        ):
            with (
                self.assertRaisesRegex(workflow.PhoneError, "Boot not confirmed"),
                a.test_device("phone", boost=False),
            ):
                self.fail("Boot unexpectedly succeeded")
            stop.assert_not_called()
            child.terminate.assert_called_once()
            child.wait.assert_called_once()

    def test_no_display_and_temporary_power_hold_cleanup(self):
        perf = workflow.android.performance
        with patch.dict(os.environ, {"DISPLAY": ""}):
            self.assertEqual(perf.graphics("host"), "software")
        with (
            patch.object(perf.shutil, "which", return_value="/bin/powerprofilesctl"),
            patch.object(perf.subprocess, "check_output", return_value=b"power-saver\n"),
            patch.object(perf.subprocess, "Popen") as launch,
        ):
            with perf.boost(False):
                launch.assert_not_called()
            with self.assertRaises(RuntimeError), perf.boost(True):
                raise RuntimeError()
            launch.return_value.stdin.close.assert_called_once()
            self.assertIn("90", launch.call_args.args[0])
            self.assertNotIn("set", launch.call_args.args[0])

    def test_guest_failure_preserves_failure_when_no_text_was_visible(self):
        _, receipt = self.invoke(
            "send", "--task", "case", "--steps", "Read the page", "--expect", "host value"
        )
        case = receipt["case_id"]
        path = workflow.windows.SHARE / case / "result.json"
        path.write_text(
            json.dumps(
                {
                    "case_id": case,
                    "status": "fail",
                    "observation": "",
                    "actions": ["Could not locate the new Explorer window"],
                }
            )
        )
        self.assertEqual(self.invoke("collect", case)[0], 1)

    def test_preview_throttles_only_in_background(self):
        due = workflow.android.performance.refresh_due
        self.assertTrue(due(True, True, 1, 1.6))
        self.assertFalse(due(False, True, 1, 1.6))
        self.assertTrue(due(False, True, 1, 6))
        self.assertFalse(due(False, False, 1, 60))

    def test_failed_assertion_differs_from_blocked_infrastructure(self):
        for err, code in [
            (workflow.ExpectationFailed("No match"), 1),
            (workflow.PhoneError("Missing browser"), 2),
        ]:
            with patch.object(workflow, "mobile_web", side_effect=err):
                self.assertEqual(self.invoke("run", "web")[0], code)

    def test_live_phone_verifier_requires_proof_and_emits_only_status(self):
        from tests.evals import regress

        folder = self.base / ".richy-runtime/phone"
        folder.mkdir(parents=True)
        path = folder / "proof.png"
        proof = {
            "passed": True,
            "matched": True,
            "tapped": True,
            "touch": True,
            "status": "pass",
            "screenshot": {"path": str(path), "width": 1, "height": 1},
        }
        report = {"target": "web", "status": "pass", "results": {"web": proof}}
        with patch.object(regress, "ROOT", self.base), patch.object(regress.subprocess, "run") as command:
            command.return_value = subprocess.CompletedProcess([], 0, stdout=json.dumps(report))
            self.assertEqual(regress.live_phone("web"), {"status": "unverified"})
            image = base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
            )
            path.write_bytes(image[:24])
            self.assertEqual(regress.live_phone("web"), {"status": "unverified"})
            path.write_bytes(image)
            self.assertEqual(regress.live_phone("web"), {"status": "pass"})
            proof["tapped"] = False
            command.return_value.stdout = json.dumps(report)
            self.assertEqual(regress.live_phone("web"), {"status": "unverified"})

    def test_live_phone_flag_is_excluded_from_offline_replay(self):
        from tests.evals import regress

        with (
            patch.object(sys, "argv", ["regress", "--offline", "--phone"]),
            contextlib.redirect_stderr(io.StringIO()),
            patch.object(regress, "live_phone") as live,
            self.assertRaises(SystemExit),
        ):
            regress.main()
        live.assert_not_called()
