"""Thin adapters for the independent Windows and Omarchy checkouts."""

import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WINDOWS = (ROOT / "Richy.cmd").is_file()
if str(ROOT / "_tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "_tools"))
import task_state

if WINDOWS:
    from native import fcntl
else:
    import fcntl


@contextmanager
def lock(path, blocking=True):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        flags = fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB)
        fcntl.flock(handle, flags)
        yield


def validate(value, source):
    task_state.validate(value, source)


def write_fact(path, field, value, expected):
    from .engine import ordinary

    marker = path.with_suffix(".lock")
    ordinary(marker)
    with lock(marker):
        ordinary(path)
        records = task_state.read(path)
        if records.get(field) != expected:
            raise ValueError("Concurrent update to this fact")
        records[field] = value
        task_state.save_json(path, records)


def locations():
    if WINDOWS:
        from native import home, local

        root = home()
        import hashlib

        tag = hashlib.sha256(os.fsencode(str(root))).hexdigest()[:16]
        return root, local() / "peers" / tag, "Windows", root / "state"
    state = task_state.state_folder(ROOT)
    root = state.parents[1]
    return root, root / ".richy-runtime" / "peer", "Linux", state


def engine():
    from .engine import Engine

    return Engine(*locations())


def enabled():
    try:
        track = locations()[1] / "settings.json"
        return track.is_file() and json.loads(track.read_bytes()).get("enabled", False)
    except (ValueError, OSError):
        return False


def cli():
    return [sys.executable, "-B", str(ROOT / ("richy.py" if WINDOWS else "richy"))]
