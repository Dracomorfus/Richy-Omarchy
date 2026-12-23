"""Presentation choice for Richy signals: the desktop terminal and/or Rex."""
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from tempfile import NamedTemporaryFile


REX_IMPORT = b'require("richy.presentation")\n'


def settings_path():
    return Path.home() / ".local/share/richy/presentation.json"


def config_dir():
    if path := os.environ.get("REX_CONFIG"):
        return Path(path).expanduser().resolve().parent
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "rex"


def read():
    """Presentation options from the environment, over the saved local choice."""
    values = {"presentation": "terminal", "rex_session": "Richy"}
    try:
        data = json.loads(settings_path().read_text())
    except (OSError, ValueError):
        data = None
    if isinstance(data, dict):
        if data.get("presentation") in ("terminal", "rex"):
            values["presentation"] = data["presentation"]
        if isinstance(data.get("rex_session"), str) and data["rex_session"]:
            values["rex_session"] = data["rex_session"]
    if os.environ.get("RICHY_PRESENTATION") in ("terminal", "rex"):
        values["presentation"] = os.environ["RICHY_PRESENTATION"]
    if os.environ.get("RICHY_REX_SESSION"):
        values["rex_session"] = os.environ["RICHY_REX_SESSION"]
    return values


def write(presentation, rex_session="Richy"):
    """Save the local presentation choice for this account."""
    if presentation not in ("terminal", "rex"):
        raise ValueError("Choose presentation terminal or rex.")
    if not isinstance(rex_session, str) or not rex_session.strip():
        raise ValueError("Choose a Rex session label.")
    path = settings_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    data = {"presentation": presentation, "rex_session": rex_session.strip()}
    _put(path, (json.dumps(data, indent=2) + "\n").encode())
    return path


def _put(path, content):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        try:
            out.write(content)
            out.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def _backup(path):
    prefix = path.name + ".before-rex-" + time.strftime("%Y%m%d-%H%M%S") + "-"
    with NamedTemporaryFile(dir=path.parent, prefix=prefix, delete=False) as out:
        with path.open("rb") as source:
            shutil.copyfileobj(source, out)
        return Path(out.name)


def _lua_string(value):
    # Lua 5.1 accepts decimal byte escapes, including for non-ASCII paths.
    return '"' + "".join(chr(byte) if 32 <= byte <= 126 and byte not in (34, 92)
                         else f"\\{byte:03d}" for byte in os.fsencode(value)) + '"'


def install(root, rex_session="Richy"):
    """Install the Rex module alongside existing configuration."""
    rex_session = rex_session.strip()
    if not rex_session:
        raise ValueError("Choose a Rex session label.")
    root = Path(root).resolve()
    source = root / "presentation" / "rex"
    target = config_dir()
    init = Path(os.environ.get("REX_CONFIG") or target / "init.lua").expanduser()
    module = target / "richy" / "presentation.lua"
    plugin_target = target / "richy" / "plugin.lua"
    for path in (init, module, plugin_target):
        if os.path.lexists(path) and (path.is_symlink() or not path.is_file()):
            raise ValueError(f"Keeping existing {path}. Review it before installing the Rex plugin.")

    current = init.read_bytes() if init.is_file() else b""
    if b'-- Richy experiment: server-rendered blocks' in current and REX_IMPORT not in current:
        raise ValueError(f"{init} contains the experimental Richy config. Move that block out before reinstalling.")
    parameters = f"local root = {_lua_string(root)}\nlocal session_label = {_lua_string(rex_session)}\n"
    existing_init = current if REX_IMPORT in current else REX_IMPORT + current
    files = (
        (module, parameters.encode() + (source / "presentation.lua").read_bytes()),
        (plugin_target, (source / "richy" / "plugin.lua").read_bytes()),
        (init, existing_init),
    )
    backups = []
    for path, content in files:
        if path.is_file():
            if path.read_bytes() == content:
                continue
            backups.append(_backup(path))
        _put(path, content)
    write("rex", rex_session)
    return target, backups


def push(reason, message=None, *, rex=None, timeout=15):
    """Ask the Rex presentation to show an attention signal. True when it was sent."""
    choice = read()
    if choice["presentation"] != "rex":
        return False
    rex = rex or shutil.which("rex")
    if not rex:
        return False
    args = [rex, "--autostart=false", "-s", choice["rex_session"], "do", "richy_attention",
            "kind=" + reason, "session_label=" + choice["rex_session"]]
    if message:
        args.append("message=" + message)
    try:
        result = subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0
