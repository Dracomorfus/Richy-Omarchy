"""Install the optional Omarchy launcher and user units for one checkout."""
import os
import shutil
import subprocess
from pathlib import Path

UNITS = ("richy-terminal.service", "richy-attention.service", "richy-attention.path")
REQUIRED = ("codex", "tmux", "omarchy", "omarchy-launch-tui", "xdg-terminal-exec",
            "hyprctl", "systemctl", "desktop-file-validate")


def required(client):
    return (client, *REQUIRED[1:])


def plan(root, client="codex"):
    missing = [name for name in required(client) if not shutil.which(name)]
    if missing:
        raise ValueError("Missing desktop commands: " + ", ".join(missing))
    home = Path.home()
    link = home / ".local/share/richy/checkout"
    if any(c in str(link) for c in '"$\x60\\%\r\n'):
        raise ValueError("This home directory cannot be used in the desktop entry.")
    if os.path.lexists(link) and (not link.is_symlink() or link.resolve() != root):
        raise ValueError(f"Another checkout already owns {link}.")
    desktop = Path(os.getenv("XDG_DATA_HOME") or home / ".local/share") / "applications/richy-terminal.desktop"
    unit_dir = Path(os.getenv("XDG_CONFIG_HOME") or home / ".config") / "systemd/user"
    files = {unit_dir / name: (root / "_tools" / name).read_text() for name in UNITS}
    files[desktop] = f"""[Desktop Entry]
Type=Application
Name=Richy Terminal
Comment=Talk or type to your Omarchy workspace agent
Exec=omarchy-launch-tui --app-id=org.richy.Terminal --title=Richy "{link}/_tools/terminal"
Path={link}
Icon=utilities-terminal
Terminal=false
Categories=System;TerminalEmulator;
Keywords=Richy;ICM;Agent;Voice;Skills;
"""
    for path, text in files.items():
        if os.path.lexists(path) and (path.is_symlink() or not path.is_file() or path.read_text() != text):
            raise ValueError(f"Keeping existing {path}. Review it before installing the new launcher.")
    return link, desktop, files


def install(root, client="codex"):
    link, desktop, files = plan(root, client)
    link.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not link.is_symlink():
        link.symlink_to(root, target_is_directory=True)
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            with path.open("x") as out:
                out.write(text)
    subprocess.run(["desktop-file-validate", desktop], check=True)
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "--user", "enable", "--now", "richy-attention.path"], check=True)
    subprocess.run(["systemctl", "--user", "is-active", "--quiet", "richy-attention.path"], check=True)
