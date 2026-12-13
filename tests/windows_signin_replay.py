"""Replay Windows sign-in and wake decisions locally without touching the VM."""
import argparse
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import runpy
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch


def cover_result(launcher, frame_at, taskbar_at, logon_at):
    main = runpy.run_path(str(launcher / "branding/watch-frame"))["main"]
    clock = 0.0
    marked = []
    events = {}
    window = object()

    def wait(_read, _write, _exception, seconds):
        nonlocal clock
        clock += seconds
        return ([1] if clock >= 125 else [], [], [])

    def emit(message, **_):
        events[message] = round(clock, 1)

    # The former watcher returned only a window. The current watcher also
    # identifies its FreeRDP process so an old client's readiness cannot match.
    inputs = {
        "os": SimpleNamespace(pidfd_open=lambda _: 1, environ={"RICHYVM_LAUNCH_PID": "1"}),
        "Gdk": SimpleNamespace(Display=SimpleNamespace(get_default=lambda: True)),
        "time": SimpleNamespace(monotonic=lambda: clock),
        "select": SimpleNamespace(select=wait),
        "query": lambda *_: "{}",
        "viewer": lambda *_: window,
        "find_viewer": lambda *_: (window, 42),
        "has_frame": lambda _: clock >= frame_at,
        "taskbar_visible": lambda _: clock >= taskbar_at,
        "logged_on": lambda _: clock >= logon_at,
        "mark_desktop_ready": lambda *_: marked.append(round(clock, 1)),
        "print": emit,
    }
    with patch.dict(main.__globals__, inputs):
        main()
    return marked, events


def wake_replaces_viewer(launcher, logon_time):
    session_type = runpy.run_path(str(launcher / "bin/xfreerdp3"))["DesktopSession"]
    session = session_type(b"")
    session.client = Mock()
    session.client.get_identifier.return_value = "42"
    session.events = Mock()
    session.show_reconnect_cover = Mock()
    session.resume_since = 100
    inputs = {
        "guest_workspace_visible": lambda _: True,
        "logged_on": lambda pid, since: pid == 42 and logon_time >= since,
    }
    with patch.dict(session.reconnect_when_visible.__globals__, inputs), redirect_stdout(StringIO()):
        session.reconnect_when_visible()
    return session.client.send_signal.called


def reconnect_during_stop(launcher):
    session_type = runpy.run_path(str(launcher / "bin/xfreerdp3"))["DesktopSession"]
    session = session_type(b"")
    session.client = Mock()
    session.client.get_identifier.return_value = "42"
    session.events = Mock()
    session.show_reconnect_cover = Mock()
    with patch.dict(session.reconnect_when_visible.__globals__, {"guest_workspace_visible": lambda _: True}):
        session.stop()
        session.reconnect_when_visible()
    return session.show_reconnect_cover.called


def hidden_viewer_stops(launcher, *, sleep, return_at):
    # Hide at 1 s, then optionally hibernate before the three-second hide timer fires.
    with patch.dict(os.environ, XDG_RUNTIME_DIR="/tmp", HYPRLAND_INSTANCE_SIGNATURE="replay"):
        watch = runpy.run_path(str(launcher / "workspace-pause.py"))["watch"]
    now = 0
    switches = [1, return_at]
    stops = []
    events = MagicMock()
    events.__enter__.return_value = events
    events.recv.return_value = b"workspacev2>>1,1\n"

    class Finished(Exception):
        pass

    def wait(sources, _write, _error, timeout):
        nonlocal now
        if not switches:
            raise Finished
        if timeout is None or switches[0] <= now + timeout:
            now = switches.pop(0)
            return [sources[0]], [], []
        now += timeout
        return [], [], []

    def run(argv, **_):
        if "stop" in argv:
            stops.append(now)

    record = {"sleep_seconds": 3600, "disconnected": True}
    win = {"pid": 42, "workspace": {"id": 5}}
    state = lambda: "hidden" if 1 <= now < return_at else "visible"
    fake = {
        "select": SimpleNamespace(select=wait), "time": SimpleNamespace(monotonic=lambda: now),
        "connect": lambda _: events, "subprocess": SimpleNamespace(Popen=MagicMock(), PIPE=-1, run=run),
        "host_sleep_seconds": lambda: 3600 if sleep and now >= 3 else 0,
        "read_pause": lambda: None, "remember_pause": lambda **_: record,
        "power_saver_active": lambda: True, "view_state": state, "managed_viewer": lambda: win,
        "visible_workspaces": lambda: {5} if state() == "visible" else {1},
        "viewer_ready": lambda _: True, "PAUSED_SESSION": Mock(),
    }
    try:
        with patch.dict(watch.__globals__, fake):
            watch()
    except Finished:
        pass
    return stops


def evaluate(launcher, check):
    never = float("inf")
    cases = [
        ("Busy Welcome", 0, never, never, None),
        ("Late desktop", 0, 83, 82, (83, 87)),
        ("Full-screen signed-in app", 0, never, 3, (60, 64)),
        ("Taskbar after confirmed logon", 0, 4, 3, (4, 5)),
        ("Logon after visible taskbar", 0, 1, 6, (6, 7)),
        ("Taskbar without a logon notification", 0, 1, never, (10, 12)),
        ("Black frame, then desktop", 70, 88, never, (88, 93)),
    ]
    for name, frame, taskbar, logon, expected in cases:
        marked, events = cover_result(launcher, frame, taskbar, logon)
        print(f"{name}: ready at {marked or 'never'}, watcher signals {events}")
        if check:
            if expected is None:
                assert not marked and 15 <= events["unconfirmed"] < 16, name
            else:
                assert len(marked) == 1 and expected[0] <= marked[0] < expected[1], name
    replacements = [wake_replaces_viewer(launcher, t) for t in (70, 103)]
    print(f"Replace a stale viewer / replace a viewer confirmed after wake: {replacements}")
    if check:
        assert replacements == [True, False]
    cover = reconnect_during_stop(launcher)
    fast = hidden_viewer_stops(launcher, sleep=True, return_at=7)
    away = hidden_viewer_stops(launcher, sleep=True, return_at=30)
    ordinary = hidden_viewer_stops(launcher, sleep=False, return_at=7)
    print(f"Reconnect cover during stop: {cover}. Hidden viewer stop times (quick wake / away after wake / ordinary switch): {fast} / {away} / {ordinary}")
    if check:
        assert not cover and not fast
        assert len(away) == 1 and 7 < away[0] < 30 and ordinary == [4]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, help="Also report results for a saved launcher")
    parser.add_argument("--launcher", type=Path, default=Path(__file__).resolve().parents[1] / "_tools/windows/viewer")
    args = parser.parse_args()
    if args.baseline:
        print("Baseline")
        evaluate(args.baseline, check=False)
    print("Installed launcher")
    evaluate(args.launcher, check=True)
