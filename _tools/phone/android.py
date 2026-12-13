"""Control just the named Richy AVD on its reserved loopback emulator port."""

import fcntl
import os
import re
import shlex
import socket
import struct
import subprocess
import time
from contextlib import contextmanager
from xml.etree import ElementTree

import performance
from core import (
    ADB,
    AVDS,
    EMU,
    HOME,
    IMAGE,
    PORT,
    PROFILES,
    SDK,
    SERIAL,
    PhoneError,
    apk_path,
    dependencies,
    run,
    screenshot,
)


def name(profile):
    if profile not in PROFILES:
        raise PhoneError("Choose a supported device profile.")
    return "Richy_36_" + profile


def environment():
    return dict(
        os.environ,
        ANDROID_HOME=str(SDK),
        ANDROID_SDK_ROOT=str(SDK),
        ANDROID_USER_HOME=str(HOME / "android"),
        ANDROID_AVD_HOME=str(AVDS),
        ANDROID_EMULATOR_HOME=str(HOME / "android"),
    )


def metadata(path):
    # The emulator normalizes whitespace in config.ini on the first boot.
    return {
        key.strip(): value.strip()
        for line in path.read_text().splitlines()
        for key, sep, value in [line.partition("=")]
        if sep
    }


def prepare(profile):
    avd = name(profile)
    spec = PROFILES[profile]
    (HOME / "android").mkdir(parents=True, exist_ok=True, mode=0o700)
    directory = AVDS / (avd + ".avd")
    pointer = AVDS / (avd + ".ini")
    if pointer.is_symlink() or directory.is_symlink():
        raise PhoneError("Refusing a linked device folder.")
    config = directory / "config.ini"
    if pointer.exists() or directory.exists():
        if (
            not pointer.is_file()
            or config.is_symlink()
            or not config.is_file()
            or metadata(pointer).get("path") != str(directory)
            or metadata(config).get("AvdId") != avd
        ):
            raise PhoneError("The existing AVD does not match this Richy profile.")
        return avd
    directory.mkdir(parents=True, mode=0o700)
    settings = {
        "AvdId": avd,
        "avd.ini.displayname": f"Richy {profile.title()}",
        "abi.type": "x86_64",
        "hw.cpu.arch": "x86_64",
        "hw.cpu.ncore": 2,
        "hw.ramSize": 2048,
        "hw.gpu.enabled": "yes",
        "hw.gpu.mode": "software",
        "hw.keyboard": "yes",
        "hw.mainKeys": "no",
        "hw.audioInput": "no",
        "hw.camera.back": "none",
        "hw.camera.front": "none",
        "hw.battery": "yes",
        "hw.lcd.width": spec["width"] * spec["scale"],
        "hw.lcd.height": spec["height"] * spec["scale"],
        "hw.lcd.density": 160 * spec["scale"],
        "disk.dataPartition.size": "4G",
        "image.sysdir.1": str(IMAGE.relative_to(SDK)) + "/",
        "tag.id": "default",
        "tag.display": "Default",
        "PlayStore.enabled": "false",
    }
    with config.open("x") as f:
        f.writelines(f"{k}={v}\n" for k, v in settings.items())
    with pointer.open("x") as f:
        f.write(f"avd.ini.encoding=UTF-8\npath={directory}\ntarget=android-36\n")
    return avd


def adb(*args, timeout=15, binary=False):
    if not ADB.is_file():
        raise PhoneError("Install the SDK first with ./richy phone setup android.")
    # Keep the emulator console authentication path in sync with the emulator.
    env = environment()
    for var in (
        "ADB_SERVER_SOCKET",
        "ANDROID_ADB_SERVER_ADDRESS",
        "ANDROID_ADB_SERVER_PORT",
        "ANDROID_SERIAL",
        "ADB_VENDOR_KEYS",
    ):
        env.pop(var, None)
    return run([ADB, "-s", SERIAL, *args], timeout=timeout, binary=binary, label="Android device", env=env)


def identify():
    reply = adb("emu", "avd", "name", timeout=6).splitlines()
    valid = {name(k): k for k in PROFILES}
    if len(reply) < 2 or reply[0] not in valid or reply[1] != "OK":
        raise PhoneError(f"{SERIAL} does not identify as a Richy device. Leaving it alone.")
    return valid[reply[0]]


def foreground(displays):
    line = next((row for row in displays.splitlines() if "mCurrentFocus=" in row), "")
    # Android may expose this temporary Settings screen before the launcher is usable.
    if ".FallbackHome" in line:
        return None
    match = re.search(r"mCurrentFocus=Window\{[a-fA-F0-9]+ u0 ([a-zA-Z0-9_.]+)/", line)
    return match[1] if match else None


def focused(displays, package=None):
    owner = foreground(displays)
    return bool(owner and (package is None or owner == package))


def display_state():
    return adb("shell", "dumpsys", "window", "displays", timeout=8)


def state():
    if not dependencies()["android"]:
        return {"state": "uninstalled"}
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=1):
            pass
    except OSError:
        return {"state": "stopped"}
    profile = identify()
    try:
        booted = adb("shell", "getprop", "sys.boot_completed", timeout=5) == "1"
        owner = foreground(display_state()) if booted else None
    except PhoneError:
        booted, owner = False, None
    status = "ready" if owner else ("blocked" if booted else "booting")
    return {"profile": profile, "serial": SERIAL, "state": status, "foreground": owner}


def start(profile, window=False, timeout=300, *, gpu="auto", boost=True):
    with performance.boost(
        boost and dependencies()["android"] and dependencies()["kvm"] and state()["state"] == "stopped"
    ):
        return _start(profile, window, timeout, gpu)


@contextmanager
def test_device(profile, use_running=False, *, gpu="auto", boost=True, cancelled=None):
    """Stop only the child this test or desktop session created."""
    current = state()
    if current["state"] == "uninstalled":
        raise PhoneError("Install Richy Phone with ./richy phone setup android first.")
    if current["state"] != "stopped":
        if not use_running or current["state"] != "ready" or current.get("profile") != profile:
            raise PhoneError(
                "Device already active. Leave it alone or explicitly reuse a ready matching profile."
            )
        yield "reused"
        return
    owned = []
    with performance.boost(boost and dependencies()["kvm"]):
        try:
            options = {"cancelled": cancelled} if cancelled else {}
            _start(profile, False, 300, gpu, owned, **options)
            yield "started"
        finally:
            if owned and owned[-1].poll() is None:
                child = owned[-1]
                try:
                    if state().get("profile") == profile and child.poll() is None:
                        stop()
                        child.wait(timeout=25)
                except (PhoneError, OSError, subprocess.TimeoutExpired):
                    # A failed boot may never expose ADB. Fall back to the owned PID only.
                    pass
                if child.poll() is None:
                    child.terminate()
                    child.wait(timeout=25)


def _start(profile, window, timeout, gpu, owned=None, *, cancelled=None):
    if not dependencies()["android"]:
        raise PhoneError("Run ./richy phone setup android first.")
    if not dependencies()["kvm"]:
        raise PhoneError("Hardware acceleration needs read/write access to /dev/kvm.")
    with (HOME / ".start.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if cancelled and cancelled():
            raise PhoneError("Android startup cancelled.")
        current = state()
        if owned is not None and current["state"] != "stopped":
            raise PhoneError("Another device started before this test. Leaving it running.")
        child = None
        if current["state"] == "stopped":
            cores, memory = performance.resources()
            avd = prepare(profile)
            argv = [
                EMU,
                "-cores",
                str(cores),
                "-memory",
                str(memory),
                "-avd",
                avd,
                "-port",
                str(PORT),
                "-accel",
                "on",
                "-gpu",
                performance.graphics(gpu),
                "-no-audio",
                "-no-boot-anim",
                "-no-snapshot",
                "-no-metrics",
            ]
            if not window:
                argv += ["-no-window"]
            log = HOME / "boot.log"
            with log.open("w") as f:
                child = subprocess.Popen(
                    argv,
                    env=environment(),
                    cwd=HOME,
                    stdin=subprocess.DEVNULL,
                    stdout=f,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
                if owned is not None:
                    owned.append(child)
        elif current["profile"] != profile:
            raise PhoneError("Stop the current Richy device before switching profiles.")
        stable_since = None
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if cancelled and cancelled():
                raise PhoneError("Android startup cancelled.")
            if child and child.poll() is not None:
                raise PhoneError(f"Emulator exited during startup. See {HOME / 'boot.log'}.")
            try:
                status = state()
            except PhoneError:
                status = {}
            if status.get("state") == "ready" and status.get("profile") == profile:
                if not child or (stable_since and time.monotonic() - stable_since >= 4):
                    return status
                stable_since = stable_since or time.monotonic()
            else:
                stable_since = None
            time.sleep(2)
        raise PhoneError("Boot not confirmed. Check ./richy phone status and the private boot log.")


def stop():
    if state()["state"] == "stopped":
        return {"state": "stopped"}
    identify()
    adb("emu", "kill")
    for _ in range(40):
        time.sleep(0.5)
        try:
            if state()["state"] == "stopped":
                return {"state": "stopped"}
        except PhoneError:
            pass
    raise PhoneError("Device is still stopping.")


def ready():
    current = state()
    if current["state"] != "ready":
        raise PhoneError(
            "No usable Android window. Check ./richy phone status and, if running, "
            "./richy phone screenshot --diagnostic."
        )
    return current


def frame():
    identify()
    return adb("exec-out", "screencap", "-p", binary=True)


def preview():
    """Use the Android 16 RGBA buffer for display. Keep PNG as the format fallback."""
    identify()
    raw = adb("exec-out", "screencap", binary=True)
    if len(raw) >= 16:
        width, height, fmt, _ = struct.unpack_from("<4I", raw)
        if fmt == 1 and 0 < width <= 8192 and 0 < height <= 8192 and len(raw) == 16 + width * height * 4:
            return raw[16:], {"rgba": (width, height)}
    return frame(), {}


def input_event(action, values):
    identify()
    if action == "key":
        key = {
            "home": "HOME",
            "back": "BACK",
            "recent": "APP_SWITCH",
            "enter": "ENTER",
            "delete": "DEL",
            "power": "POWER",
        }[values[0]]
        return adb("shell", "input", "keyevent", "KEYCODE_" + key)
    if action not in ("tap", "swipe") or len(values) != (2 if action == "tap" else 4):
        raise PhoneError("Expected tap or swipe coordinates.")
    if not all(type(n) is int and 0 <= n < 8192 for n in values):
        raise PhoneError("Use nonnegative screen coordinates below 8192.")
    return adb("shell", "input", action, *map(str, values))


def install(path):
    path = apk_path(path)
    ready()
    if "Success" not in adb("install", "-r", str(path), timeout=180).splitlines():
        raise PhoneError("Android did not confirm APK installation.")
    return {"installed": path.name, "serial": SERIAL}


def open_app(package, *, root=False):
    if not re.fullmatch(r"[A-Za-z][\w]*(?:\.[A-Za-z][\w]*)+", package, re.ASCII):
        raise PhoneError("Supply an Android package name.")
    ready()
    activity = adb("shell", "cmd", "package", "resolve-activity", "--brief", package).splitlines()
    if not activity or not re.fullmatch(re.escape(package) + r"/[a-zA-Z0-9_.$]+", activity[-1]):
        raise PhoneError("The package has no launcher activity.")
    # The dedicated Settings check needs its main screen even after a search task.
    flags = "--activity-clear-top " if root else ""
    result = adb("shell", "am start -W " + flags + "-n " + shlex.quote(activity[-1]), timeout=35)
    if "Status: ok" not in result:
        raise PhoneError("Android did not confirm the launch.")
    return {"package": package, "state": "launched"}


def settings_rendered(dump):
    xml, end, _ = dump.partition("</hierarchy>")
    if not end:
        return False
    try:
        root = ElementTree.fromstring(xml + end)
    except ElementTree.ParseError:
        return False
    return any(
        node.get("package") == "com.android.settings"
        and node.get("resource-id") == "android:id/title"
        and node.get("text", "").strip()
        for node in root.iter("node")
    )


def smoke():
    current = ready()
    try:
        open_app("com.android.settings", root=True)
        time.sleep(1)
        activity = adb("shell", "dumpsys", "activity", "activities")
        if not re.search(
            r"(?:topResumedActivity|mResumedActivity|ResumedActivity).*com\.android\.settings/", activity
        ):
            raise PhoneError("Settings did not become the foreground app.")
        if not focused(display_state(), "com.android.settings"):
            raise PhoneError("A modal or another window is covering Settings.")
        if not settings_rendered(adb("exec-out", "uiautomator", "dump", "/dev/tty", timeout=20)):
            raise PhoneError("Android has not rendered the Settings list.")
        data = frame()
        if not focused(display_state(), "com.android.settings"):
            raise PhoneError("Settings lost focus while capturing evidence.")
        shot = screenshot(data)
        return dict(
            current,
            foreground="com.android.settings",
            app="com.android.settings",
            screenshot=shot,
            passed=True,
        )
    finally:
        if focused(display_state(), "com.android.settings"):
            input_event("key", ["home"])


def rotate(landscape):
    identify()
    adb("shell", "cmd", "window", "user-rotation", "lock", "1" if landscape else "0")
    time.sleep(0.4)


def enter_text(text):
    if not re.fullmatch(r"[a-zA-Z0-9 ._@+-]{1,120}", text):
        raise PhoneError("Use up to 120 plain letters, digits, spaces or . _ @ + -")
    identify()
    adb("shell", "input", "text", text.replace(" ", "%s"))
