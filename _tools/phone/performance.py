"""Size the VM to the host. A temporary hold never changes the saved power profile."""

import os
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path


def resources():
    cpus = getattr(os, "process_cpu_count", os.cpu_count)() or 1
    memory = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    return (4 if cpus >= 8 else 2, 3072 if memory >= 12 * 1024**3 else 2560)


def graphics(request):
    # The Linux host renderer needs a display even for a hidden phone.
    if request == "software" or not os.environ.get("DISPLAY"):
        return "software"
    return request


def refresh_due(active, mapped, last, now):
    """Avoid continuous full-frame transfers when a preview is in the background."""
    return mapped and (active or now - last >= 5)


@contextmanager
def boost(enabled):
    """Bound the hold by both the work and a 90-second timeout. EOF releases on process exit."""
    hold = None
    command = shutil.which("powerprofilesctl") if enabled else None
    if command and all(Path(p).is_file() for p in ("/usr/bin/timeout", "/usr/bin/cat")):
        try:
            profile = subprocess.check_output([command, "get"], timeout=3, stderr=subprocess.DEVNULL)
            if profile.strip() == b"power-saver":
                hold = subprocess.Popen(
                    [
                        command,
                        "launch",
                        "--profile",
                        "performance",
                        "--appid",
                        "org.richy.Phone",
                        "--reason",
                        "Boot and verify the Android test device",
                        "/usr/bin/timeout",
                        "90",
                        "/usr/bin/cat",
                    ],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        yield
    finally:
        if hold:
            hold.stdin.close()
            try:
                hold.wait(timeout=4)
            except subprocess.TimeoutExpired:
                hold.terminate()
