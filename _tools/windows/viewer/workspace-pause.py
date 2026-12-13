#!/usr/bin/python3
"""In Power Saver, pause the Windows guest while its workspace is out of view."""

import json
import os
from pathlib import Path
import select
import signal
import socket
import subprocess
import time

BASE = Path(os.environ["XDG_RUNTIME_DIR"]) / "hypr" / os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
PAUSED_SESSION = BASE / "richyvm-paused-session.json"
VIEWER_UNIT = "richyvm-windows-viewer.service"
BROKER = "/run/richyvm-vm-pause.sock"
PROFILE_SERVICE = "org.freedesktop.UPower.PowerProfiles"
PROFILE_PATH = "/org/freedesktop/UPower/PowerProfiles"
EVENTS = {
    b"workspace", b"workspacev2", b"focusedmon", b"openwindow", b"closewindow",
    b"movewindow", b"movewindowv2", b"monitoradded", b"monitorremoved",
    b"moveworkspacev2", b"activespecial", b"activespecialv2", b"pin",
    b"minimize", b"configreloaded", b"changeworkspaceid", b"windowtitlev2",
}


def connect(path):
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(8)
        sock.connect(str(path))
        return sock
    except BaseException:
        sock.close()
        raise


def snapshot(name):
    with connect(BASE / ".socket.sock") as sock:
        sock.sendall(b"j/" + name)
        with sock.makefile("rb") as stream:
            return json.load(stream)


def visible_workspaces():
    return {m[k].get("id") for m in snapshot(b"monitors")
            for k in ("activeWorkspace", "specialWorkspace") if m.get(k)}


def view_state():
    windows = [w for w in snapshot(b"clients")
               if w["class"] == "xfreerdp" and w["title"] == "Windows VM - Omarchy"]
    if not windows:
        return "closed"
    # A manually launched Omarchy viewer must stay awake, even when hidden.
    if len(windows) != 1 or (managed_viewer() or {}).get("pid") != windows[0]["pid"]:
        return "console"
    workspaces = visible_workspaces()
    visible = [w for w in windows if w.get("mapped") and not w.get("hidden")
               and (w.get("pinned") or w["workspace"]["id"] in workspaces)]
    return "visible" if visible else "hidden"


def stock_launcher_busy():
    # A direct Omarchy CLI launch or stop also needs the guest awake before a window exists.
    cmd = r"^([^ ]*/(ba)?sh +)?([^ ]*/)?omarchy-windows-vm +(launch|start|stop|down)( |$)"
    return subprocess.run(["/usr/bin/pgrep", "-u", str(os.getuid()), "-f", cmd],
                          stdout=subprocess.DEVNULL).returncode == 0


def power_saver_active():
    # Treat a missing profile provider as unrestricted. Watch for it to return.
    result = subprocess.run(
        ["/usr/bin/busctl", "--system", "--auto-start=no", "--timeout=2s",
         "--json=short", "get-property", PROFILE_SERVICE, PROFILE_PATH,
         PROFILE_SERVICE, "ActiveProfile"],
        capture_output=True,
    )
    return result.returncode == 0 and json.loads(result.stdout)["data"] == "power-saver"


def take_lease():
    sock = connect(BROKER)
    try:
        if sock.recv(1) == b"P":
            print("Windows VM paused.", flush=True)
            return sock
    except BaseException:
        sock.close()
        raise
    sock.close()
    return None


def release(sock):
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_WR)
            sock.recv(1)  # The worker closes after unpausing this exact container.
        except OSError:
            pass
        finally:
            sock.close()
        print("Released Windows VM pause.", flush=True)


def host_sleep_seconds():
    return time.clock_gettime(time.CLOCK_BOOTTIME) - time.monotonic()


def guest_identity(pid):
    # A PID can be reused. The kernel start time identifies this instance of Windows.
    try:
        proc = Path("/proc") / str(int(pid))
        if "/docker-" not in (proc / "cgroup").read_text():
            return None
        exe = (proc / "cmdline").read_bytes().split(b"\0", 1)[0].split(b"/")[-1]
        if not exe.startswith(b"qemu-system-"):
            return None
        return [int(pid), (proc / "stat").read_text().rsplit(") ", 1)[1].split()[19]]
    except (OSError, ValueError, IndexError):
        return None


def remember_pause(disconnected=False):
    pids = subprocess.run(["pgrep", "-x", "windows"], capture_output=True, text=True).stdout.split()
    for pid in pids:
        guest = guest_identity(pid)
        if guest:
            record = {"guest": guest, "sleep_seconds": host_sleep_seconds(), "disconnected": disconnected}
            tmp = PAUSED_SESSION.with_suffix(".tmp")
            tmp.write_text(json.dumps(record))
            tmp.replace(PAUSED_SESSION)
            return record
    return None


def read_pause():
    try:
        record = json.loads(PAUSED_SESSION.read_text())
        if (isinstance(record["sleep_seconds"], (int, float))
                and guest_identity(record["guest"][0]) == record["guest"]):
            return record
    except (OSError, TypeError, KeyError, IndexError, ValueError):
        pass
    return None


def managed_viewer():
    for win in snapshot(b"clients"):
        if win["class"] == "xfreerdp" and win["title"] == "Windows VM - Omarchy":
            try:
                if ("/" + VIEWER_UNIT) in Path(f"/proc/{win['pid']}/cgroup").read_text():
                    return win
            except OSError:
                continue
    return None


def viewer_invocation():
    return subprocess.check_output(["systemctl", "--user", "show", VIEWER_UNIT,
                                    "-p", "InvocationID", "--value"], text=True).strip()


def viewer_ready(pid):
    try:
        marker = (BASE / "richyvm-viewer-ready").read_text()
    except FileNotFoundError:
        return False
    return marker == f"{viewer_invocation()} {pid}"


def watch():
    lease = None
    paused = read_pause()
    managed = paused is not None
    phase = None
    deadline = None
    previous_sleep = host_sleep_seconds()
    defer_disconnect_until = 0
    pending = b""
    dirty = True
    monitor_cmd = ["/usr/bin/gdbus", "monitor", "--system", "--dest", PROFILE_SERVICE,
                   "--object-path", PROFILE_PATH]
    with connect(BASE / ".socket2.sock") as events, subprocess.Popen(
        monitor_cmd, stdout=subprocess.PIPE
    ) as profiles:
        try:
            saver = power_saver_active()
            while True:
                # The lock screen can briefly hide Windows while the host is waking.
                # Keep the existing viewer while the user returns to their workspace.
                sleep_total = host_sleep_seconds()
                if sleep_total - previous_sleep > 1:
                    defer_disconnect_until = time.monotonic() + 15
                previous_sleep = sleep_total
                if dirty:
                    state = view_state()
                    at_windows = state in ("visible", "console") or (state == "closed" and 5 in visible_workspaces())
                    if state != "closed":
                        managed = True
                    slept = paused and host_sleep_seconds() - paused["sleep_seconds"] > 1
                    if paused and (at_windows or (not saver and state != "closed" and not slept and not paused.get("disconnected"))):
                        release(lease)
                        lease = None
                        if at_windows and state != "console" and (slept or state == "closed" or paused.get("disconnected")) and read_pause():
                            # The live RDP wrapper handles host wake. Starting the unit
                            # also queues a new viewer after an intentional background stop.
                            subprocess.run(["systemctl", "--user", "--no-block", "start", VIEWER_UNIT],
                                           check=True)
                            print("Requested the Windows viewer after releasing its pause.", flush=True)
                            managed = False
                        paused = None
                        PAUSED_SESSION.unlink(missing_ok=True)
                    if not saver or (at_windows and state == "closed"):
                        state = "unrestricted"
                    dirty = False
                    if state != phase:
                        phase = state
                        if phase in ("visible", "console", "unrestricted"):
                            release(lease)
                            lease = None
                            deadline = None
                        elif phase == "hidden":
                            deadline = time.monotonic() + 3 if lease is None else None
                        else:
                            # Let an intentional guest shutdown or sign-out finish.
                            closing_for_pause = paused and paused.get("disconnected")
                            deadline = time.monotonic() + (3 if lease or closing_for_pause else 60) if managed else None

                if deadline is not None and time.monotonic() >= deadline:
                    # Let Windows detach the desktop while it can still process RDP.
                    # Closing the --keep-alive viewer leaves open Windows apps in place.
                    win = managed_viewer() if phase == "hidden" and lease is None else None
                    if win is not None and win["workspace"]["id"] == 5:
                        if time.monotonic() < defer_disconnect_until:
                            deadline = defer_disconnect_until
                            continue
                        deadline = time.monotonic() + 3
                        if not viewer_ready(win["pid"]):
                            continue
                        if 5 in visible_workspaces():
                            dirty = True
                            continue
                        if not paused:
                            paused = remember_pause(disconnected=True)
                            if paused and ((managed_viewer() or {}).get("pid") != win["pid"] or 5 in visible_workspaces()):
                                PAUSED_SESSION.unlink(missing_ok=True)
                                paused = None
                                dirty = True
                                continue
                            if paused:
                                # Queue the stop before a workspace return can queue a start.
                                # The --keep-alive launcher leaves the guest session running.
                                subprocess.run(["systemctl", "--user", "--no-block", "stop", VIEWER_UNIT],
                                               check=True)
                        continue
                    if phase == "closed" and stock_launcher_busy():
                        release(lease)
                        lease = None
                        deadline = time.monotonic() + 10
                    elif phase in ("hidden", "closed"):
                        if lease is None:
                            lease = take_lease()
                            if lease is not None and paused is None:
                                paused = remember_pause()
                        if lease is None and phase == "closed":
                            # Guest has exited, or was paused independently. Leave it alone.
                            managed = False
                            deadline = None
                        elif phase == "closed":
                            deadline = time.monotonic() + 5
                        else:
                            deadline = None if lease else time.monotonic() + 3

                timeout = max(0, deadline - time.monotonic()) if deadline is not None else None
                sources = [events, profiles.stdout]
                if lease is not None:
                    sources.append(lease)
                # An unlock can return to the same workspace without a compositor event.
                if paused:
                    timeout = min(timeout, 15) if timeout is not None else 15
                ready, _, _ = select.select(sources, [], [], timeout)
                if paused and not ready:
                    dirty = True
                if profiles.stdout in ready:
                    if not os.read(profiles.stdout.fileno(), 65536):
                        return
                    # Use notifications only as a wake-up. Re-read the effective
                    # profile on change, on subscription, and on daemon restart.
                    saver = power_saver_active()
                    dirty = True
                if lease is not None and lease in ready:
                    lease.close()
                    lease = None
                    phase = None
                    dirty = True
                if events in ready:
                    chunk = events.recv(65536)
                    if not chunk:
                        return
                    lines = (pending + chunk).split(b"\n")
                    pending = lines.pop()
                    dirty = dirty or any(line.partition(b">>")[0] in EVENTS for line in lines)
        finally:
            profiles.terminate()
            release(lease)


if __name__ == "__main__":
    def terminate(_sig, _frame):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, terminate)
    watch()
