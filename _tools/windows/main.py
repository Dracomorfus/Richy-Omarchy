"""Provision a local Omarchy Windows test desktop without storing a password."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import NamedTemporaryFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
VIEWER = "richyvm-windows-viewer.service"
PAUSE = "richyvm-workspace-pause.service"
SOCKET = Path("/run/richyvm-vm-pause.sock")
COMPOSE = Path("/var/lib/omarchy/windows/docker-compose.yml")
SCRIPTS = ("launch", "bin/xfreerdp3", "startup-power", "branding/watch-frame", "branding/show-cover")
ASSETS = ("branding/Connect.qml", "rdp_logon.py", "workspace.lua", "workspace-pause.py")
NEEDED = ("omarchy-windows-vm", "xfreerdp3", "quickshell", "xrandr", "hyprctl", "xprop",
          "jq", "systemctl", "desktop-file-validate", "flock", "stdbuf")
BLOCK = """
-- Richy Windows test desktop (managed by ./richy windows setup)
dofile(os.getenv("HOME") .. "/.local/share/richy/windows/workspace.lua")
-- End Richy Windows test desktop
"""


def locations():
    home = Path.home()
    config = Path(os.getenv("XDG_CONFIG_HOME") or home / ".config")
    apps = Path(os.getenv("XDG_DATA_HOME") or home / ".local/share") / "applications"
    return home / ".local/share/richy/windows", config / "systemd/user", apps, config / "hypr/hyprland.lua"


def existing_vm():
    return any(os.path.lexists(p) for p in (COMPOSE, Path.home() / ".windows",
               Path.home() / ".config/windows/credentials", Path.home() / ".config/windows/docker-compose.yml"))


def check():
    target, units, _, config = locations()
    missing = [name for name in NEEDED if not shutil.which(name)]
    probe = subprocess.run([sys.executable, "-I", "-c",
        'import gi; gi.require_version("GdkX11","3.0"); from gi.repository import Gio,GLibUnix,GdkX11'],
        capture_output=True, timeout=8)
    if probe.returncode:
        missing.append("python-gobject / gtk3")
    if not Path("/dev/kvm").exists():
        missing.append("/dev/kvm")
    if not config.is_file():
        missing.append("Hyprland Lua configuration")
    return dict(native_vm_detected=existing_vm(), missing=missing, workspace=5,
                owner_config=(Path.home() / ".config/windows/credentials").is_file(),
                shared_folder=(Path.home() / "Windows").is_dir(),
                installed=(target / "manifest.json").is_file() and (units / VIEWER).is_file(),
                startup_boost=(target / "boost").is_file(),
                pause_socket=SOCKET.is_socket(), guest_tools=(Path.home() / "Windows/RichyTools/Richy.cmd").is_file(),
                focus_tools_missing=[n for n in ("grim", "tesseract") if not shutil.which(n)])


def put(path, data, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(data)
        os.fchmod(out.fileno(), mode)
    try:
        os.replace(out.name, path)
    finally:
        Path(out.name).unlink(missing_ok=True)


def guest():
    share = Path.home() / "Windows"
    if not share.is_dir():
        raise ValueError("Complete the native VM installation and confirm ~/Windows first.")
    folder = share / "RichyTools"
    if folder.is_symlink():
        raise ValueError("Refusing a linked RichyTools folder.")
    files = {folder / n: (HERE / "guest" / n).read_bytes() for n in ("Check.cmd", "Richy.cmd")}
    for dst, data in files.items():
        if os.path.lexists(dst) and (dst.is_symlink() or not dst.is_file() or dst.read_bytes() != data):
            raise ValueError(f"Keeping existing {dst}. Review the file before staging a new copy.")
    for dst, data in files.items():
        if not dst.exists():
            put(dst, data)
    return dict(folder=str(folder), guest_check=r"Z:\RichyTools\Check.cmd",
                unc_check=r"\\host.lan\Data\RichyTools\Check.cmd", verified_in_windows=False)


def files(boost):
    target, units, apps, _ = locations()
    if any(c in str(target) for c in '"$%`\\\r\n:'):
        raise ValueError("Unsupported home path for a desktop launcher.")
    result = {target / name: (HERE / "viewer" / name).read_bytes() for name in SCRIPTS + ASSETS}
    result.update({units / name: (HERE / "viewer" / name).read_bytes() for name in (VIEWER, PAUSE)})
    if boost:
        result[target / "boost"] = b"on\n"
    for suffix, title, flag in (("", "Richy Windows", ""), ("-recover", "Recover Richy Windows", " --recover")):
        result[apps / ("richy-windows" + suffix + ".desktop")] = (
            f'[Desktop Entry]\nName={title}\nType=Application\nIcon=computer\n'
            f'Exec="{target}/launch"{flag}\nTerminal=false\nCategories=System;\n').encode()
    return result


def digest(data):
    return hashlib.sha256(data).hexdigest()


def service(*args):
    subprocess.run(["systemctl", "--user", *args], check=True, timeout=30)


def configure(args):
    target, units, _, config = locations()
    removing = args.action == "remove"
    manifest = target / "manifest.json"
    if not config.is_file() or config.is_symlink():
        raise ValueError("Expected a regular Hyprland Lua config. Your files were left intact.")
    if any(p.is_symlink() for p in (target, target / "bin", target / "branding", manifest)):
        raise ValueError("Refusing linked installation paths.")
    old = json.loads(manifest.read_text()) if manifest.exists() else {}
    if removing and not old:
        raise ValueError("No managed Richy Windows installation found.")
    if not removing:
        health = check()
        if not (health["native_vm_detected"] and health["owner_config"] and health["shared_folder"]) or health["missing"]:
            raise ValueError("Complete the native prerequisites first. Run ./richy windows check.")
        if (units / "fakedows-workspace-pause.service").exists() or (config.parent / "fakedows-vm.lua").exists():
            raise ValueError("An existing custom VM launcher was detected. Keep it and use the guest tools separately.")
        if args.pause and (not SOCKET.is_socket() or SOCKET.stat().st_uid != os.getuid()):
            raise ValueError("Install the optional owner-only pause socket before using --pause.")
    wanted = {} if removing else files(args.boost)
    allowed = files(True)
    if set(old) - {str(path) for path in allowed}:
        raise ValueError("The installation paths changed. Review the manifest.")
    for path in allowed:
        if os.path.lexists(path) and (path in wanted or str(path) in old):
            if path.is_symlink() or not path.is_file() or digest(path.read_bytes()) != old.get(str(path)):
                raise ValueError(f"Keeping conflicting or edited file {path}.")
    original = config.read_text()
    if original.count(BLOCK) != int(bool(old)):
        raise ValueError("The managed Hyprland block conflicts with this installation.")
    result = dict(action=args.action, dry_run=args.dry_run, hyprland=str(config),
                  managed_files=sorted(map(str, wanted)) if not removing else sorted(old),
                  login=args.login, pause=args.pause, boost=args.boost)
    if args.dry_run:
        return result
    subprocess.run(["systemctl", "--user", "show", "--property=Version", "--value"],
                   check=True, timeout=10, stdout=subprocess.DEVNULL)
    if subprocess.run(["systemctl", "--user", "is-active", "--quiet", VIEWER]).returncode == 0:
        raise ValueError("Close the managed viewer first. The guest can keep running.")
    if old:
        service("disable", "--now", PAUSE)
        service("disable", VIEWER)
    # Never remove the VM disk, native launcher, credentials, share or guest data.
    if removing:
        put(config, original.replace(BLOCK, "").encode(), config.stat().st_mode & 0o777)
    for path in allowed:
        if str(path) in old and path not in wanted:
            path.unlink(missing_ok=True)
    for path, data in wanted.items():
        put(path, data, 0o700 if path in {target / f for f in SCRIPTS} else 0o600)
    if removing:
        manifest.unlink()
    else:
        if not old:
            put(config, (original + BLOCK).encode(), config.stat().st_mode & 0o777)
        put(manifest, json.dumps({str(p): digest(d) for p, d in wanted.items()}, indent=2).encode())
        for path in wanted:
            if path.suffix == ".desktop":
                subprocess.run(["desktop-file-validate", path], check=True)
    service("daemon-reload")
    if args.pause:
        service("enable", "--now", PAUSE)
    if args.login:
        service("enable", VIEWER)
    result["reload"] = "Run hyprctl reload and check hyprctl configerrors."
    return result


def main():
    parser = argparse.ArgumentParser(prog="richy windows", description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("check", help="inspect local prerequisites without starting Windows")
    sub.add_parser("install", help="start the native interactive VM installer for a new guest")
    sub.add_parser("guest", help="stage the Windows navigation helper on the shared drive")
    for name in ("setup", "remove"):
        config = sub.add_parser(name, help=f"{name} the optional Richy viewer integration")
        config.add_argument("--dry-run", action="store_true")
        for flag, text in (("boost", "temporarily boost battery startup"),
                           ("pause", "use the optional Power Saver pause service"),
                           ("login", "connect on graphical login")):
            if name == "setup":
                config.add_argument("--" + flag, action="store_true", help=text)
            else:
                config.set_defaults(**{flag: False})
    for name in ("launch", "recover", "console", "test"):
        sub.add_parser(name, help={"launch": "open the Windows viewer", "recover": "replace the viewer only",
                       "console": "open the local VM recovery console in the browser",
                       "test": "prepare an Explorer and Notepad guest test"}[name])
    args = parser.parse_args()
    os.umask(0o077)
    if args.action == "install":
        if existing_vm():
            raise ValueError("Existing Windows VM or disk detected. Use check and setup.")
        if not Path("/dev/kvm").exists():
            raise ValueError("Enable hardware virtualization and check /dev/kvm first.")
        os.execvp("omarchy", ["omarchy", "windows", "vm", "install"])
    if args.action == "test":
        if not (Path.home() / "Windows").is_dir():
            raise ValueError("Check your native ~/Windows share before staging a case.")
        os.execv(ROOT / "richy", ["richy", "regress", "--prepare-windows"])
    if args.action in ("launch", "recover"):
        target = locations()[0]
        if not (target / "manifest.json").is_file():
            raise ValueError("Run ./richy windows setup first or use omarchy windows vm launch --keep-alive.")
        os.execv(target / "launch", ["launch", *(["--recover"] if args.action == "recover" else [])])
    if args.action == "console":
        if not existing_vm():
            raise ValueError("Start the native Windows VM first.")
        os.execvp("xdg-open", ["xdg-open", "http://127.0.0.1:8006/"])
    if args.action == "check":
        result = check()
    elif args.action == "guest":
        result = guest()
    else:
        result = configure(args)
    print(json.dumps(result, indent=2))
    return int(bool(result.get("missing")))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(f"Richy Windows: {error}")
