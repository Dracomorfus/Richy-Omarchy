"""Size the VM to the host. A temporary hold never changes the saved power profile."""

import os
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path


def capacity():
    """Use currently available memory, affinity and any tighter cgroup v2 limits."""
    cpus = getattr(os, "process_cpu_count", os.cpu_count)() or 1
    if hasattr(os, "sched_getaffinity"):
        cpus = min(cpus, len(os.sched_getaffinity(0)))
    stats = {row.split(":")[0]: int(row.split()[1]) // 1024
             for row in Path("/proc/meminfo").read_text().splitlines()
             if row.startswith(("MemTotal:", "MemAvailable:"))}
    total, free = stats["MemTotal"], stats["MemAvailable"]
    base = Path("/sys/fs/cgroup")
    path = next((line[3:] for line in Path("/proc/self/cgroup").read_text().splitlines()
                 if line.startswith("0::/")), "/")
    group = (base / path.lstrip("/")).resolve()
    while group == base or base in group.parents:
        try:
            quota, period = (group / "cpu.max").read_text().split()
            cpus = min(cpus, max(1, int(quota) // int(period)))
        except (OSError, ValueError, ZeroDivisionError):
            pass
        try:
            ceiling = int((group / "memory.max").read_text())
            used = int((group / "memory.current").read_text())
            total = min(total, ceiling // 2**20)
            free = min(free, max(0, ceiling - used) // 2**20)
        except (OSError, ValueError):
            pass
        group = group.parent
    return dict(cpus=cpus, total_mib=total, available_mib=free)


def budgets(cpus, total_mib, available_mib):
    """Windows gets a capacity ceiling. Only the on-demand phone needs a launch budget."""
    windows = android = None
    if cpus >= 2 and total_mib >= 4096:
        # The stock Omarchy picker filters these discrete choices by MemTotal.
        preset = max(gib for gib in (4, 8, 16, 32, 64) if gib * 1024 <= total_mib)
        windows = dict(cores=cpus, ram_mib=total_mib, native_ram_gib=preset,
                       native_cores=min(cpus, 99))
    usable = min(available_mib - 2048, total_mib * 2 // 3)
    if cpus >= 3 and usable >= 2048:
        ram = 3072 if total_mib >= 11264 and usable >= 3072 else min(2560, usable // 512 * 512)
        if cpus >= 8 and total_mib >= 15360 and available_mib >= 8192:
            ram = 4096
        android = dict(cores=4 if cpus >= 8 and usable >= 4096 else 2, ram_mib=ram)
    # There is no spare capacity if Windows actually consumes its entire ceiling.
    return dict(android=android, windows=windows, simultaneous=False, android_on_demand=True)


def resources():
    plan = budgets(**capacity())["android"]
    if not plan:
        from core import PhoneError
        raise PhoneError("Insufficient CPU or available RAM. Close other VMs and run ./richy vm plan.")
    return plan["cores"], plan["ram_mib"]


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
