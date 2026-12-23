# Richy Phone on Omarchy

## Inputs

Choose Android for a trusted, signed APK or a package already installed on the virtual device. Choose Web for an HTTP or HTTPS address or the bundled [touch demo](demo.html). The two engines work independently. Use test accounts and avoid entering secrets through the command line.

Run these commands from your Richy checkout. Use `./richy phone check` to see the installed engines, browser, SDK path and KVM access. `./richy phone profiles` lists the [device sizes](profiles.json). The profiles are compact, phone, large and tablet. A phone uses 393 × 852 logical pixels and 786 × 1704 Android screen pixels.

## First-time setup

Install only the packages for the features you want. Richy uses Python 3.11 or newer. Each setup command checks its prerequisites and shows the exact Omarchy package action before downloading; when Omarchy is unavailable, it shows manual package steps instead.

| Feature | Omarchy packages |
| --- | --- |
| GTK desktop and menu entry | `omarchy pkg add gtk4 python-gobject desktop-file-utils` |
| Mobile web | `omarchy pkg add chromium nodejs npm` or an existing Chrome and Node.js 22+ installation with npm |
| Android download | `omarchy pkg add curl unzip` |

### Mobile web

```bash
./richy phone setup web
./richy phone web demo
./richy phone launch demo --profile compact
```

The installer runs npm with the [locked Playwright dependency](package-lock.json) and dependency scripts disabled. It uses your installed Chromium or Chrome. In the preview, tap **Save trail**, rotate the screen, then choose a different size. Changing profiles creates a fresh browser context.

### Android 16

Run `./richy vm android` for [guided provisioning](../../README.md#guided-vm-provisioning), or follow the manual steps below.

Use x86_64 Linux, hardware virtualization enabled in firmware, read and write access to `/dev/kvm` and at least 9 GiB free. Check access from your normal desktop terminal. A restricted command sandbox may hide KVM.

```bash
./richy phone setup android
./richy phone start
./richy phone test
./richy phone launch --android
```

Read the [Android SDK license](https://developer.android.com/studio/terms) before accepting the prompt. Only use `--accept-sdk-license` if you have already read and accepted those terms. Each user downloads Google's Android Emulator, platform tools and Android 16 AOSP system image directly. [The installer](provision.py) checks pinned SHA-256 hashes before unpacking about 1.2 GB of downloads. The first boot may take several minutes.

Richy uses KVM, automatic graphics selection, two or four virtual CPUs and 2–4 GiB of RAM according to available host capacity at each cold boot. With at least 8 accessible logical CPUs, 15 GiB usable RAM and 8 GiB available, the phone uses 4 vCPUs and 4 GiB. It reduces the allocation under pressure and leaves at least 2 GiB available at sizing time. It reserves nothing while stopped. It disables snapshots, audio, cameras and emulator metrics. The device retains installed apps and data across shutdowns. This x86_64 image has no Google Play Store or Play Services. Use a compatible single APK. Split packages and apps with only ARM native libraries may need a different build.

### Desktop menu

```bash
./richy phone setup desktop
./richy phone
```

Search the application menu for **Richy Phone**. The app starts in Web mode. **Android** starts the selected device or connects to it. You can also go directly to Android with `./richy phone launch --android`. Click to tap, drag to swipe and use the wheel to scroll. **Send** enters test text in a focused input. Android accepts short ASCII text. Use **Back**, **Home** and **Apps** to navigate.

The GTK screen refreshes periodically. For smoother direct input, stop the Richy device and run `./richy phone start --window` to use the [Android Emulator window](https://developer.android.com/studio/run/emulator-commandline). Switching to Web or closing the GTK app stops an Android device the app started. Closing during startup also cancels the boot. A device started separately stays up when the preview closes. Use **Stop Android** or `./richy phone stop` to end a manually started session.

## Runtime and automated checks

Use [test by use](../../tests/by_use/README.md) to run Android and web cases and collect evidence with Windows results. `./richy test-use run android` manages a temporary boot of the persistent test device. It leaves existing devices alone by default.

A cold start on Power Saver requests a temporary performance hold through `powerprofilesctl` when available. It ends after startup or the managed Android check, with a 90-second cap. The previous power profile resumes automatically. Use `./richy phone start --no-boost` or `./richy test-use run android --no-boost` when preserving battery takes priority. No power daemon is required.

Automatic graphics selection uses the emulator's compatibility checks. Displayless sessions use software graphics. On a desktop try `./richy phone start --gpu host` for a GPU comparison or `--gpu software` for rendering issues. Stop your own test device before changing the mode. Check the active renderer and guest boot time in the private boot log. Confirm a rendered app separately.

## Test a build

Install only an APK you trust. Installation uses `adb install -r` and can update the installed version. Replace the path and package below with your own. Android accepts one running Richy profile at a time. Stop the current one before switching.

```bash
./richy phone start --profile phone
./richy phone install ./app-debug.apk
./richy phone open com.example.app
./richy phone screenshot
./richy phone tap 340 512
./richy phone swipe 350 1200 350 310
./richy phone key back
./richy phone key home
./richy phone stop
```

Use actual screenshot pixels for coordinates. Inspect the current screen before sending input and confirm the result afterwards. Richy uses the reserved local serial `emulator-5580` and checks for a known Richy AVD name before controlling it. If another device occupies the port, leave it alone. The agent should stop devices it started after a test unless asked to leave them running.

### Inspect a screen and check an action

Use the [phone testing skill](../../.agents/skills/richy-phone/SKILL.md) for worked examples and test evidence. `./richy phone status` reports the foreground package when available. Android can open a different package while navigating. Verify the app before targeting it. When a dialog blocks inspection, `./richy phone screenshot --diagnostic` can capture the named emulator without sending input.

| Command after `./richy phone` | Result |
| --- | --- |
| `inspect --package PACKAGE` | Inspect the focused app's accessible labels, IDs, bounds in screen pixels, focus and enabled state. Recognized password nodes and editable values are omitted. Treat the remaining output as private. |
| `select --package PACKAGE --label LABEL` | Tap one exact accessible label on an enabled, clickable control. Use `--id ID` instead of the label for a unique resource ID. |
| `expect --package PACKAGE --id ID` | Check for one visible match by ID or `--label`. Inspect the enabled flag separately. |
| `type --package PACKAGE --id ID` | Read a line of plain test text from a pipe for a focused editable field. Avoid secrets. |
| `rotate landscape`, `rotate portrait`, `rotate auto` | Request a rotation lock or release it. Confirm the actual result with a screenshot. |

## Test a website

With your development server running on the host, use its actual port.

```bash
./richy phone web http://localhost:3000 --profile phone
./richy phone web http://localhost:3000 --profile tablet --landscape --output tablet.png
./richy phone launch http://localhost:3000
```

For a touch test, add `--tap-button 'Save trail' --expect-text 'Trail saved'` to `./richy phone web demo`. These options use one session and require a unique accessible button and an exact text match in the viewport. Add `--check-layout` for a nonzero exit on missing touch, viewport mismatch or horizontal overflow. A layout failure still saves its screenshot. An interaction or assertion error stops the run.

The browser uses an isolated touch-enabled Chromium context. It can reach the host's localhost directly. A new session starts without your usual cookies or browser profile. The command reports layout width, touch capability, CSS viewport size and potential horizontal overflow. Inspect the image for clipped controls and overlapping text. This tests Chromium layouts and interaction. It cannot validate iOS apps, Safari, device-specific hardware or real-world performance.

## Outputs and checks

- **Captures** go to the ignored `.richy-runtime/phone/` directory in this clone. Open them with **Open captures**. Custom PNG paths must be new files. Keep screenshots, APKs and user data out of commits.
- **Runtime files** live in `$XDG_DATA_HOME/richy/phone`, normally `~/.local/share/richy/phone`. SDK files, named virtual devices, Android state and `boot.log` stay on the machine. The user launcher is `org.richy.Phone.desktop` under the same data root's `applications` directory and points to this checkout.
- **Live Android check** `./richy phone test` opens Settings, verifies the activity, checks for actual list content and checks window focus around the screenshot. It returns Home if Settings still has focus. A blocked screen or system dialog fails the check. Use `./richy phone status` and review `boot.log`. If needed, stop and restart with `--window` to inspect the guest. Do not wipe the device to fix a startup delay.
- **Offline checks** run with `python3 -m unittest tests.test_phone` or `./richy regress --offline`. They use fixtures without starting Android or Chrome. After changes, repeat the live checks for the affected engine and compare [regression runs](../../tests/evals/CONTEXT.md).
- **Updates** follow the [checkout update guide](../../README.md#update-richy). Rerun `./richy phone setup web` after dependency changes. For another machine, repeat setup there. The repository contains the controller, profiles and installer. Each user supplies their own SDK acceptance, runtime and test data.
