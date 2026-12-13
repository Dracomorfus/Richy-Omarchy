"""Present Richy's two attention signals in its existing desktop terminal."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time


RUNTIME = Path(__file__).resolve().parents[1] / ".richy-runtime"
MUX = ["tmux", "-L", "richy-agent"]
CLASS = r"^org[.]richy[.]Terminal([.]Startup)?$"


def draw():
    width, height = os.get_terminal_size()
    # Two vertical samples per cell give the diagonal strokes a smooth edge.
    size = max(5, min(width - 8, (height - 5) * 2))
    left = max(0, (width - size - 4) // 2)
    top = max(0, (height - (size + 1) // 2 - 3) // 2)

    def ink(x, y):
        for ax, ay, bx, by in ((0.08, 0.53, 0.36, 0.81), (0.36, 0.81, 0.90, 0.16)):
            dx, dy = bx - ax, by - ay
            t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
            if (x - ax - t * dx) ** 2 + (y - ay - t * dy) ** 2 <= 0.065 ** 2:
                return True
        return False

    frame = ["\033[?25l\033[48;2;16;33;29m\033[2J\033[38;2;120;250;170m"]
    for row in range((size + 1) // 2):
        y = 2 * row
        line = "".join(" ▀▄█"[ink(x / size, y / size) + 2 * ink(x / size, (y + 1) / size)]
                       for x in range(size))
        if row == size // 4:
            line += "  🙂"
        frame.append(f"\033[{top + row + 1};{left + 1}H{line}")
    hint = "Press any key"
    frame.append(f"\033[{min(height, top + (size + 1) // 2 + 2)};{max(1, (width - len(hint)) // 2 + 1)}H"
                 f"\033[38;2;218;235;224m{hint}")
    sys.stdout.write("".join(frame))
    sys.stdout.flush()


def focus():
    # A decorative screensaver can hold focus even after a workspace switch.
    # The session lock is separate; leave the queued display behind it.
    locked = json.loads(subprocess.check_output(["hyprctl", "-j", "locked"]))["locked"]
    if not locked:
        subprocess.run(["pkill", "-u", str(os.getuid()), "-f",
                        "^/usr/lib/omarchy-screensaver/omarchy-screensaver( |$)"], check=False)
    command = ["omarchy", "hyprland", "focus", "app", CLASS]
    if subprocess.run(command).returncode:
        subprocess.run(["systemctl", "--user", "start", "richy-terminal.service"], check=True, timeout=10)
        for _ in range(40):
            if subprocess.run(command).returncode == 0:
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("Richy Terminal did not appear.")
    subprocess.run([*MUX, "select-window", "-t", "richy:Agent"], check=True)


def focused_client():
    window = json.loads(subprocess.check_output(["hyprctl", "-j", "activewindow"]))
    lines = subprocess.check_output([*MUX, "list-clients", "-t", "richy", "-f", "#{==:#{client_control_mode},0}",
                                     "-F", "#{client_activity} #{client_pid} #{client_name}"], text=True)
    clients = sorted((line.split(maxsplit=2) for line in lines.splitlines()),
                     key=lambda client: int(client[0]), reverse=True)
    for _, pid, name in clients:
        # A second Richy window can be attached to the same tmux session.
        while int(pid) > 1:
            if int(pid) == window.get("pid"):
                return name
            try:
                pid = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1]
            except FileNotFoundError:
                break
    if clients:
        return clients[0][2]
    raise RuntimeError("No desktop terminal is attached to Richy.")


def take_request():
    claimed = RUNTIME / "displaying"
    try:
        (RUNTIME / "attention").replace(claimed)
    except FileNotFoundError:
        return None
    try:
        fd = os.open(claimed, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            return stream.read(9)
    finally:
        claimed.unlink(missing_ok=True)


def present():
    popup = None
    client = None
    while True:
        reason = take_request()
        if reason in (b"question", b"done"):
            focus()
            target = focused_client() if reason == b"done" else None
            if popup and popup.poll() is None and target != client:
                subprocess.run([*MUX, "display-popup", "-C", "-c", client], check=False)
                popup.wait(timeout=3)
            if target and (not popup or popup.poll() is not None):
                client = target
                popup = subprocess.Popen([*MUX, "display-popup", "-kB", "-c", client,
                                          "-w", "80%", "-h", "80%", "-s", "bg=#10211d",
                                          sys.executable, "-I", str(Path(__file__).resolve()), "--draw"])
        if not popup:
            return
        if popup.poll() is not None:
            if popup.returncode:
                raise RuntimeError("Could not show the Richy completion popup.")
            return
        time.sleep(0.3)


if __name__ == "__main__":
    if sys.argv[1:] == ["--draw"]:
        draw()
    else:
        present()
