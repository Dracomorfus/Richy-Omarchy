"""Keep Richy's Google Chrome windows on hidden workspace 3."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import signal
import shlex
import shutil
import subprocess
import tempfile
import time

CLASS = "richy-social"
MANUAL_RULES = 'workspace="3 silent",float=true,no_initial_focus=true,focus_on_activate=false'
RULES = MANUAL_RULES + ',no_focus=true'
CHROME = "/opt/google/chrome/chrome"
REDDIT = Path.home() / ".local/share/richy/reddit"
VERIFY_CLASS = "richy-reddit-verify"


class Unavailable(Exception):
    pass


def hypr(*args):
    instance = [] if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") else ["-i", "0"]
    result = subprocess.run(["hyprctl", *instance, *args], capture_output=True, text=True, timeout=4)
    if result.returncode:
        raise Unavailable("desktop_unavailable")
    if args[0] == "eval":
        if result.stdout.strip() != "ok":
            raise Unavailable("window_rule_failed")
    else:
        return json.loads(result.stdout)


def safe_desktop():
    if hypr("-j", "locked")["locked"]:
        raise Unavailable("desktop_locked")
    if any(m["activeWorkspace"]["id"] == 3 for m in hypr("-j", "monitors")):
        raise Unavailable("workspace_3_visible")
    if not Path(CHROME).is_file():
        raise Unavailable("chrome_missing")
    return hypr("-j", "activewindow").get("address")


def stop(pid, profile):
    if pid is None:
        return
    process = Path(f"/proc/{pid}/cmdline")
    marker = f"--user-data-dir={profile}".encode()
    try:
        if marker not in process.read_bytes().split(b"\0"):
            return
        os.kill(pid, signal.SIGTERM)
        for _ in range(80):
            if not process.read_bytes():
                return
            time.sleep(.05)
        if marker in process.read_bytes().split(b"\0"):
            os.kill(pid, signal.SIGKILL)
    except (FileNotFoundError, ProcessLookupError):
        pass


@contextmanager
def temporary_profile():
    tmp = tempfile.mkdtemp(dir="/tmp", prefix="richy-social-")
    try:
        yield tmp
    finally:
        # Chrome helpers can finish a cache write after the main process exits.
        for delay in (.15, .3, .6, 1.2):
            time.sleep(delay)
            try:
                shutil.rmtree(tmp)
                break
            except FileNotFoundError:
                break
            except OSError:
                if delay == 1.2:
                    raise Unavailable("profile_cleanup_failed")


def prepare(manual=False):
    if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") and len(hypr("-j", "instances")) != 1:
        raise Unavailable("ambiguous_desktop")
    before = safe_desktop()
    if not before:
        raise Unavailable("missing_focus")
    # The rule also covers isolated contexts created by API Anything. No config
    # file is edited. The per-launch rules protect the initial process as well.
    key, cls, rules = ("richy_verify_rule", VERIFY_CLASS, MANUAL_RULES) if manual else (
        "richy_social_rule", CLASS, RULES)
    hypr("eval", f'if not {key} then {key} = hl.window_rule({{'
         f'name="{cls}-reader",match={{class="^{cls}$"}},' + rules +
         '}) end assert(' + key + ':is_enabled())')
    if any(hypr("-j", "configerrors")):
        raise Unavailable("window_rule_error")
    return before


@contextmanager
def reddit_access():
    REDDIT.mkdir(mode=0o700, parents=True, exist_ok=True)
    if REDDIT.is_symlink() or REDDIT.stat().st_uid != os.getuid() or REDDIT.stat().st_mode & 0o077:
        raise Unavailable("unsafe_reddit_directory")
    if os.path.lexists(REDDIT / "SingletonLock"):
        raise Unavailable("close_reddit_window_first")
    with (REDDIT / ".access").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Unavailable("reddit_profile_busy")
        if os.path.lexists(REDDIT / "SingletonLock"):
            raise Unavailable("close_reddit_window_first")
        yield


def verify_reddit():
    """Leave a separate interactive window open, with no remote debugging."""
    before = prepare(manual=True)
    with reddit_access():
        launch = shlex.join([CHROME, f"--user-data-dir={REDDIT}", f"--class={VERIFY_CLASS}",
                             "--ozone-platform=x11", "--no-first-run", "--no-default-browser-check",
                             "--disable-sync", "--disable-background-networking",
                             "https://www.reddit.com/r/python/"])
        hypr("eval", 'hl.exec_cmd(' + json.dumps("exec " + launch) + ',{' + MANUAL_RULES + '})')
        until = time.monotonic() + 18
        while time.monotonic() < until:
            time.sleep(.2)
            try:
                pid = int(os.readlink(REDDIT / "SingletonLock").rsplit("-", 1)[1])
            except (FileNotFoundError, IndexError, ValueError):
                continue
            windows = [w for w in hypr("-j", "clients") if w["pid"] == pid and w["mapped"]]
            if windows:
                if not all(w["workspace"]["id"] == 3 and w["class"] == VERIFY_CLASS for w in windows):
                    raise Unavailable("wrong_window")
                if safe_desktop() != before:
                    raise Unavailable("focus_changed")
                return dict(status="awaiting_verification", desktop=dict(
                    browser="Google Chrome", workspace=3, profile="reddit", focus_unchanged=True))
        raise Unavailable("chrome_timeout")


@contextmanager
def reddit_reader(env, evidence):
    """Reuse the private profile through a control pipe, never a listening port."""
    with reddit_access():
        before = prepare()
        display = os.environ.get("DISPLAY")
        if not display:
            result = subprocess.run(["systemd-run", "--user", "--quiet", "--wait", "--pipe",
                                     "--collect", "/usr/bin/printenv", "DISPLAY"],
                                    capture_output=True, text=True, timeout=6)
            display = result.stdout.strip()
        if not display or not display.startswith(":"):
            raise Unavailable("local_display_required")
        env.update(HOME=str(Path.home()), DISPLAY=display, RICHY_REDDIT_PROFILE=str(REDDIT),
                   RICHY_FOCUS=before)
        for key in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "HYPRLAND_INSTANCE_SIGNATURE", "XAUTHORITY"):
            if os.environ.get(key):
                env[key] = os.environ[key]
        try:
            yield
        finally:
            evidence["focus_unchanged"] = hypr("-j", "activewindow").get("address") == before


@contextmanager
def chrome(evidence):
    before = prepare()
    with temporary_profile() as tmp:
        profile = Path(tmp) / "profile"
        # All command text is fixed except for the private mkdtemp path. Page URLs
        # and search arguments never pass through Hyprland or the shell.
        launch = (f"exec env XDG_CONFIG_HOME={tmp}/config XDG_CACHE_HOME={tmp}/cache "
                  f"{CHROME} --user-data-dir={profile} --class={CLASS} --ozone-platform=x11 "
                  "--no-first-run --no-default-browser-check --disable-sync --disable-background-networking "
                  "--remote-debugging-address=127.0.0.1 --remote-debugging-port=0 about:blank")
        pid = None
        try:
            hypr("eval", 'hl.exec_cmd(' + json.dumps(launch) + ',{' + RULES + '})')
            until = time.monotonic() + 18
            while time.monotonic() < until:
                time.sleep(.18)
                try:
                    pid = int(os.readlink(profile / "SingletonLock").rsplit("-", 1)[1])
                    port = int((profile / "DevToolsActivePort").read_text().splitlines()[0])
                except (FileNotFoundError, IndexError, ValueError):
                    continue
                clients = [w for w in hypr("-j", "clients") if w["pid"] == pid and w["mapped"]]
                if not clients:
                    continue
                if not all(w["workspace"]["id"] == 3 and w["class"] == CLASS for w in clients):
                    raise Unavailable("wrong_window")
                if safe_desktop() != before:
                    raise Unavailable("focus_changed")
                evidence.update(workspace=3, browser="Google Chrome", profile="temporary")
                yield f"http://127.0.0.1:{port}"
                return
            raise Unavailable("chrome_timeout")
        finally:
            stop(pid, profile)
            evidence["focus_unchanged"] = hypr("-j", "activewindow").get("address") == before
