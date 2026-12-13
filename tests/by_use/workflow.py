"""Exercise Android, mobile Chromium or a dedicated Windows guest and keep local evidence."""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "_tools/phone")]
import android
import controls
import web
from core import PROFILES, ExpectationFailed, PhoneError, apk_path, screenshot, web_url

from tests.by_use import windows
from tests.evals import navigation

RUNS = windows.RECEIPTS / "runs"
CODES = {"pass": 0, "fail": 1, "blocked": 2, "pending": 3}


def targets(name):
    return ["android", "web", "windows"] if name == "all" else [name]


def save(report):
    RUNS.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=RUNS, delete=False) as out:
        json.dump(report, out, indent=2)
    os.replace(out.name, RUNS / (report["run_id"] + ".json"))


def verdict(report):
    states = [report["results"].get(t, {}).get("status") for t in targets(report["target"])]
    for status in ("fail", "blocked", "pending"):
        if status in states:
            return status
    return "pass" if states and all(s == "pass" for s in states) else "blocked"


def record(report):
    report["status"] = verdict(report)
    save(report)
    print(json.dumps(report, indent=2))
    return CODES[report["status"]]


def windows_case():
    job = subprocess.run(
        [ROOT / "richy", "regress", "--prepare-windows"],
        capture_output=True,
        text=True,
        timeout=45,
        check=True,
    )
    request = json.loads(job.stdout)
    if request.get("task") != navigation.task():
        raise ValueError("Windows tester revision mismatch.")
    return {
        "status": "pending",
        "phase": "awaiting guest launch",
        "case_id": str(UUID(request["case_id"])),
        "guest_entry": request["guest_entry"],
        "mapped_entry": request["mapped_entry"],
    }


def refresh_guest(row, wait):
    case = str(UUID(row["case_id"]))
    receipt = json.loads((windows.RECEIPTS / (case + ".json")).read_text())
    out = StringIO()
    with redirect_stdout(out):
        code = windows.collect(SimpleNamespace(case=case, wait=wait))
    result = json.loads(out.getvalue())
    checked = navigation.classify(case, receipt, result)
    if checked not in CODES or CODES[checked] != code:
        row.update(status="blocked", reason="Guest evidence does not match this case and guide.")
        return
    row.update(status=checked)
    row.pop("phase", None)
    for key in ("phase", "reason", "observation", "actions"):
        if key in result:
            row[key] = result[key]


def mobile_web(args):
    demo = args.url is None
    request = SimpleNamespace(
        profile=args.profile,
        landscape=args.landscape,
        output=None,
        check_layout=True,
        url=args.url or "demo",
        tap_button="Save trail" if demo else args.tap_button,
        expect_text="Trail saved" if demo else args.expect_text,
    )
    result = web.capture(request)
    valid = (
        result["passed"]
        and (not request.tap_button or result.get("tapped"))
        and (not request.expect_text or result.get("matched"))
    )
    return {**result, "status": "pass" if valid else "fail"}


def wait_for_app(package):
    """After launch or navigation, require two focused samples before using the UI."""
    until = time.monotonic() + 12
    previous = None
    while time.monotonic() < until:
        android.identify()
        state = android.display_state()
        line = next((s for s in state.splitlines() if "mCurrentFocus=" in s), None)
        if line and line == previous and android.focused(state, package):
            return
        previous = line
        time.sleep(0.4)
    raise PhoneError("Requested Android app did not keep focus. Check for a dialog or package handoff.")


def android_case(args):
    with android.test_device(args.profile, args.use_running, gpu=args.gpu, boost=not args.no_boost) as device:
        if not args.package:
            result = android.smoke()
            if not result.get("passed") or not result.get("screenshot"):
                raise PhoneError("No verified Settings evidence.")
            return {**result, "status": "pass", "device": device}
        if args.apk:
            android.install(args.apk)
        android.open_app(args.package)
        wait_for_app(args.package)
        if args.select:
            controls.operate("select", args.package, label=args.select)
            wait_for_app(args.package)
        evidence = controls.operate("expect", args.package, label=args.expect_label, resource=args.expect_id)
        before = controls.window(args.package)
        data = android.frame()
        if controls.window(args.package) != before:
            raise PhoneError("Window changed while capturing Android evidence.")
        return {
            "status": "pass" if evidence.get("matched") else "fail",
            "package": args.package,
            "device": device,
            "profile": args.profile,
            "matched": evidence.get("matched", False),
            "screenshot": screenshot(data),
        }


def run(args):
    report = {"run_id": str(uuid4()), "task": args.task, "target": args.target, "results": {}}
    for target in targets(args.target):
        start = time.monotonic()
        try:
            if target == "windows":
                row = windows_case()
            elif target == "android":
                row = android_case(args)
            else:
                row = mobile_web(args)
        except ExpectationFailed as exc:
            row = {"status": "fail", "reason": str(exc)}
        except (PhoneError, OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            row = {"status": "blocked", "reason": str(exc)}
        row["staging_seconds" if target == "windows" else "elapsed_seconds"] = round(
            time.monotonic() - start, 2
        )
        report["results"][target] = row
        report["status"] = verdict(report)
        save(report)
    return record(report)


def collect(args):
    case = str(UUID(args.case))
    path = RUNS / (case + ".json")
    if not path.is_file():
        return windows.collect(args)
    report = json.loads(path.read_text())
    if report["run_id"] != case or report["target"] not in ("all", "windows", "web", "android"):
        raise ValueError("Wrong test run.")
    row = report["results"].get("windows")
    if row and row.get("status") == "pending":
        refresh_guest(row, args.wait)
    return record(report)


def parse(argv):
    parser = argparse.ArgumentParser(prog="richy test-use", description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    run_command = sub.add_parser("run", help="exercise a target or stage the Windows tester")
    modes = run_command.add_subparsers(dest="target", required=True)
    for name in ("android", "web", "windows", "all"):
        mode = modes.add_parser(name)
        mode.add_argument("--task", default="test-use")
        if name != "windows":
            mode.add_argument("--profile", choices=PROFILES, default="phone")
        if name in ("android", "all"):
            mode.add_argument("--gpu", choices=["auto", "host", "software"], default="auto")
            mode.add_argument(
                "--no-boost", action="store_true", help="keep the current power profile throughout"
            )
            mode.add_argument(
                "--use-running", action="store_true", help="allow interaction with a matching running device"
            )
            mode.add_argument("--package", help="Android package to open instead of the Settings smoke test")
            mode.add_argument(
                "--apk", type=Path, help="install a trusted test build before opening the package"
            )
            mode.add_argument("--select", help="tap one exact unique Android label")
            match = mode.add_mutually_exclusive_group()
            match.add_argument("--expect-label", help="required visible Android label")
            match.add_argument("--expect-id", help="required visible Android resource ID")
        if name in ("web", "all"):
            mode.add_argument("--url", help="mobile website instead of the local touch demo")
            mode.add_argument("--tap-button", help="exact accessible button name")
            mode.add_argument("--expect-text", help="expected visible text on the mobile website")
            mode.add_argument("--landscape", action="store_true", help="use landscape for web")
    send = sub.add_parser("send", help="send a custom Windows app case")
    send.add_argument("--task", required=True)
    send.add_argument("--steps", required=True)
    send.add_argument("--fixture", type=Path)
    send.add_argument("--expect", help="optional exact host-only acceptance value")
    check = sub.add_parser("collect", help="check a run or individual Windows case without repeating actions")
    check.add_argument("case")
    check.add_argument("--wait", type=int, default=0)
    args = parser.parse_args(argv)
    if args.action == "run" and args.target in ("android", "all"):
        if args.package and not re.fullmatch(r"[A-Za-z]\w*(?:\.[A-Za-z]\w*)+", args.package, re.ASCII):
            parser.error("Provide a valid Android package name.")
        if args.package is not None and (not args.package or not (args.expect_label or args.expect_id)):
            parser.error("Android package tests need a package and --expect-label or --expect-id.")
        if not args.package and any(
            v is not None for v in (args.apk, args.select, args.expect_label, args.expect_id)
        ):
            parser.error("Custom Android tests require --package.")
        if args.apk:
            args.apk = apk_path(args.apk)
    if args.action == "run" and args.target in ("web", "all"):
        if args.url is not None:
            web_url(args.url)
        elif args.tap_button is not None or args.expect_text is not None:
            parser.error("Custom web actions need --url. Use --url demo for the bundled page.")
        if args.tap_button is not None and not args.expect_text:
            parser.error("A web tap needs --expect-text to check its result.")
    return args


def main(argv):
    os.umask(0o077)
    try:
        args = parse(argv)
        return {"send": windows.send, "collect": collect, "run": run}[args.action](args)
    except (PhoneError, KeyError, OSError, ValueError) as exc:
        print(f"Test by use: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
