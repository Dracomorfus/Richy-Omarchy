"""Inspect the host or walk through the native Windows and Android installers."""
import argparse
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys

from phone import performance

ROOT = Path(__file__).resolve().parents[1]


def run(*args, read=False):
    command = [ROOT / "richy", *args]
    if read:
        probe = subprocess.run(command, stdout=subprocess.PIPE, timeout=30)
        if not (args == ("windows", "check") and probe.returncode == 1 and probe.stdout):
            probe.check_returncode()
        return json.loads(probe.stdout)
    subprocess.run(command, check=True)


def space(path):
    while not path.exists():
        path = path.parent
    return shutil.disk_usage(path).free // 2**30


def inspect():
    phone = run("phone", "check", read=True)
    win = run("windows", "check", read=True)
    host = performance.capacity()
    host.update(kvm=phone["kvm"], arch=platform.machine(),
                android_free_gib=space(Path(phone["sdk"])), windows_free_gib=space(Path.home() / ".windows"))
    plan = performance.budgets(**{k: host[k] for k in ("cpus", "total_mib", "available_mib")})
    plan["host"] = host
    plan["installed"] = {"android": phone["android"], "windows": win["native_vm_detected"]}
    plan["windows_viewer_missing"] = win["missing"]
    plan["blocked"] = {}
    for name, minimum in (("android", 9), ("windows", 74)):
        issues = []
        if not host["kvm"]:
            issues.append("Check /dev/kvm access and firmware virtualization on the host")
        if host["arch"] != "x86_64":
            issues.append("Requires x86_64")
        if not plan[name]:
            issues.append("Windows requires at least 2 CPUs and 4 GiB of usable RAM" if name == "windows"
                          else "Insufficient CPU or available memory, close other VMs and retry")
        if not plan["installed"][name] and host[name + "_free_gib"] < minimum:
            issues.append(f"Free at least {minimum} GiB for a new installation")
        if name == "windows" and not win["native_vm_detected"] and not shutil.which("omarchy-windows-vm"):
            issues.append("Native Omarchy Windows VM installer is missing")
        plan["blocked"][name] = issues
    if plan["windows"]:
        plan["windows"]["disk_gib"] = 64
        plan["windows"]["guidance"] = (
            "Full CPU and RAM ceilings assume host priority and working memory reclamation. "
            "Native choices are installer limits. Leave room for Omarchy during boot."
        )
    return plan


def guide(name, yes):
    plan = inspect()
    if plan["blocked"][name]:
        raise ValueError("; ".join(plan["blocked"][name]))
    spec = plan[name]
    if name == "android":
        print(f'Android on demand • {spec["cores"]} vCPUs, {spec["ram_mib"]} MiB RAM')
        print("Close Richy Phone to release a device it started. No resources are reserved while stopped.")
        if not plan["installed"][name]:
            if not yes("Open Google's SDK terms and install Android 16 for this user (1.2 GB download)?"):
                return
            run("phone", "setup", "android")
            if not run("phone", "check", read=True)["android"]:
                raise ValueError("Android SDK check failed.")
        else:
            print("Reusing the installed Android SDK. The next cold boot recalculates resources.")
        if yes("Install the Richy Phone desktop launcher?"):
            run("phone", "setup", "desktop")
        if yes("Boot an idle phone, test Settings and stop the test device?"):
            run("test-use", "run", "android")
        print("Run ./richy phone start --window to open the emulator.")
        return
    print(f'Optimized Windows ceiling • {spec["cores"]} vCPUs, {spec["ram_mib"]} MiB RAM')
    print("Full capacity assumes host CPU priority and working guest memory reclamation.")
    print("Leave boot headroom. Avoid running both guests at peak load.")
    if not plan["installed"][name]:
        print(f'Largest stock Omarchy choices: {spec["native_ram_gib"]}G RAM, '
              f'{spec["native_cores"]} cores. Use a 64G disk, a unique password and your own license.')
        print("Choose less RAM for a fixed allocation if the host would run short.")
        if not yes("Start the native Windows installer now?"):
            return
        run("windows", "install")
    else:
        print("Keeping existing Windows storage and resource settings. Sizes above are advisory.")
    win = run("windows", "check", read=True)
    if not all(win[k] for k in ("native_vm_detected", "owner_config", "shared_folder")):
        raise ValueError("Finish native Windows setup and verify ~/Windows before continuing.")
    if win["missing"]:
        print("Optional viewer dependencies missing:", ", ".join(win["missing"]))
    elif not win["installed"] and yes("Preview the optional workspace 5 viewer? Skip for a custom viewer."):
        flags = []
        if yes("Pause the guest off workspace 5 on Power Saver?"):
            flags.append("--pause")
        if yes("Request a temporary performance boost at startup?"):
            flags.append("--boost")
        run("windows", "setup", "--dry-run", *flags)
        if yes("Install this viewer and its user services?"):
            run("windows", "setup", *flags)
    if not win["guest_tools"] and yes("Stage the Windows tester tools in ~/Windows/RichyTools?"):
        run("windows", "guest")
    print(r"Finish Codex sign-in inside Windows. After staging, run Z:\RichyTools\Check.cmd there.")
    print("Then run ./richy windows test on the host and follow the guest instructions.")


def main():
    from setup import yes
    parser = argparse.ArgumentParser(prog="richy vm", description=__doc__)
    parser.add_argument("action", choices=["plan", "windows", "android"], nargs="?", default="plan")
    args = parser.parse_args()
    if args.action == "plan":
        print(json.dumps(inspect(), indent=2))
    else:
        if not sys.stdin.isatty():
            parser.error("Use an interactive terminal for provisioning.")
        guide(args.action, yes)


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        sys.exit("VM setup stopped.")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"VM setup stopped: {error}")
