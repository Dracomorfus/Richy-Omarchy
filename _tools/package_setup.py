"""Review missing system packages before using Omarchy's optional installer."""

import shlex
import shutil
import subprocess
import sys


def choose_action(prompt):
    while True:
        try:
            value = input(prompt + " [install/skip/manual; default skip] ").strip().lower()
        except EOFError:
            return "skip"
        if value in ("i", "install", "y", "yes"):
            return "install"
        if value in ("", "s", "skip", "n", "no"):
            return "skip"
        if value in ("m", "manual"):
            return "manual"
        print("Choose install, skip, or manual.")


def manual_command(packages):
    packages = list(dict.fromkeys(packages))
    if not packages:
        return ""
    if shutil.which("pacman"):
        return "sudo pacman -S --needed -- " + shlex.join(packages)
    return "Install these packages with your distribution's package manager: " + ", ".join(packages)


def show_manual(packages):
    packages = list(dict.fromkeys(packages))
    if not packages:
        return
    if shutil.which("omarchy"):
        print("Manual steps: " + shlex.join(["omarchy", "pkg", "add", *packages]))
    else:
        print("Manual steps: " + manual_command(packages))


def install_missing(packages, *, purpose, review=True, announce=True):
    """Install named packages through Omarchy, or print manual steps without guessing."""
    packages = list(dict.fromkeys(packages))
    if not packages:
        return True

    command = ["omarchy", "pkg", "add", *packages]
    if announce:
        print(f"Missing packages for {purpose}: " + ", ".join(packages))
    if not shutil.which("omarchy"):
        if announce:
            print("Omarchy's package manager isn't available; nothing was installed.")
            show_manual(packages)
        return False

    if announce:
        print("Install action: " + shlex.join(command))
    if review:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            print("Interactive confirmation is unavailable; no packages were installed.")
            show_manual(packages)
            return False
        print("This adds system packages. Nothing is installed until you confirm.")
        action = choose_action(f"Install the missing {purpose} packages?")
        if action == "manual":
            show_manual(packages)
            return False
        if action == "skip":
            print("Skipped. No packages were installed.")
            return False
    subprocess.run(command, check=True)
    return True
