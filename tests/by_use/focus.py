"""Opt-in focus test for the signed-in XWayland guest on workspace 5.

Use only Win+R and Escape. Never type text or run a command in the guest.
The on-screen crop and OCR stay in memory.
"""
import ctypes as c
import json
import subprocess
import time


def output(*args, data=None):
    return subprocess.check_output(args, input=data, timeout=5, stderr=subprocess.DEVNULL)


def viewer():
    w = json.loads(output("hyprctl", "-j", "activewindow"))
    if (w.get("class") != "xfreerdp" or w.get("title") != "Windows VM - Omarchy"
            or not w.get("xwayland") or w["workspace"]["id"] != 5 or w.get("hidden")
            or json.loads(output("hyprctl", "-j", "locked"))["locked"]):
        raise ValueError("No focused viewer")
    return w


def is_run(frame):
    text = output("tesseract", "stdin", "stdout", "--psm", "6", data=frame).lower()
    return b"type the name" in text and (b"program" in text or b"folder" in text)


def exercise():
    initial = viewer()
    x = c.CDLL("libX11.so.6")
    xt = c.CDLL("libXtst.so.6")
    x.XOpenDisplay.restype = c.c_void_p
    display = c.c_void_p(x.XOpenDisplay(None))
    if not display:
        return "blocked"

    def verify():
        w = c.c_ulong()
        x.XGetInputFocus(display, c.byref(w), c.byref(c.c_int()))
        name = c.c_char_p()
        if w.value > 1:
            x.XFetchName(display, w, c.byref(name))
        if name.value != b"Windows VM - Omarchy" or viewer()["address"] != initial["address"]:
            raise ValueError("Viewer lost focus")

    def visible():
        verify()
        left, top = initial["at"]
        width, height = initial["size"]
        geometry = f"{left + 66},{top + height - 262} 348x50"
        frame = output("grim", "-s", "1", "-g", geometry, "-")
        return is_run(frame)

    def key(symbol, down):
        code = x.XKeysymToKeycode(display, x.XStringToKeysym(symbol))
        if not code or not xt.XTestFakeKeyEvent(display, code, int(down), 0):
            raise ValueError("Input unavailable")
        x.XSync(display, 0)
        time.sleep(.03)

    try:
        if visible():
            return "blocked"
        verify()
        key(b"Super_L", True)
        try:
            key(b"r", True)
            key(b"r", False)
        finally:
            key(b"Super_L", False)
        time.sleep(1)
        if not any(visible() for _ in range(3)):
            return "unverified"
        verify()
        key(b"Escape", True)
        key(b"Escape", False)
        time.sleep(.7)
        return "fail" if visible() or visible() else "pass"
    finally:
        x.XCloseDisplay(display)


if __name__ == "__main__":
    try:
        status = exercise()
    except (ValueError, OSError, KeyError, subprocess.SubprocessError):
        status = "blocked"
    print(json.dumps({"status": status}))
    raise SystemExit(0 if status == "pass" else 1)
