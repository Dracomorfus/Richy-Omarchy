"""Controlled Richy Phone checks. No adb connection, browser or personal device is used."""

import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "_tools/phone"))
import android
import controls
import core
import provision
import web

sys.path.pop(0)


class Phone(unittest.TestCase):
    def test_close_before_launch_cancels_without_starting_android(self):
        with (
            tempfile.TemporaryDirectory() as home,
            patch.object(android, "HOME", Path(home)),
            patch.object(android, "dependencies", return_value={"android": True, "kvm": True}),
            patch.object(android, "state", return_value={"state": "stopped"}),
            patch.object(android.subprocess, "Popen") as launch,
        ):
            with self.assertRaisesRegex(core.PhoneError, "cancelled"), android.test_device(
                "phone", use_running=True, boost=False, cancelled=lambda: True
            ):
                self.fail("Unexpected launch")
            launch.assert_not_called()

    def test_phone_close_does_not_stop_a_reused_device(self):
        with patch.object(android, "state", return_value={"state": "ready", "profile": "phone"}), \
                patch.object(android, "stop") as stop:
            with android.test_device("phone", use_running=True, cancelled=lambda: False) as owner:
                self.assertEqual(owner, "reused")
            stop.assert_not_called()

    def test_settings_requires_accessible_foreground(self):
        displays = "mFocusedApp=ActivityRecord{0 com.android.settings/.Settings}\n"
        modal = "mCurrentFocus=Window{42 u0 Application Not Responding: com.android.systemui}"
        self.assertFalse(android.focused(displays + modal, "com.android.settings"))
        self.assertFalse(android.focused(displays, "com.android.settings"))
        self.assertFalse(
            android.focused(
                "mCurrentFocus=Window{42 u0 com.android.settings/com.android.settings.FallbackHome}"
            )
        )
        self.assertTrue(
            android.focused(
                displays + "mCurrentFocus=Window{42 u0 com.android.settings/.Settings}",
                "com.android.settings",
            )
        )

    def test_cli_profiles(self):
        profiles = subprocess.check_output([ROOT / "richy", "phone", "profiles"], text=True)
        self.assertEqual(json.loads(profiles), core.PROFILES)
        self.assertEqual(list(core.PROFILES), ["compact", "phone", "large", "tablet"])
        for spec in core.PROFILES.values():
            self.assertLess(spec["width"], spec["height"])
            self.assertGreaterEqual(spec["scale"], 1)

    def test_first_install_needs_consent_before_network(self):
        with (
            patch.object(provision, "dependencies", return_value={"android": False}),
            patch.object(provision.platform, "machine", return_value="x86_64"),
            patch.object(provision.shutil, "which", side_effect=lambda name: name in ("curl", "unzip")),
            patch.object(sys.stdin, "isatty", return_value=False),
            patch.object(subprocess, "run") as launch,
        ):
            with self.assertRaisesRegex(core.PhoneError, "not accepted"):
                provision.install_android()
            launch.assert_not_called()

    def test_tampered_sdk_archive_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "download.zip"
            path.write_bytes(b"invalid")
            with self.assertRaisesRegex(core.PhoneError, "Checksum mismatch"):
                provision.verify(path, provision.PACKAGES[0][1])

    def test_mobile_web_setup_shows_manual_prerequisites_without_omarchy(self):
        with patch.object(provision.development, "node_ready", return_value=False), \
                patch.object(provision, "chrome", return_value=None), \
                patch.object(provision.shutil, "which", side_effect=lambda name: name == "pacman"), \
                patch.object(provision.subprocess, "run") as run, \
                patch("builtins.print") as output:
            with self.assertRaisesRegex(core.PhoneError, "manually"):
                provision.install_web()
        run.assert_not_called()
        text = "\n".join(str(call.args[0]) for call in output.call_args_list)
        self.assertIn("sudo pacman -S --needed -- nodejs npm chromium", text)

    def test_avd_reuses_normalized_metadata_and_rejects_mismatch(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(android, "HOME", Path(tmp)),
            patch.object(android, "AVDS", Path(tmp) / "avd"),
        ):
            avd = android.prepare("phone")
            config = android.AVDS / (avd + ".avd") / "config.ini"
            config.write_text(config.read_text().replace("=", " = ") + "kept = yes\n")
            self.assertEqual(android.prepare("phone"), avd)
            self.assertIn("kept = yes", config.read_text())
            config.write_text(config.read_text().replace(avd, "OtherPhone"))
            with self.assertRaises(core.PhoneError):
                android.prepare("phone")

    def test_no_input_or_shutdown_on_an_unrelated_device(self):
        with (
            patch.object(android, "adb", return_value="OtherAVD\nOK") as call,
            patch.object(android, "state", return_value={"state": "ready"}),
        ):
            for command in (lambda: android.input_event("tap", [1, 1]), android.stop, android.frame):
                with self.assertRaisesRegex(core.PhoneError, "Leaving it alone"):
                    command()
            self.assertEqual(call.call_count, 3)
            self.assertTrue(all(args.args == ("emu", "avd", "name") for args in call.call_args_list))

    def test_specific_local_adb_transport(self):
        with (
            patch.object(android, "ADB", Path(sys.executable)),
            patch.dict(os.environ, {"ADB_SERVER_SOCKET": "tcp:other:5037", "ANDROID_SERIAL": "other"}),
            patch.object(android, "run", return_value="Richy_36_phone\nOK"),
        ):
            self.assertEqual(android.identify(), "phone")
            call = android.run.call_args
            self.assertEqual(call.args[0][1:3], ["-s", "emulator-5580"])
            self.assertNotIn("ADB_SERVER_SOCKET", call.kwargs["env"])
            self.assertNotIn("ANDROID_SERIAL", call.kwargs["env"])

    def test_apk_requires_local_file_and_confirmation(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(android, "ready"),
            patch.object(android, "adb", return_value="Success") as call,
        ):
            other = Path(tmp) / "app.zip"
            other.touch()
            with self.assertRaises(core.PhoneError):
                android.install(other)
            call.assert_not_called()
            apk = other.rename(Path(tmp) / "sample app.apk")
            self.assertEqual(android.install(apk)["installed"], apk.name)
            call.assert_called_once_with("install", "-r", str(apk.resolve()), timeout=180)
            call.return_value = "Install failed"
            with self.assertRaises(core.PhoneError):
                android.install(apk)

    def test_launch_and_input_validation(self):
        with (
            patch.object(android, "ready"),
            patch.object(android, "identify"),
            patch.object(android, "adb") as call,
        ):
            with self.assertRaises(core.PhoneError):
                android.open_app("com.example.app extra")
            with self.assertRaises(core.PhoneError):
                android.input_event("swipe", [0, 1, -1, 50])
            with self.assertRaises(core.PhoneError):
                android.enter_text("a&b")
            call.assert_not_called()
            call.return_value = "com.other/.Main"
            with self.assertRaises(core.PhoneError):
                android.open_app("com.example.app")
            self.assertEqual(call.call_count, 1)

    def test_settings_needs_rendered_list_content(self):
        dump = (
            '<hierarchy><node package="com.android.settings" resource-id="android:id/title" '
            'text="Display"/></hierarchy>UI hierarchy dumped'
        )
        self.assertTrue(android.settings_rendered(dump))
        self.assertFalse(android.settings_rendered(dump.replace("Display", "")))
        self.assertFalse(android.settings_rendered(dump.replace("com.android.settings", "com.other")))
        self.assertFalse(android.settings_rendered(dump[:70]))

    def test_foreground_loss_during_capture_fails(self):
        settings = "mCurrentFocus=Window{abc u0 com.android.settings/.Settings}"
        with (
            patch.object(android, "ready"),
            patch.object(android, "open_app"),
            patch.object(android, "settings_rendered", return_value=True),
            patch.object(android.time, "sleep"),
            patch.object(android, "frame"),
            patch.object(android, "adb", return_value="topResumedActivity: com.android.settings/.Settings"),
            patch.object(android, "display_state", side_effect=[settings, "", ""]),
            patch.object(android, "screenshot") as save,
            patch.object(android, "input_event") as send,
        ):
            with self.assertRaisesRegex(core.PhoneError, "lost focus"):
                android.smoke()
            save.assert_not_called()
            send.assert_not_called()

    def test_raw_preview_requires_exact_frame(self):
        data = struct.pack("<4I", 3, 2, 1, 1) + bytes(24)
        with (
            patch.object(android, "identify"),
            patch.object(android, "adb", return_value=data) as call,
            patch.object(android, "frame", return_value=b"PNG"),
        ):
            self.assertEqual(android.preview(), (bytes(24), {"rgba": (3, 2)}))
            call.return_value = data[:-1]
            self.assertEqual(android.preview(), (b"PNG", {}))

    def test_screenshots_private_exclusive_and_validated(self):
        png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + struct.pack(">II", 393, 852)
        with tempfile.TemporaryDirectory() as tmp, patch.object(core, "RESULTS", Path(tmp)):
            info = core.screenshot(png)
            self.assertEqual((info["width"], info["height"]), (393, 852))
            self.assertEqual(Path(info["path"]).stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                core.screenshot(png, info["path"])
            with self.assertRaises(core.PhoneError):
                core.screenshot(b"not an image")

    def test_web_cannot_open_files_or_embedded_credentials(self):
        for value in ["demo", "https://example.org/mobile", "http://localhost:8080/"]:
            self.assertEqual(core.web_url(value), value)
        for value in [
            "file:///tmp/sample",
            "javascript:alert(1)",
            "https://test@localhost/",
            "data:text/plain,test",
            "http://",
            "http://example.org/a b",
        ]:
            with self.subTest(value=value), self.assertRaises(core.PhoneError):
                core.web_url(value)

    def test_mobile_overflow_and_browser_cleanup(self):
        from types import SimpleNamespace

        args = SimpleNamespace(url="demo", profile="phone", landscape=False, output=None)
        with patch.object(web, "Browser") as factory, patch.object(web, "screenshot", return_value={}):
            browser = factory.return_value
            browser.request.return_value = (b"frame", {"layout": 420, "width": 393})
            self.assertTrue(web.capture(args)["horizontal_overflow"])
            browser.close.assert_called_once()
            browser.request.side_effect = core.PhoneError("navigation failed")
            with self.assertRaises(core.PhoneError):
                web.capture(args)
            self.assertEqual(browser.close.call_count, 2)

    def test_control_tree_filters_password_input_and_foreign_nodes(self):
        tree = """<hierarchy>
            <node package="test.app" enabled="true" clickable="true" bounds="[0,0][100,72]">
              <node package="test.app" enabled="true" text="Details" bounds="[5,2][75,42]"/>
            </node>
            <node package="test.app" password="true" text="hidden" bounds="[0,0][10,10]"/>
            <node package="test.app" text="private" class="android.widget.AutoCompleteTextView"
                resource-id="search" enabled="true" focused="true" bounds="[1,75][98,110]"/>
            <node package="other.app" text="foreign" bounds="[1,1][5,5]"/>
            <node package="test.app" text="empty" bounds="[1,1][1,5]"/>
        </hierarchy>UI hierarchy dumped"""
        items = controls.parse(tree, "test.app")
        self.assertEqual(len(items), 3)
        self.assertTrue(items[1]["actionable"])
        self.assertEqual(items[2]["label"], "")
        self.assertTrue(items[2]["editable"])
        for bad in ["<hierarchy>", "<hierarchy/>", "<hierarchy></hierarchy>"]:
            with self.assertRaises(core.PhoneError):
                controls.parse(bad, "test.app")

    def test_selection_refuses_ambiguity_disabled_and_changed_window(self):
        focus = "mCurrentFocus=Window{a9 u0 test.app/.Main}"
        node = '<node package="test.app" enabled="true" clickable="true" text="Go" bounds="[2,4][72,97]"/>'
        with (
            patch.object(android, "ready", return_value={}),
            patch.object(android, "display_state") as screen,
            patch.object(android, "adb") as query,
            patch.object(android, "input_event") as tap,
        ):
            for data, windows in (
                (node * 2, [focus, focus]),
                (node.replace('enabled="true"', 'enabled="false"'), [focus, focus]),
                (node, [focus, focus.replace("a9", "bb")]),
                (node, [focus.replace("test.app", "other.app")]),
                (node, ["mCurrentFocus=Window{c4 u0 Application Not Responding: com.android.systemui}"]),
            ):
                screen.side_effect = windows
                query.return_value = "<hierarchy>" + data + "</hierarchy>"
                with self.assertRaises(core.PhoneError):
                    controls.operate("select", "test.app", label="Go")
            tap.assert_not_called()

    def test_type_only_in_identified_focused_input(self):
        node = (
            '<hierarchy><node package="test.app" enabled="true" focused="true" '
            'class="android.widget.EditText" resource-id="test.app:id/query" '
            'bounds="[1,2][9,31]"/></hierarchy>'
        )
        with (
            patch.object(android, "ready", return_value={}),
            patch.object(android, "display_state", return_value="mCurrentFocus=Window{a1 u0 test.app/.Main}"),
            patch.object(android, "adb", return_value=node) as dump,
            patch.object(android, "enter_text") as send,
        ):

            def type_query():
                return controls.operate("type", "test.app", resource="test.app:id/query", text="sample")

            self.assertNotIn("sample", json.dumps(type_query()))
            send.assert_called_once_with("sample")
            for bad in [
                node.replace('focused="true"', 'focused="false"'),
                node.replace("EditText", "TextView"),
                node.replace("<node ", '<node password="true" '),
            ]:
                dump.return_value = bad
                with self.assertRaises(core.PhoneError):
                    type_query()
            self.assertEqual(send.call_count, 1)

    def test_blocked_and_foreground_are_distinct(self):
        with (
            patch.object(android, "dependencies", return_value={"android": True}),
            patch.object(android.socket, "create_connection", return_value=unittest.mock.MagicMock()),
            patch.object(android, "identify", return_value="phone"),
            patch.object(android, "adb", return_value="1"),
            patch.object(android, "display_state") as displays,
        ):
            displays.return_value = (
                "mCurrentFocus=Window{c4 u0 Application Not Responding: com.android.systemui}"
            )
            self.assertEqual(android.state()["state"], "blocked")
            self.assertIsNone(android.state()["foreground"])
            displays.return_value = "mCurrentFocus=Window{c3 u0 test.search/.Search}"
            self.assertEqual(android.state()["foreground"], "test.search")

    def test_web_layout_assertion_and_failed_interaction(self):
        from types import SimpleNamespace

        args = SimpleNamespace(
            url="demo",
            profile="compact",
            landscape=False,
            output=None,
            tap_button="Save trail",
            expect_text="Trail saved",
            check_layout=True,
        )
        with (
            patch.object(web, "Browser") as factory,
            patch.object(web, "screenshot", return_value={}) as save,
        ):
            browser = factory.return_value
            base = {"width": 360, "viewport": 360, "layout": 360, "touch": True}
            for change in [{"layout": 401}, {"viewport": 980}, {"touch": False}]:
                browser.request.return_value = (b"frame", base | change)
                self.assertFalse(web.capture(args)["passed"])
            save.reset_mock()
            browser.request.side_effect = [(b"frame", base), core.PhoneError("Duplicate buttons")]
            with self.assertRaises(core.PhoneError):
                web.capture(args)
            save.assert_not_called()
            self.assertEqual(browser.close.call_count, 4)

    def test_settings_smoke_requests_root_without_resetting_regular_apps(self):
        with patch.object(android, "ready"), patch.object(android, "adb") as call:
            call.side_effect = ["com.android.settings/.Settings", "Status: ok"] * 2
            android.open_app("com.android.settings")
            self.assertNotIn("--activity-clear-top", call.call_args.args[1])
            android.open_app("com.android.settings", root=True)
            self.assertIn("--activity-clear-top", call.call_args.args[1])

    def test_interrupted_inspection_only_retries_read(self):
        row = (
            '<hierarchy><node package="test.app" enabled="true" clickable="true" '
            'text="Next" bounds="[1,1][5,5]"/></hierarchy>'
        )
        with (
            patch.object(android, "ready", return_value={}),
            patch.object(android, "display_state", return_value="mCurrentFocus=Window{44 u0 test.app/.Page}"),
            patch.object(android, "adb", side_effect=["<hierarchy>", row]) as query,
            patch.object(android, "input_event") as tap,
        ):
            controls.operate("select", "test.app", label="Next")
            self.assertEqual(query.call_count, 2)
            tap.assert_called_once_with("tap", [3, 3])
