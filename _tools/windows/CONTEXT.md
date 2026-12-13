# Windows testing on Omarchy

Use this optional integration for desktop acceptance tests in a Windows guest. Richy asks a Windows Codex tester to exercise Explorer and Notepad, then compares the displayed value with a host-only answer. You can use the guest tools with your existing VM without installing the Richy viewer.

[Host setup](#host-setup) · [Guest setup](#guest-setup) · [First live test](#first-live-test) · [Performance options](#performance-options) · [Remove the integration](#remove-the-integration)

## Host setup

For [guided provisioning](../../README.md#guided-vm-provisioning), run `./richy vm plan` and `./richy vm windows`. The following steps also work independently.

Run these commands from your Richy checkout in an Omarchy terminal. The host integration targets the native [Omarchy Windows VM](https://github.com/omacom/omarchy/blob/master/bin/omarchy-windows-vm), Hyprland with Lua configuration, systemd user services, FreeRDP 3, Quickshell and workspace 5. Check that workspace 5 is suitable before enabling the layout. Use a dedicated guest with its own Codex access and test data.

```bash
./richy windows check
```

Read `missing`, `native_vm_detected`, `owner_config` and `shared_folder`. Run on the physical host if a sandbox hides `/dev/kvm`. Enable virtualization in firmware if needed. A new VM needs enough space for the disk plus 10 GB of installation overhead. The [planner](../../README.md#guided-vm-provisioning) reports the full effective CPU and memory ceilings independently of current free RAM. It also shows the largest compatible native presets. Verify CPU priority and memory reclamation before using an optimized ceiling. During startup, the balloon driver may be unavailable. Allow for the desktop and boot overhead when choosing a fixed size.

**Only for a new VM**, run the following in an interactive terminal.

```bash
./richy windows install
```

This invokes `omarchy windows vm install`. Choose a unique guest password in the native prompts. Use your own Windows license. Finish Windows setup and check that the guest can see the shared drive. Richy refuses to run the installer if it detects an existing configuration or disk. For a working VM, skip installation. If you already have a custom workspace or pause service, keep it and continue with [guest setup](#guest-setup).

**For the Richy viewer**, close the original RDP viewer first. Check each line of the preview. Install missing desktop dependencies if needed.

```bash
omarchy pkg add python-gobject gtk3 xorg-xprop xorg-xrandr jq
./richy windows check
./richy windows setup --dry-run
./richy windows setup
hyprctl reload
hyprctl configerrors
```

Expect an empty `missing` list, three true host prerequisites and no Hyprland config errors. The optional focus test has separate dependencies. The installer copies the [viewer](viewer/launch) into `~/.local/share/richy/windows`, installs two menu entries and user units, and adds one marked block to `hyprland.lua` for the [workspace layout](viewer/workspace.lua). It checks managed files before refreshing them. It leaves the native launcher and VM storage in place.

```bash
./richy windows launch
```

**Richy Windows** focuses an existing viewer or opens Windows on workspace 5. The native launcher uses `--keep-alive`. Closing the viewer leaves the guest running. The wrapper waits for local RDP, uses the target monitor size and requests a new connection on return from sleep when a fresh logon is absent. The cover reveals prompts if readiness is uncertain. Check the visible desktop before typing. The [window rules](https://wiki.hypr.land/0.55.0/configuring/basics/window-rules/) let the guest fill an otherwise untiled workspace and float new host windows in a corner there.

The Richy wrapper disables RDP clipboard redirection and omits microphone and extra drive redirection. The native shared drive still exposes `~/Windows` to the guest. Keep sensitive files out of it. The native launcher retains its own defaults.

## Guest setup

1. In Windows, install and sign into Codex for Windows with your own account. Use the desktop app with its bundled CLI or make `codex.exe` available on PATH. Check that `codex exec --help` supports `--approve-for-me` when using a standalone CLI.
2. Confirm that `~/Windows` on the host appears as `Z:` or `\\host.lan\Data` in Explorer. The host can check that the folder exists. Only the guest can verify the mapping.
3. On Omarchy, run `./richy windows guest` to copy [Check.cmd](guest/Check.cmd) and [Richy.cmd](guest/Richy.cmd) to `~/Windows/RichyTools`. This does not start a guest process.
4. In a Windows **Command Prompt**, run `Z:\RichyTools\Check.cmd`. If the drive letter differs, use the printed UNC path. Look for confirmation of Windows UI Automation and Codex login. Review any prompt against the exact file you staged. Keep Windows protections enabled.

The [Richy Navigation skill](../../.agents/skills/richy-navigation/SKILL.md) uses `Richy.cmd windows` to identify top-level windows. Pass the current **WindowId** to `Richy.cmd controls -WindowId NUMBER` to inspect the selected window. The helper skips password controls and bounds enumeration to 200 controls. Titles and visible labels can contain private data. Keep the output in the guest. No global hotkeys, unattended command watcher or saved guest login is installed by Richy.

## First live test

Run on the host after completing guest sign-in.

```bash
./richy windows test
```

Copy the **mapped_entry** or **guest_entry** command from this result into the guest's Run dialog and execute it once. The command includes the unique case ID. The [guest tester](../../tests/by_use/README.md) copies its inputs to a separate local workspace and uses Codex with automatic approval review. The test consumes Codex usage. Keep Windows visible and unlocked until the test finishes. If Power Saver pausing is enabled, switching workspaces can suspend the test.

In a host terminal, set `case_id` to the printed UUID. Wait for a result before running the final regression check.

```bash
read -r -p 'Case ID from the test output: ' case_id
./richy test-use collect "$case_id" --wait 60
```

Repeat just the collection command for a pending result. Exit 0 means the guest reported success and the value matched. Exit 1 means failure, 2 means blocked or invalid and 3 means pending. If blocked, inspect the guest prompt and local case log. Resolve the cause and stage a fresh case. Avoid posting the log or fixture contents.

```bash
./richy regress --windows-case "$case_id"
```

The final check requires a matching case and skill revision, the expected marker, successful Richy.cmd controls inspection, Explorer and Notepad evidence. A missing or blocked result cannot pass. Collecting the same receipt again does not repeat the UI test. This command also runs the host regression suite and honors any configured tracing or automatic filing. To keep testing local, leave tracing and automatic filing off.

For a separate input check with an English Windows desktop, use [the focus test](../../tests/evals/regression.md#choose-the-evidence) only after the guest taskbar is ready. It depends on the viewer's layout. The core guest case verifies input with the actual app controls.

## Performance options

All options below are voluntary. Rerun setup with the complete set of flags you want. Omitted flags turn off their previous settings. Close the managed viewer first.

| Option | Behavior |
| --- | --- |
| `./richy windows setup --boost` | On battery in Power Saver, temporarily request Performance during startup and reconnect. Release on readiness and CPU settling, sustained readiness, AC power, sleep, viewer exit or a five-minute timeout. Requires power-profiles-daemon and UPower. |
| `./richy windows setup --boost --login` | Also connect at desktop login through a user unit. Native authorization may be requested. The VM starts in the signed-in user's session. |
| `sudo _tools/windows/system/priority lower` | Optional one-time reduction of the running Docker scope CPU weight to 20 for this boot. Review [the script](system/priority) first. It preserves custom weights. Use `sudo _tools/windows/system/priority reset` to clear this override while the guest is running. |

### Pause when hidden

Enable this only if the guest can safely stop processing background work. Hidden tests, transfers and timers can stall. Leave it off for unattended runs.

1. Review the [installer](system/manage), [fixed-purpose pause helper](system/richyvm-vm-pause), [socket](system/richyvm-vm-pause.socket) and [service](system/richyvm-vm-pause@.service). They require the standard local Docker daemon and the single `omarchy-windows` container. Install the optional system files with `sudo _tools/windows/system/manage install` from the VM owner's account. This grants that user access to the pause socket. It does not grant general Docker access.
2. If you have working guest balloon statistics and want idle memory reclamation, use `sudo _tools/windows/system/manage install-memory` instead. Review [the optional memory helper](system/memory.py). It needs Python and a compatible QEMU monitor inside the VM container. It skips missing, inconsistent or stale statistics, retains at least 4 GiB plus a 2 GiB margin above observed usage where possible, and requests the prior memory target when the pause ends. Leave it off for guests without a working balloon driver.
3. Run `./richy windows setup --boost --pause`, adding `--login` if desired. Reload Hyprland and confirm `systemctl --user is-active richyvm-workspace-pause.service` reports active.
4. In Power Saver, wait for the desktop, switch away and check `journalctl --user -u richyvm-workspace-pause.service -n 12`. Return to workspace 5. Confirm the same Windows session responds. The service disconnects a ready hidden viewer, then [pauses the guest](https://docs.docker.com/reference/cli/docker/container/pause/) while its socket is held. Release targets the original container ID. An already paused guest is left alone.

## Recovery

Use `./richy windows recover` to replace the managed viewer while preserving the VM. Use `./richy windows console` to open the native loopback recovery page in a browser with the VM running. If Windows is paused, return to workspace 5 first. See [sign-in and wake checks](../../02_work/windows-signin.md).

Run `python3 tests/windows_signin_replay.py` with the viewer dependencies to simulate busy sign-in, delayed desktop, full-screen logon, stale connections and return from sleep. Run `./richy regress --offline` for all fixture tests. Neither command proves a live desktop works.

## Remove the integration

Close the managed viewer. Reset the optional CPU weight first if you changed it. Preview removal and check the managed paths.

```bash
./richy windows remove --dry-run
./richy windows remove
hyprctl reload
hyprctl configerrors
```

If you installed the system pause service, run `sudo _tools/windows/system/manage remove` using the same checkout version. Remove only the guest helper files and test cases you no longer need from the shared folder and guest. The native VM, Windows disk, app data, credentials and test evidence survive viewer removal. Use `omarchy windows vm stop` when you want to shut down the VM.
