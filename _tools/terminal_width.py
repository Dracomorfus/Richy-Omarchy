"""Measure Richy's startup window against its Hyprland output in logical pixels."""
import json
import math
import subprocess


STARTUP_CLASS = "org.richy.Terminal.Startup"
WORKSPACE = 1


def inconclusive(reason, **details):
    return {"status": "inconclusive", "scope": "Current desktop session",
            "workspace": WORKSPACE, "fullWidth": None, "fillsUsableWidth": None,
            "reason": reason, **details}


def integer(value):
    if type(value) is not int:
        raise ValueError("Expected an integer coordinate or identifier.")
    return value


def flag(value):
    if type(value) is not bool:
        raise ValueError("Expected a window visibility flag.")
    return value


def vector(value, size):
    if not isinstance(value, list) or len(value) != size:
        raise ValueError("Unexpected geometry dimensions.")
    return [integer(n) for n in value]


def measure(clients, monitors):
    """Accept the unmodified JSON arrays from hyprctl clients and monitors."""
    try:
        if not isinstance(clients, list) or not isinstance(monitors, list):
            raise ValueError("Expected two arrays.")
        windows = []
        workspaces = set()
        for client in clients:
            if client["class"] != STARTUP_CLASS:
                continue
            if not flag(client["mapped"]) or flag(client["hidden"]):
                continue
            workspace = integer(client["workspace"]["id"])
            workspaces.add(workspace)
            if workspace == WORKSPACE:
                windows.append(client)
        if not windows:
            return inconclusive("window_missing", mappedWorkspaces=sorted(workspaces))
        if len(windows) > 1:
            return inconclusive("multiple_windows", candidateCount=len(windows))

        window = windows[0]
        monitor_id = integer(window["monitor"])
        outputs = [m for m in monitors if integer(m["id"]) == monitor_id]
        if len(outputs) != 1:
            return inconclusive("monitor_missing" if not outputs else "multiple_monitors",
                                monitorId=monitor_id)
        output = outputs[0]
        x, _ = vector(window["at"], 2)
        width, _ = vector(window["size"], 2)
        origin = integer(output["x"])
        transform = integer(output["transform"])
        pixels = integer(output["height"] if transform % 2 else output["width"])
        scale = output["scale"]
        if (not 0 <= transform <= 7 or type(scale) not in (float, int)
                or not math.isfinite(scale) or scale <= 0 or min(width, pixels) <= 0):
            raise ValueError("Invalid dimensions, transform or scale.")
        # Hyprland rounds the transformed pixel size divided by scale to logical pixels.
        display_width = math.floor(pixels / scale + 0.5)
        left, _, right, _ = vector(output["reserved"], 4)
        usable_width = display_width - left - right
        if min(left, right) < 0 or usable_width <= 0:
            raise ValueError("Invalid horizontal reserved space.")
        name = output["name"]
        if not isinstance(name, str) or not name:
            raise ValueError("Missing output name.")
    except (KeyError, TypeError, ValueError, OverflowError):
        return inconclusive("invalid_geometry")

    return {
        "status": "measured", "scope": "Current desktop session", "workspace": WORKSPACE,
        "monitor": name, "monitorId": monitor_id, "scale": scale, "transform": transform,
        "leftLogicalPx": x, "terminalWidthLogicalPx": width,
        "displayLeftLogicalPx": origin, "displayWidthLogicalPx": display_width,
        "usableLeftLogicalPx": origin + left, "usableWidthLogicalPx": usable_width,
        "fullWidth": (x, width) == (origin, display_width),
        "fillsUsableWidth": (x, width) == (origin + left, usable_width),
    }


def snapshot(query):
    reply = subprocess.run(["hyprctl", "-j", query], capture_output=True, timeout=5, check=True)
    return json.loads(reply.stdout)


def main():
    snapshots = []
    for query in ("clients", "monitors"):
        try:
            snapshots.append(snapshot(query))
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            result = inconclusive("query_failed", query=query, error=type(error).__name__)
            if isinstance(error, subprocess.CalledProcessError):
                result["exitCode"] = error.returncode
            break
    else:
        result = measure(*snapshots)
    print(json.dumps(result, allow_nan=False))
    return 0 if result["status"] == "measured" else 1
