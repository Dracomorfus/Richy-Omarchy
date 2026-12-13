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
import core
import provision
import web

sys.path.pop(0)


class Phone(unittest.TestCase):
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
