"""Read the current viewer's server logon notification and the host's wake time."""
import json
import os
import subprocess


def logged_on(pid, since=None):
    invocation = os.environ.get("INVOCATION_ID")
    if not invocation:
        return False
    cmd = ["journalctl", "--user", "-b", "--quiet", "--no-pager", "-n", "1", "-o", "cat",
           f"_SYSTEMD_INVOCATION_ID={invocation}", f"_PID={pid}", "--grep",
           r"\[client_common_save_session_info\]: (Logon Info V[12] \[|Logon Extended Info \[.*errorInfo: TRUE)"
           r"|\[client_auto_reconnect_ex\]: Network disconnect!"]
    if since is not None:
        cmd.append(f"--since=@{since:.6f}")
    try:
        result = subprocess.run(cmd, capture_output=True, timeout=2)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0 and b"]: Logon Info V" in result.stdout


def resume_boundary(sleep_started, now):
    # FreeRDP can complete its own reconnect before logind delivers the wake
    # notification. A kernel wake timestamp excludes pre-sleep logon messages.
    if sleep_started is None or sleep_started >= now:
        return now
    try:
        entry = subprocess.check_output(
            ["journalctl", "-b", "-k", "--quiet", "--no-pager", "-n", "1", "-o", "json",
             "--output-fields=__REALTIME_TIMESTAMP", f"--since=@{sleep_started:.6f}",
             f"--until=@{now:.6f}", "--grep", "^PM: (hibernation: hibernation exit|suspend exit)$"],
            timeout=2, stderr=subprocess.DEVNULL)
        edge = int(json.loads(entry)["__REALTIME_TIMESTAMP"]) / 1_000_000
        return edge if sleep_started <= edge <= now else now
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return now
