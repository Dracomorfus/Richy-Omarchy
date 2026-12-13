"""Install a pinned Android runtime into private user storage after explicit consent."""

import fcntl
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from core import ADB, EMU, HERE, HOME, IMAGE, SDK, TERMS, PhoneError, dependencies

BASE = "https://dl.google.com/android/repository/"
PACKAGES = (
    (
        "platform-tools_r37.0.3-linux.zip",
        "214548146cadb2ca3508143d8a1d4be4c59de5bb837253e3ede89ed74cf450d1",
        "",
    ),
    (
        "emulator-linux_x64-16970787.zip",
        "a4405349d8a9c52136ab7861e5331dc40e85574bd91cb8889a298a2ff4c52e26",
        "",
    ),
    (
        "sys-img/android/x86_64-36_r02.zip",
        "e1b9d9fb665001ef27b16e57d8762a2d54aec6bff617e17506edb8676667b9da",
        "system-images/android-36/default",
    ),
)


def verify(archive, expected):
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != expected:
        raise PhoneError(f"Checksum mismatch for {archive.name}. No runtime installed.")


def install_android(accepted=False, cache=None):
    if dependencies()["android"]:
        return
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise PhoneError("The Android runtime targets x86_64 Linux.")
    if not accepted and (
        not sys.stdin.isatty()
        or input(
            f"Read the Android SDK License Agreement at {TERMS}\n"
            "Download approximately 1.2 GB into user storage. Type ACCEPT to agree and install: "
        ).strip()
        != "ACCEPT"
    ):
        raise PhoneError("Android SDK terms not accepted. No download started.")
    HOME.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (HOME / ".install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if dependencies()["android"]:
            return
        if os.path.lexists(SDK):
            raise PhoneError(f"An incomplete install already exists at {SDK}. Review it before retrying.")
        if shutil.disk_usage(HOME).free < 9 * 1024**3:
            raise PhoneError("Free at least 9 GiB for the SDK and writable device.")
        with tempfile.TemporaryDirectory(dir=HOME) as scratch:
            stage = Path(scratch) / "sdk"
            for name, expected, subdir in PACKAGES:
                directory = stage / subdir
                directory.mkdir(parents=True, exist_ok=True)
                archive = (Path(cache) if cache else Path(scratch)) / Path(name).name
                if not cache:
                    print("Downloading " + archive.name, file=sys.stderr, flush=True)
                    subprocess.run(
                        [
                            "curl",
                            "--disable",
                            "--proto",
                            "=https",
                            "--proto-redir",
                            "=https",
                            "-fSL",
                            "--retry",
                            "2",
                            "-o",
                            archive,
                            BASE + name,
                        ],
                        check=True,
                    )
                verify(archive, expected)
                subprocess.run(["unzip", "-q", archive, "-d", directory], check=True)
            for required in (EMU, ADB, IMAGE / "system.img", IMAGE / "ramdisk.img"):
                if not (stage / required.relative_to(SDK)).is_file():
                    raise PhoneError("Incomplete Android archive.")
            stage.rename(SDK)


def install_web():
    if not shutil.which("npm"):
        raise PhoneError("Install Node.js 22+ and npm first.")
    subprocess.run(
        ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund", "--prefix", HERE],
        check=True,
        stdout=sys.stderr,
    )
    if not dependencies()["web"]:
        raise PhoneError("Install Chromium or Google Chrome.")


def desktop():
    import json

    from core import ROOT

    executable = str(ROOT / "richy")
    if any(c in executable for c in '"$%\r\n\\`'):
        raise PhoneError("Unsupported launcher path.")
    apps = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "applications"
    path = apps / "org.richy.Phone.desktop"
    if not shutil.which("desktop-file-validate"):
        raise PhoneError("Install desktop-file-utils first.")
    subprocess.run(
        ["/usr/bin/python3", "-c", 'import gi;gi.require_version("Gtk","4.0");from gi.repository import Gtk'],
        check=True,
    )
    entry = f"""[Desktop Entry]
Type=Application
Name=Richy Phone
Comment=Test Android apps and mobile websites on virtual devices
Exec="{executable}" phone launch
Icon=phone
Terminal=false
Categories=Development;
StartupWMClass=org.richy.Phone
"""
    apps.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.path.lexists(path):
        if (
            path.is_symlink()
            or not path.is_file()
            or [
                line
                for line in path.read_text().splitlines()
                if not line.startswith("X-Desktop-File-Install-Version=")
            ]
            != entry.splitlines()
        ):
            raise PhoneError("Keeping existing Richy Phone entry. Review its checkout before installing.")
    else:
        with path.open("x") as out:
            out.write(entry)
    subprocess.run(["desktop-file-validate", path], check=True)
    print(json.dumps({"desktop": str(path)}))
