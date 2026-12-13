"""Shared paths, profiles and private artifacts for Richy Phone."""

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
HOME = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "richy/phone"
SDK = HOME / "sdk-36-r2"
AVDS = HOME / "avd"
RESULTS = ROOT / ".richy-runtime/phone"
PROFILES = json.loads((HERE / "profiles.json").read_text())
EMU = SDK / "emulator/emulator"
ADB = SDK / "platform-tools/adb"
IMAGE = SDK / "system-images/android-36/default/x86_64"
PORT = 5580
SERIAL = f"emulator-{PORT}"
TERMS = "https://developer.android.com/studio/terms"


class PhoneError(Exception):
    pass


class ExpectationFailed(PhoneError):
    """The page or control tree loaded but the expected result was absent."""


def apk_path(filename):
    path = Path(filename).expanduser().resolve(strict=True)
    if not path.is_file() or path.suffix.lower() != ".apk":
        raise PhoneError("Choose a local .apk file.")
    return path


def web_url(value):
    if value == "demo":
        return value
    if not isinstance(value, str) or re.search(r"[\x00-\x20\x7f\\]", value):
        raise PhoneError("Use an HTTP or HTTPS URL without spaces.")
    parsed = urlsplit(value)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username is not None
        or parsed.port == 0
    ):
        raise PhoneError("Use an HTTP or HTTPS URL without embedded credentials.")
    return value


def run(argv, *, timeout=15, binary=False, label="Command", env=None):
    try:
        p = subprocess.run(argv, capture_output=True, timeout=timeout, check=False, env=env)
    except subprocess.TimeoutExpired as exc:
        raise PhoneError(f"{label} timed out.") from exc
    if p.returncode:
        raise PhoneError(f"{label} failed (exit {p.returncode}).")
    return p.stdout if binary else p.stdout.decode(errors="replace").strip()


def screenshot(data, output=None):
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or data[12:16] != b"IHDR":
        raise PhoneError("No valid PNG frame returned.")
    if output:
        path = Path(output).expanduser().absolute()
        if path.suffix.lower() != ".png":
            raise PhoneError("Use a .png destination.")
    else:
        RESULTS.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = RESULTS / (time.strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:8] + ".png")
    with path.open("xb") as f:
        os.fchmod(f.fileno(), 0o600)
        f.write(data)
    return {
        "path": str(path),
        "width": int.from_bytes(data[16:20], "big"),
        "height": int.from_bytes(data[20:24], "big"),
    }


def chrome():
    return next(
        (p for cmd in ("chromium", "google-chrome-stable", "google-chrome") if (p := shutil.which(cmd))), None
    )


def dependencies():
    return {
        "android": all(p.is_file() for p in (EMU, ADB, IMAGE / "system.img")),
        "kvm": os.access("/dev/kvm", os.R_OK | os.W_OK),
        "web": bool(
            chrome() and shutil.which("node") and (HERE / "node_modules/playwright-core/index.mjs").is_file()
        ),
        "browser": chrome(),
        "sdk": str(SDK),
        "serial": SERIAL,
        "profiles": list(PROFILES),
    }
