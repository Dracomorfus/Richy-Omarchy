"""Opt-in desktop commands, keyboard shortcuts and session startup for one checkout."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import NamedTemporaryFile
import time

import install_desktop
import voice_setup

HERE = Path(__file__).resolve().parent
START = "\n-- BEGIN Richy desktop options\n"
END = "-- END Richy desktop options\n"
DEFAULT = "SUPER+GRAVE"
LABELS = {"shortcut": "Toggle Richy drop-down", "terminal_shortcut": "Open Richy Terminal"}
MASK = {"SUPER": 64, "CTRL": 4, "ALT": 8, "SHIFT": 1}
# Hyprland can report a physical key rather than a keysym.
CODES = {49: "GRAVE", 36: "RETURN", 65: "SPACE", 23: "TAB", 95: "F11", 96: "F12"}
for start, row in [(10, "1234567890"), (24, "QWERTYUIOP"), (38, "ASDFGHJKL"), (52, "ZXCVBNM")]:
    CODES.update(enumerate(row, start))
CODES.update({66 + i: f"F{i}" for i in range(1, 11)})


def arguments(parser):
    group = parser.add_argument_group("optional desktop setup")
    for flag, help_text in [
        ("global-command", "link richy in ~/.local/bin"),
        ("autostart", "start a full-width terminal on workspace 1 at login"),
        ("dropdown", "enable the shared drop-down (default SUPER+GRAVE)"),
    ]:
        group.add_argument("--" + flag, action=argparse.BooleanOptionalAction, help=help_text)
    group.add_argument("--shortcut", help="drop-down chord such as SUPER+CTRL+R (enables it)")
    group.add_argument("--terminal-shortcut", help="open a regular terminal with a chord, or off")
    group.add_argument("--replace-quake", action="store_true", help="allow replacing Omarchy's default Quake toggle")
    group.add_argument("--voice", action="store_true", help="install and verify local F8 dictation")
    group.add_argument("--desktop-plan", action="store_true", help="preview desktop changes without writing files")


def requested(args):
    return (args.desktop or args.voice or args.replace_quake or args.desktop_plan or
            any(getattr(args, key) is not None for key in
                ("global_command", "autostart", "dropdown", "shortcut", "terminal_shortcut")))


def chord(value):
    parts = [token.strip().upper() for token in value.split("+")]
    key = parts.pop()
    key = {"CODE:49": "GRAVE", "BACKTICK": "GRAVE", "`": "GRAVE", "ENTER": "RETURN"}.get(key, key)
    if (key not in CODES.values() or not set(parts) <= MASK.keys()
            or len(parts) != len(set(parts)) or not set(parts) & {"SUPER", "CTRL", "ALT"}):
        raise ValueError("Use SUPER, CTRL or ALT, optional SHIFT and one letter, digit, F1-F12, SPACE, TAB, RETURN or GRAVE.")
    return "+".join([m for m in MASK if m in parts] + [key])


def matches(row, shortcut):
    *mods, key = shortcut.split("+")
    code = row.get("keycode", 0)
    name = row.get("key", "").upper()
    if name.startswith("CODE:") and name[5:].isdigit():
        code = int(name[5:])
    return (not row.get("submap") and row.get("modmask") == sum(MASK[m] for m in mods)
            and CODES.get(code, name) == key)


def hypr(*args):
    return subprocess.check_output(["hyprctl", *args], text=True, timeout=10).strip()


def bindings():
    rows = json.loads(hypr("-j", "binds"))
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("Could not read active Hyprland shortcuts.")
    return rows


def check_conflicts(old, new, rows):
    for field in LABELS:
        value = new[field]
        if not value:
            continue
        for row in rows:
            if not matches(row, value):
                continue
            label = row.get("description")
            if any(old[k] == value and desc == label for k, desc in LABELS.items()):
                continue
            if field == "shortcut" and value == DEFAULT and label == "Toggle Quake console":
                if new["replace_quake"]:
                    continue
                raise ValueError("SUPER+GRAVE toggles the Quake console. Choose --shortcut or explicitly pass --replace-quake.")
            raise ValueError(f"{value} already bound to {label or 'another action'}. Choose a different shortcut.")


def render(options):
    commands = []
    if options["autostart"]:
        commands.append((HERE / "richy-startup.lua").read_text())
    for field, label in LABELS.items():
        value = options[field]
        if not value:
            continue
        key = value.replace("GRAVE", "code:49").replace("+", " + ")
        if field == "shortcut":
            method = "rebind" if options["replace_quake"] else "bind"
            commands.append(f'o.{method}("{key}", "{label}", hl.dsp.workspace.toggle_special("richy"))')
            commands.append((HERE / "richy-dropdown.lua").read_text())
        else:
            action = "omarchy hyprland focus app '^org[.]richy[.]Terminal([.]Startup)?$' || systemctl --user start richy-terminal.service"
            commands.append(f'o.bind("{key}", "{label}", "{action}")')
    if not commands:
        return ""
    return START + "do\n" + "\n".join(commands) + "\nend\n" + END


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def read_options(root):
    path = Path.home() / ".local/share/richy/desktop-options.json"
    options = dict(global_command=False, shortcut=None, terminal_shortcut=None, autostart=False,
                   replace_quake=False, block=digest(""))
    if path.is_symlink():
        raise ValueError(f"Keeping existing {path}.")
    if path.exists():
        data = json.loads(path.read_text())
        if not isinstance(data, dict) or data.pop("checkout", None) != str(root) or data.keys() != options.keys():
            raise ValueError("Another checkout or version owns the desktop options.")
        if any(type(data[k]) is not bool for k in ("global_command", "autostart", "replace_quake")):
            raise ValueError("Invalid desktop preference.")
        for field in LABELS:
            if data[field] is not None and (not isinstance(data[field], str) or chord(data[field]) != data[field]):
                raise ValueError("Invalid saved shortcut.")
        options.update(data)
    return path, options


def status(root):
    try:
        _, current = read_options(root)
    except (ValueError, OSError, TypeError, AttributeError):
        return {"managed": False, "problem": "Review ~/.local/share/richy/desktop-options.json"}
    current.pop("block")
    current["voice_files"] = voice_setup.ready()
    command = shutil.which("richy")
    current["global_on_path"] = bool(command and Path(command).resolve() == root / "_tools/terminal")
    return current


def edit_config(config, old, new):
    if config.is_symlink() or not config.is_file():
        raise ValueError(f"Expected a regular Omarchy Lua configuration at {config}.")
    text = config.read_bytes().decode()
    left, marker, tail = text.partition(START)
    block = ""
    if marker:
        interior, end, right = tail.partition(END)
        block = marker + interior + end
        if not end or START in tail or END in right:
            raise ValueError("Review duplicate or incomplete Richy desktop markers.")
    if digest(block) != old["block"] or (not marker and END in text):
        raise ValueError("Keeping edited or missing Richy desktop block. Review hyprland.lua.")
    replacement = render(new)
    new["block"] = digest(replacement)
    return text, left + replacement + (right if marker else "")


def put(path, data, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    try:
        os.chmod(tmp.name, mode)
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def reload_config(options):
    hypr("reload")
    for _ in range(20):
        time.sleep(.1)
        if hypr("configerrors"):
            raise ValueError("Hyprland reported configuration errors.")
        rows = bindings()
        if all([r.get("description") for r in rows if matches(r, options[k])] == [desc]
               if options[k] else not any(r.get("description") == desc for r in rows)
               for k, desc in LABELS.items()):
            return
    raise ValueError("Hyprland did not confirm the requested shortcuts.")


def configure(root, args, ask=None):
    if not requested(args) and ask is None:
        return
    path, old = read_options(root)
    new = old.copy()
    if ask:
        args.global_command = ask("Install the richy command in ~/.local/bin?", old["global_command"])
        if not args.global_command and not old["global_command"]:
            args.global_command = None
        args.autostart = ask("Start Richy on workspace 1 at login?", old["autostart"])
        args.dropdown = ask("Enable the shared Richy drop-down?", bool(old["shortcut"]))
        if args.dropdown:
            default = old["shortcut"] or DEFAULT
            args.shortcut = input(f"Drop-down shortcut [{default}] ").strip() or default
            if chord(args.shortcut) == DEFAULT and not old["replace_quake"]:
                args.replace_quake = ask("Allow replacing the default Super + backtick Quake toggle?")
                if not args.replace_quake:
                    args.shortcut = input("Another drop-down shortcut, or Enter to skip: ").strip() or None
                    args.dropdown = bool(args.shortcut)
        default = old["terminal_shortcut"] or "off"
        args.terminal_shortcut = input(f"Regular terminal shortcut or off [{default}] ").strip() or default
        args.voice = args.voice or ask("Set up F8 dictation? May install uv, curl, libpulse, Vosk and a 40 MB English model.")
    if args.global_command is not None:
        new["global_command"] = args.global_command
    if args.autostart is not None:
        new["autostart"] = args.autostart
    if args.dropdown is False:
        if args.shortcut is not None:
            raise ValueError("Use either --no-dropdown or --shortcut.")
        new["shortcut"] = None
    elif args.shortcut is not None or args.dropdown:
        default = DEFAULT if args.replace_quake else old["shortcut"] or DEFAULT
        new["shortcut"] = chord(args.shortcut if args.shortcut is not None else default)
    if args.terminal_shortcut is not None:
        new["terminal_shortcut"] = (None if args.terminal_shortcut.lower() == "off"
                                    else chord(args.terminal_shortcut))
    if new["shortcut"] and new["shortcut"] == new["terminal_shortcut"]:
        raise ValueError("Choose different shortcuts for the terminal and drop-down.")
    if args.replace_quake and new["shortcut"] != DEFAULT:
        raise ValueError("--replace-quake applies only to the default SUPER+GRAVE drop-down.")
    new["replace_quake"] = new["shortcut"] == DEFAULT and (args.replace_quake or old["replace_quake"])
    home = Path.home()
    link = home / ".local/bin/richy"
    target = root / "_tools/terminal"
    have_link = link.is_symlink() and link.readlink() == target
    if args.global_command is not None:
        if os.path.lexists(link) and not (old["global_command"] and have_link):
            raise ValueError(f"Keeping existing command {link}.")
        other = shutil.which("richy")
        if args.global_command and other and Path(other) != link:
            raise ValueError(f"Keeping existing richy command at {other}.")
    config = Path(os.getenv("XDG_CONFIG_HOME") or home / ".config") / "hypr/hyprland.lua"
    changing = (any(getattr(args, field) is not None for field in
                    ("dropdown", "shortcut", "terminal_shortcut", "autostart")) or args.replace_quake)
    changing = changing and any(new[k] or old[k] for k in (*LABELS, "autostart"))
    before = after = None
    if changing:
        before, after = edit_config(config, old, new)
        if hypr("configerrors"):
            raise ValueError("Fix existing Hyprland configuration errors first.")
        check_conflicts(old, new, bindings())
    install_base = args.desktop or (changing and any(new[k] for k in (*LABELS, "autostart")))
    if install_base:
        if not args.desktop_plan:
            install_desktop.ensure_dependencies(
                getattr(args, "client", "codex"),
                review=not getattr(args, "non_interactive", False),
            )
        install_desktop.plan(root, getattr(args, "client", "codex"))
    if args.desktop_plan:
        print(json.dumps({"desktop": install_base, "voice_install": args.voice,
                          "config_change": before != after,
                          **{k: v for k, v in new.items() if k != "block"}}, indent=2))
        return
    if args.voice:
        voice_setup.install()
    if install_base:
        install_desktop.install(root, getattr(args, "client", "codex"))
    if not changing and args.global_command is None:
        return
    made_link = removed_link = wrote_config = False
    try:
        if args.global_command and not have_link:
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(target)
            made_link = True
        elif args.global_command is False and have_link:
            link.unlink()
            removed_link = True
        if before != after:
            if config.read_bytes().decode() != before:
                raise ValueError("Hyprland configuration changed during setup. Retry.")
            mode = config.stat().st_mode & 0o777
            put(config, after, mode)
            wrote_config = True
            reload_config(new)
        if old != new:
            put(path, json.dumps(dict(new, checkout=str(root)), indent=2) + "\n", 0o600)
    except BaseException:
        if made_link and link.is_symlink() and link.readlink() == target:
            link.unlink()
        if removed_link and not os.path.lexists(link):
            link.symlink_to(target)
        if wrote_config and config.read_bytes().decode() == after:
            put(config, before, mode)
            hypr("reload")
        raise
    if new["global_command"] and not shutil.which("richy"):
        print('Add ~/.local/bin to your shell PATH, then open a new terminal.')
