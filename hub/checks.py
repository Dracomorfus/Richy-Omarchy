"""Offline Hub checks. Accept a single JSON record and never echo its values."""

import json
import re
import sys
import unicodedata


EXAMPLES = {
    "connection": {"link": True, "route": True, "endpoint": True, "service": True},
    "navigation": {"focus": "composer", "action": "submit", "text": "Open the project"},
    "handoff": {"pending": False, "writer": None, "local_rev": 2, "hub_rev": 2},
    "chats": {"indexed": 2, "saved": 2, "unique": 2},
    "paths": {"paths": ["Notes.md", "Docs/Intro.md"]},
    "privacy": {"fields": ["topic", "date", "count"], "reviewed": True},
}
STEPS = {
    "connection": (
        "Check the network link on this device.",
        "Check the route to the Hub, including the VPN if needed.",
        "Check whether the configured host and port are reachable.",
        "Check HTTPS, the Hub service and device approval.",
    ),
    "navigation": (
        "Focus the chat composer.",
        "Submit only on explicit input.",
        "Remove empty input and terminal control sequences.",
    ),
    "handoff": (
        "Finish interrupted work and pending saves on the original device.",
        "Save and release the project on the current writer.",
        "Pull the latest revision and compare both revision numbers.",
    ),
    "chats": (
        "Supply nonnegative integer counts for the inventory.",
        "Compare the chat index with the saved turns.",
        "Check for duplicate exchanges before importing.",
    ),
    "paths": (
        "Supply at least one relative document path.",
        "Use portable relative paths without drive letters or traversal.",
        "Resolve case, file and directory conflicts before copying.",
    ),
    "privacy": (
        "Review the aggregate fields before exporting.",
        "Only topic, date and count may appear, each at most once.",
    ),
}
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def submission(text, *, action, focus):
    return (
        focus == "composer" and action == "submit" and isinstance(text, str)
        and bool(text.strip()) and not CONTROL.search(text)
    )


def path_issue(paths):
    steps = STEPS["paths"]
    if not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths):
        return steps[0]
    seen = {}
    for name in paths:
        if len(name) > 220 or name != unicodedata.normalize("NFC", name):
            return steps[1]
        parts = name.split("/")
        prefix = ""
        for i, part in enumerate(parts):
            if (
                not part or part in (".", "..") or part.endswith((" ", "."))
                or re.search(r'[\\:*?"<>|\x00-\x1f\x7f]', part)
                or re.fullmatch(
                    r"con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]|conin\$|conout\$",
                    part.split(".")[0].casefold(),
                )
            ):
                return steps[1]
            prefix += "/" + part
            folded = prefix.casefold()
            directory = i < len(parts) - 1
            if folded in seen and (not directory or seen[folded] != (prefix, True)):
                return steps[2]
            seen[folded] = (prefix, directory)
    return None


def issue(kind, data):
    if type(data) is not dict or kind not in EXAMPLES or data.keys() != EXAMPLES[kind].keys():
        return "Invalid fields. Compare the record with the example."
    steps = STEPS[kind]
    if kind == "paths":
        return path_issue(data["paths"])
    if kind == "connection":
        checks = [data[k] is True for k in ("link", "route", "endpoint", "service")]
    elif kind == "navigation":
        checks = [data["focus"] == "composer", data["action"] == "submit", submission(**data)]
    elif kind == "handoff":
        a, b = data["local_rev"], data["hub_rev"]
        checks = [
            data["pending"] is False, data["writer"] is None,
            type(a) is int and type(b) is int and a == b > 0,
        ]
    elif kind == "chats":
        checks = [
            all(type(n) is int and n >= 0 for n in data.values()),
            data["indexed"] == data["saved"], data["saved"] == data["unique"],
        ]
    else:
        fields = data["fields"]
        checks = [
            data["reviewed"] is True,
            type(fields) is list and bool(fields)
            and all(v in ("topic", "date", "count") for v in fields)
            and len(set(fields)) == len(fields),
        ]
    return next((step for valid, step in zip(checks, steps) if not valid), None)


def distinct(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def inspect_input(kind, stream):
    raw = stream.read(65537)
    if len(raw) > 65536:
        return "Input exceeds 64 KiB."
    try:
        return issue(kind, json.loads(raw, object_pairs_hook=distinct))
    except (ValueError, RecursionError):
        return "Invalid JSON input."


def template(kind):
    return "\n".join([
        "# Hub " + kind + " check", "", "## Reproduce", "",
        "Device and version", "", "Expected result", "", "Observed result", "",
        "## Checklist", "", *("- [ ] " + text for text in STEPS[kind]),
        "", "## Verify", "", "Result on the original device", "",
        "Result on a second device", "", "Next action and owner", "",
    ])


def standalone(kind):
    problem = inspect_input(kind, sys.stdin.buffer)
    print(problem or "OK")
    return int(problem is not None)
