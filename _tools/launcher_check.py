"""Classify the native desktop-entry validator's result without launching the entry."""
import json
import os
from pathlib import Path
import subprocess


def check(path: Path) -> tuple[str, list[str]]:
    path = path.expanduser().absolute()
    try:
        if not path.is_file():
            return "unavailable", ["Expected a readable desktop entry file"]
        with path.open("rb"):
            pass
        result = subprocess.run(
            ["desktop-file-validate", str(path)],
            capture_output=True, text=True, errors="replace", timeout=10,
            env={**os.environ, "LC_ALL": "C"},
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "unavailable", [str(exc)]

    messages = result.stdout.splitlines() + result.stderr.splitlines()
    if result.returncode < 0 or (result.returncode and not result.stdout.strip()):
        return "unavailable", messages or [f"Validator exited with status {result.returncode}"]
    if messages or result.returncode:
        return "diagnostics", messages
    return "clean", []


def main(path: Path) -> int:
    status, messages = check(path)
    print(json.dumps({"status": status, "messages": messages}, ensure_ascii=False))
    return {"clean": 0, "diagnostics": 1, "unavailable": 2}[status]
