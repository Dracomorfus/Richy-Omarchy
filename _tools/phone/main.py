"""Richy Phone for Omarchy. Run an Android device or test a website at mobile sizes."""

import argparse
import json
import os
import subprocess
import sys

import android
from core import PROFILES, PhoneError, dependencies, screenshot


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(prog="richy phone", description=__doc__)
    sub = parser.add_subparsers(dest="action")
    sub.add_parser("check", help="inspect prerequisites and installed runtimes")
    sub.add_parser("profiles", help="list logical viewport sizes")
    setup = sub.add_parser("setup", help="install optional dependencies for this account")
    setup.add_argument("component", choices=["web", "android", "desktop"])
    setup.add_argument(
        "--accept-sdk-license",
        action="store_true",
        help="confirm you have read and accept Google's Android SDK License Agreement",
    )

    def size(p):
        p.add_argument("--profile", choices=PROFILES, default="phone")

    start = sub.add_parser("start", help="boot the Richy Android device with hardware acceleration")
    size(start)
    start.add_argument("--window", action="store_true", help="use the Android Emulator's own window")
    sub.add_parser("status", help="inspect the reserved Android device")
    sub.add_parser("stop", help="shut down the Richy device and retain its data")
    sub.add_parser(
        "test", help="open Android Settings, verify foreground state, save a frame and return Home"
    )
    sub.add_parser("install", help="install or update a trusted APK on the Richy device").add_argument("apk")
    sub.add_parser("open", help="start an app by Android package name").add_argument("package")
    for verb, n in (("tap", 2), ("swipe", 4)):
        sub.add_parser(verb).add_argument("coordinates", type=int, nargs=n)
    sub.add_parser("key").add_argument("key", choices=["back", "home", "recent", "enter", "delete", "power"])
    sub.add_parser("screenshot").add_argument("--output")
    for action in ("web", "launch"):
        page = sub.add_parser(
            action, help="capture a mobile website" if action == "web" else "open the Richy Phone desktop app"
        )
        page.add_argument("url", nargs="?", default="demo")
        size(page)
        page.add_argument("--landscape", action="store_true")
        if action == "web":
            page.add_argument("--output")
        else:
            page.add_argument("--android", action="store_true", help="connect to the running Android device")
    args = parser.parse_args(sys.argv[1:] or ["launch"])
    action = args.action
    if action == "check":
        result = dependencies()
    elif action == "profiles":
        result = PROFILES
    elif action == "setup":
        import provision as setup

        if args.component == "android":
            setup.install_android(args.accept_sdk_license)
        elif args.component == "web":
            setup.install_web()
        else:
            return setup.desktop()
        result = dependencies()
    elif action == "start":
        result = android.start(args.profile, args.window)
    elif action == "status":
        result = android.state()
    elif action == "stop":
        result = android.stop()
    elif action == "install":
        result = android.install(args.apk)
    elif action == "open":
        result = android.open_app(args.package)
    elif action == "test":
        result = android.smoke()
    elif action == "screenshot":
        android.ready()
        result = screenshot(android.frame(), args.output)
    elif action in ("key", "tap", "swipe"):
        if action != "key" or args.key != "power":
            android.ready()
        android.input_event(action, [args.key] if action == "key" else args.coordinates)
        result = {"sent": action}
    elif action == "web":
        from web import capture

        result = capture(args)
    elif action == "launch":
        from studio import launch

        return launch(args)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (PhoneError, OSError, ValueError, subprocess.SubprocessError, ImportError) as exc:
        sys.exit(f"Richy Phone: {exc}")
