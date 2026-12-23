# Richy for Omarchy

**An Omarchy workspace for Codex, Claude Code and OpenCode.** Ask Richy to find a file, display a chart, coordinate a code change or test an app on Windows, Android or mobile Chromium.

**[Explore features and shortcuts](FEATURES.md)** · [Explore project skills](FEATURES.md#project-skills) · [Review deployment priorities](FEATURES.md#deployment-priorities)

## What’s included

| Available after local setup | Optional integrations |
| --- | --- |
| Per-chat checkpoints, sourced task memory and local regression checks | ChatGPT through Codex, Claude Code, OpenCode or Grok through xAI, login on workspace 1, a shared drop-down, configurable shortcuts and local F8 dictation |
| Eight project skills for desktop tasks, web design, navigation, testing and development | Native file previews, interactive reports, background browsing and public social searches |
| Test results, run comparisons and recurring failure reports | Git worktrees for shared workers, GitHub Issues and Projects, Linear and Langfuse |
| Hardware sizing for virtual machines | Guided provisioning, encrypted backups and on-demand Google Drive or private GitHub sync |
| A single test workflow with separate results for each target | Android 16, mobile Chromium and an interactive Windows VM tester |

**Quick keys.** Optionally [install Super + backtick or choose another shortcut](#desktop-and-voice) to toggle Richy. In Richy Terminal, use **Ctrl+B**, then **D** to detach. With [voice setup](#desktop-and-voice), **F8** starts dictation, **Enter** inserts a draft and **Esc** cancels. The [shortcut guide](FEATURES.md#keyboard-shortcuts) distinguishes Richy controls from Omarchy and Windows bindings.

## Optional session picker

Run `./richy setup --hub` to start new interactive chats in the [Hub picker](HUB.md). In Richy Terminal press **F9** for the picker and **F9** again to return to a running chat. An existing custom F9 binding takes precedence. Browse local chats without a server. Pair devices with your own Hub to organize shared chats by environment, project and folder. Press **R** to ready a project or save and release it for the other device. Run `./richy setup --no-hub` to restore direct startup.

In a Hub-enabled Richy Terminal, use **↑ ↓** in Codex Command Center to choose a session. Press **→** to enter it, then **→** at the empty prompt to hide the list. **←** at the empty prompt reopens and focuses the list. While typing, the arrows move the cursor. **F9** opens the separate Hub picker.

The extra Right shortcut works with Codex’s default English prompt and **Ctrl+X**, **O** shortcut. Richy leaves a custom tmux Right binding alone. The bottom bar shortens its hints in narrow windows.

## Get started

[First-time setup](#first-time-setup) · [Clients and integrations](INTEGRATIONS.md) · [Model selection](#choose-a-model) · [Create a private workspace](#your-own-repository) · [Connect services](#connect-services) · [Backup and sync](#backups-and-workspace-sync) · [VM provisioning](#guided-vm-provisioning) · [Phone testing](#phone-emulator) · [Windows testing](#windows-test-environment) · [Test by use](#test-by-use) · [Use Richy](#use-the-ai-workflow) · [Updates](#update-richy) · [Troubleshooting](#troubleshooting)

| If you want to… | Start here |
| --- | --- |
| Try Richy on one Omarchy desktop | Follow the public clone instructions below. No GitHub account is needed. |
| Use shared coding workers, GitHub Issues or Projects | [Create a private copy](#your-own-repository) and use that checkout for setup. |
| Test Android apps or responsive websites | [Set up Richy Phone](#phone-emulator) for Android 16 or mobile web. |
| Test Windows apps from Omarchy | Follow the [Windows VM guide](_tools/windows/CONTEXT.md) for a new or existing guest. |
| See what the agent will run first | Read the [agent instructions](AGENTS.md), [launcher](_tools/agent) and [resume hook](.codex/hooks.json). |

## First-time setup

Use a terminal in [Omarchy](https://omarchy.org/). Steps 1–3 configure core chat without requiring an account or VM; the setup may offer a sign-in flow for the chosen client. Step 4 starts chat. Add GitHub, Langfuse, voice input, social tools, Android, mobile web or Windows later.

### 1. Install the tools

```bash
omarchy pkg add git python
```

Richy needs Git and Python 3.11 or newer. Other tools are checked when you choose the feature that needs them.

### 2. Clone Richy

The [pinned bootstrap](BOOTSTRAP.md) is available for release preparation. Use the Git steps below until its release URL and checksum are published.

Skip this step if you already cloned [your own repository](#your-own-repository). Use a Git clone so Richy can save settings inside its Git directory.

```bash
mkdir -p ~/Projects
cd ~/Projects
git clone https://github.com/Dracomorfus/Richy-Omarchy.git
cd Richy-Omarchy
```

Run the following commands from inside the checkout. Review the source before accepting a client trust prompt.

**For guided setup**, run `./richy setup` now. Choose Codex, Claude Code, OpenCode or Grok. Setup checks the selected client and shows what it found, what is missing and the exact install action before asking. Accept only the missing client package, skip it, or use the manual steps. It does not install the optional test, desktop, voice or social tools before your first chat. Then skip the first command in step 3. The [client and account guide](INTEGRATIONS.md) covers sign-in, worker permissions and optional browser logins.

### 3. Check core setup

The guided setup saves a local-only configuration. If you're setting up non-interactively, the first command below saves the same local defaults. If you've already configured this checkout, start with `./richy setup --check` to preserve your tracker and tracing choices.

```bash
# Replace codex with the client you installed, if needed.
./richy setup --non-interactive --provider codex --tracker none --langfuse off
./richy setup --check
./richy skills
```

| Check | What success looks like |
| --- | --- |
| Core chat | `"core": {"ready": true}` for Git, Python 3.11+ and the selected client. |
| Configuration | `"configured": true` and `"problems": []`. The separate `desktop_missing` list matters for the optional desktop installer. |
| Skills | Eight names, including `richy-navigation`, `richy-phone`, `show-me` and `web-designer`. |

Optional local regression tests use fixtures. They don't publish traces or issues, open browser windows or operate a Windows guest.

### 4. Start Richy

```bash
# Skip connect if you already signed in during guided setup.
# Replace codex with claude, opencode or grok as needed.
./richy integrations connect codex
./_tools/agent
```

Complete sign-in with your own account. Enter device codes only on the provider's sign-in page. When you choose Codex, the launcher runs it in a workspace-write sandbox with on-request approvals and uses your [saved model choice](#choose-a-model) and [local review choices](INTEGRATIONS.md#interactive-permissions-and-recovery). A new chat should list the skills, report readiness and wait for a task.

After your first chat works, run `./richy setup` to review optional integrations, desktop tools and voice input. For developer/test tools, run `./richy setup --dev --check --provider opencode`; an exit code of 1 lists what's missing. Run `./richy setup --dev --provider opencode` to review and install that optional toolchain, then `./richy regress --offline`.

Try this first.

> Read `AGENTS.md` and `CONTEXT.md`. Explain how to save a local checkpoint. Don't change any files.

Review **Recovering this Richy chat** under `/hooks` in Codex to enable the [project hook](.codex/hooks.json) when resuming a chat or compacting its context. Use `/model` to check your model. For detachable chats, install tmux (`omarchy pkg add tmux` if needed) and run `./_tools/terminal` instead. Press **Ctrl+B** then **D** to detach; run `./_tools/terminal` to reattach.

## Choose a model

Run `./richy integrations` to see the saved provider and model. Use `./richy setup` to choose a different client, or use one of the following commands. Each choice applies to new chats and workers across reboots. Linked worktrees share the preference. End an existing chat before starting a new one to see the change.

| Client | Example selection |
| --- | --- |
| ChatGPT through Codex | `./richy integrations use codex default` |
| Claude Code | `./richy integrations use claude sonnet` |
| OpenCode | `./richy integrations use opencode PROVIDER/MODEL` |
| Grok through OpenCode | `./richy integrations use grok xai/grok-MODEL_ID` |

Replace the OpenCode and Grok examples with exact IDs from `./richy integrations models`. For Grok choose an ID beginning with `xai/grok-`. For scripted Codex setup, `./richy setup --non-interactive --model MODEL_ID` sets an override for the current client. Use `default` to reset it for clients with a default model. [Check client support and limitations](INTEGRATIONS.md#choose-a-model) before running workers.

## Your own repository

**For shared work, create a private repository in your own account.** Richy uses `origin` for worker claims and branches, even with issue tracking disabled. Claims share paths, worker names, issue IDs and status. Richy blocks worker writes and GitHub issue tracking against the public download repository.

Choose one of the following routes. Use just one checkout for the desktop launcher.

### Start from the GitHub template

Select [Use this template](https://github.com/Dracomorfus/Richy-Omarchy/generate), choose your account, name the copy and select **Private**. Keep the default branch named `main`. [GitHub's template guide](https://docs.github.com/en/repositories/creating-and-managing-repositories/creating-a-repository-from-a-template) explains how this creates independent history.

Alternatively, create and clone a private repository named `my-richy` in one pass using [GitHub CLI](https://cli.github.com/manual/gh_repo_create). Run this in place of step 2.

```bash
omarchy pkg add github-cli
gh auth status --hostname github.com || gh auth login --hostname github.com --git-protocol https --web
mkdir -p ~/Projects
cd ~/Projects
gh repo create my-richy --private --template Dracomorfus/Richy-Omarchy --clone
cd my-richy
```

If you used the website, substitute `gh repo clone OWNER/NAME` and `cd NAME` for the last two lines, using your account and repository name. Continue with [local checks](#3-run-the-local-checks).

### Keep the public clone and its update history

If you already followed the public setup, you can keep the existing checkout and its local history. On a clean `main` branch, review `git status --short --branch` and `git log --oneline`. The commands below create a new private repository and publish the committed history of `main` there. Install GitHub CLI, sign in and choose an unused name first.

```bash
gh repo create my-richy --private
git remote rename origin upstream
git remote add origin "https://github.com/$(gh api user --jq .login)/my-richy.git"
git config --local credential.https://github.com.helper '!gh auth git-credential'
git push -u origin main
```

### Check your destination

```bash
git remote -v
git ls-remote --exit-code origin refs/heads/main
gh repo view --json nameWithOwner,visibility,hasIssuesEnabled
```

Confirm `origin` points to your copy for both fetch and push. Look for a commit hash, `PRIVATE` and Issues enabled. For an HTTPS clone where Git cannot reuse your GitHub CLI sign-in, run `git config --local credential.https://github.com.helper '!gh auth git-credential'` and repeat the checks. Set your own Git author name and email before starting workers.

## Connect services

Run `./richy integrations connect github`, `./richy integrations connect langfuse` or `./richy integrations connect instagram` to handle one account. Use `./richy integrations verify github` to check access. Browser accounts require a manual check. See [all account routes](INTEGRATIONS.md#connect-services).

Run `./richy setup` in a terminal whenever you want to change your choices. Press Enter to keep the displayed default. For local use choose `none` and skip any extras you don't need. The wizard also runs if you launch Richy before completing setup.

| Feature | How to enable it | What changes |
| --- | --- | --- |
| GitHub Issues | In [your own repository](#your-own-repository), choose `github` and confirm the displayed destination. | Worker updates share one **Richy worker claims** comment per issue. Leave automatic filing off to review failures first. |
| GitHub Projects | [Grant Projects access](#github-projects) and enter your linked board number. Use `0` to skip. | Richy adds tracked issues and updates status from worker claims. |
| Langfuse | Install `uv` and provide [your project keys](#langfuse). | Regular regression runs send test names, outcomes, scores and timing data. |
| Linear | Connect Linear in Codex Apps and choose `linear`. | Use your own team's identifiers, such as `DEMO-42`. |
| Omarchy desktop | Choose the [launcher and attention signals](#desktop-and-voice) in a running Omarchy session. | Adds **Richy Terminal** to the app menu and enables a user-level systemd watcher. |
| Social tools | Install Node.js 22.13+ with npm and choose API Anything. | Installs locked MCP dependencies. [Browser setup](_tools/marketplace/CONTEXT.md) is separate. |

```bash
./richy setup --verify
```

Look for `true` beside each selected service under `verified` and an empty `problems` list. With no connections selected, `verified` is empty. This checks read access without posting a test issue, comment or trace.

### GitHub Projects

Create a private project under the same owner as your private repository and link it to that repository. You need edit permission and a **Status** field with **Todo**, **In Progress** and **Done**. Moving an item to Done may close its issue, depending on your workflows.

```bash
gh auth refresh --hostname github.com --scopes project
./richy setup
./richy setup --verify
```

Choose `github` and enter the number after `/projects/` in your board URL. Skip the refresh if GitHub CLI already has the `project` scope. Use `./richy setup --non-interactive --project 0` to turn off board sync while keeping issue comments.

### Langfuse

Run `omarchy pkg add uv`, then `./richy setup` and enable Langfuse. Use your project's HTTPS base URL without the project path. Enter the public and secret keys at the hidden prompts. Setup installs the pinned SDK in `.richy-runtime/trace-env` and saves or reuses the owner-only `~/.local/share/richy/langfuse.env` file. Keep keys out of chat, shell commands and Git.

Run `./richy setup --verify` to check access. When ready to send results, run `./richy regress` and look for `"verified": true` inside `trace`. Use `./richy regress --offline` for a local replay at any time. [See what the exporter sends](tests/evals/regression.md#interpret-the-data).

### Desktop and voice

After your first chat, run `./richy setup` inside Omarchy and choose **Install Richy Terminal** for the optional desktop tools. Setup checks missing commands and shows any Omarchy package action before installing. If Omarchy is unavailable, it shows manual package steps instead. Use one checkout per account. The menu launcher and attention watcher can bring the terminal forward for questions and show a green check when work finishes. Press any key to dismiss it.

All extras are optional. Run these commands from inside your chosen checkout. **Super + backtick** normally toggles Omarchy’s Quake console. To keep Quake, choose another shortcut, for example **Super + Alt + Y**. Preview checks your actual bindings before changing anything.

```bash
./richy setup --desktop-plan --desktop --global-command --autostart --shortcut SUPER+ALT+Y --voice
./richy setup --non-interactive --desktop --global-command --autostart --shortcut SUPER+ALT+Y --voice
./richy setup --check
```

To give Richy **Super + backtick** instead, explicitly replace just the default Quake toggle. The following command works both for a new drop-down and when switching from another key.

```bash
./richy setup --non-interactive --dropdown --replace-quake
```

| Option | What changes |
| --- | --- |
| `--desktop` | Adds **Richy Terminal** to the app menu and enables the user-level attention watcher. The drop-down, regular terminal shortcut and login startup include this integration. |
| `--global-command` | Links `~/.local/bin/richy` to this checkout’s launcher. Put `~/.local/bin` on your PATH. Run `richy` to attach to the shared chat, or `richy skills` from another folder. Existing commands are protected. |
| `--autostart` | At the next Omarchy login, opens Richy full-width on workspace 1 without requesting focus. Run `richy terminal-width` there to check the window if you installed the global command. |
| `--dropdown` or `--shortcut SUPER+ALT+Y` | Toggles a top-centered half-height panel attached to the same tmux session. A custom chord enables the panel. Use `--dropdown --replace-quake` for the default backtick binding on a stock system. |
| `--terminal-shortcut SUPER+ALT+R` | Assigns a separate key to focus or open the regular Richy terminal. Use `off` to clear it. |
| `--voice` | Installs missing system tools and local dictation dependencies, then tests a recognizer with silence. |

**Keyboard choices.** Choose SUPER, CTRL or ALT, optionally add SHIFT, then one letter, digit, F1–F12, SPACE, TAB, RETURN or GRAVE. Use `+` between keys. GRAVE denotes the physical backtick key. The installer checks active Hyprland bindings, reports conflicts and refuses duplicate shortcuts. Only the stock Quake toggle can be replaced explicitly. F8 stays inside Richy Terminal.

**Voice setup.** The [installer](_tools/voice_setup.py) checks for `libpulse` (`parec`), `uv` and `curl` before it downloads anything. It shows the Omarchy package action first; if Omarchy is unavailable, it prints manual package steps and stops. It creates a private Python environment with Vosk and downloads the [small US English model](https://alphacephei.com/vosk/models) (about 40 MB) to `~/.local/share/richy-voice/`. The download is checksum-checked. Existing installations are reused and tested. In Richy Terminal, press **F8**, wait for “Listening”, speak and press **Enter** to insert a draft. Review it before pressing **Enter** again to send. **Esc** cancels recording.

**Change or undo.** Omitted options keep their current values. Setup stores options under `~/.local/share/richy/`, appends a marked block to the user’s `hypr/hyprland.lua`, reloads Hyprland and checks for errors. It preserves unrelated configuration and refuses to overwrite an edited block. Detach the drop-down with **Ctrl+B**, then **D** before removing its shortcut. Run these commands from the checkout to remove the bindings, login action and global command.

```bash
./richy setup --non-interactive --no-dropdown --terminal-shortcut off --no-autostart --no-global-command
./richy setup --check
```

Removing the override lets Omarchy handle the Quake shortcut again. Existing windows, the launcher and downloaded voice files remain. To stop the attention watcher separately, run `systemctl --user disable --now richy-attention.path`. If you have a hand-configured installation, review its launchers and keybindings before enabling these options.

## Backups and workspace sync

Run `./richy backup setup` from a trusted checkout, or choose encrypted backups in `./richy setup`. Choose a destination before saving anything. The default for an unconfigured checkout is local.

| Destination | Preparation | Where snapshots go |
| --- | --- | --- |
| Local | Backup setup checks for GnuPG and offers the Omarchy package action, or shows manual steps. All destinations use it. | `~/.local/share/richy/backups/` |
| GitHub | Backup setup checks for `github-cli` and offers the Omarchy package action, or shows manual steps. Then sign in with `gh auth login --hostname github.com --web` and choose `github`. Confirm creation of a new private repository, or choose an existing dedicated private repository you own with an initial commit. | A separate repo such as `richy-backups`. Richy checks ownership and privacy before transfers. It never changes your project remote. |
| Google Drive | Backup setup checks for `rclone` and offers the Omarchy package action, or shows manual steps. Open [rclone config](https://rclone.org/drive/) when prompted. Add a Google Drive remote such as `personal`, finish sign-in and enter its name. Choose a private folder location in your own account. | The `Richy-Backups` folder at the configured remote's root. Use the same destination on each machine. |

**Save a snapshot** with `./richy backup save`. Keep the passphrase in a password manager. Richy cannot recover it. Each save creates a new encrypted file, checks that it decrypts and reads it back from the destination. Run `./richy backup list` to see names in reverse timestamp order.

**Restore on another machine** by installing Richy, running `./richy backup setup` and selecting the same destination. For GitHub, decline creating another repo. Run `./richy backup restore` for the newest snapshot or `./richy backup restore NAME` for a specific one. Check the preferences and optional shortcut preview before confirming. Richy saves a local encrypted recovery copy first, using the same passphrase. Use `./richy backup list --local` and `./richy backup restore NAME --local` to recover earlier preferences. Check `./richy setup --check`, sign in to services separately and reinstall optional tools as needed.

**Sync on demand** with `./richy backup sync`. It compares the newest snapshot with this checkout. If they differ, review the summary and choose `save` to upload, `restore` to pull, or Enter to cancel. On an empty destination it offers the first save. If each machine has new notes, restore to add the other machine's notes, then sync again to save the combined set. Conflicting records under the same name stop the restore. No background sync or remote deletion runs.

- Includes the saved model choice, tracker and tracing preferences, board and filing choices, worker slots and managed desktop preferences such as shortcuts and login startup. A saved GitHub tracker requires a matching workspace origin. A restore may re-enable reporting on future runs, so review the settings first.
- Optionally includes Richy's dated Markdown notes and handoffs. They can contain private information. Review them before opting in. Matching records are retained, and restore never removes existing records. Use the same option on each device.
- Excludes sign-in files, environment files, VM images and passwords, SDKs, browser profiles, raw desktop configuration, per-chat pointers, task state databases, code and arbitrary workspace files. Keep source code in your own Git repo. This is a preferences and notes backup, with a 700 KB limit per snapshot. Start a new dedicated GitHub repo before the root reaches 1,000 entries.
- To stop using a cloud destination, run `./richy backup setup` and select `local`. Old snapshots remain available at their original destination.

## Guided VM provisioning

Start with `./richy vm plan` in your normal Omarchy terminal. It inspects accessible CPUs, total and available RAM, Linux resource limits, free disk space, KVM access and existing installations. Review `blocked` for each guest. A sandbox can hide KVM.

**Windows** gets all accessible logical CPUs and all usable RAM as its optimized ceiling. Foreground CPU priority and a working guest balloon driver matter. Reclamation can lag during boot, and idle reclamation alone cannot protect Omarchy from a busy guest. Keep enough RAM free for the desktop when choosing fixed allocations. The planner shows the largest stock installer choices separately in `native_cores` and `native_ram_gib`. The installer offers discrete RAM sizes. The plan does not resize an existing guest or verify that its optimizations are active.

**Android** uses a separate budget only on demand. No RAM or CPUs are held while it is stopped. The full Windows ceiling leaves no guaranteed room for both guests at peak load, so `simultaneous` is false. You can run the phone while Windows is idle if the host has enough memory.

| Command | What happens |
| --- | --- |
| `./richy vm windows` | Reuse the existing VM or confirm a new native installation. Check Omarchy's available RAM and CPU options and select a 64G disk. A new guest needs 74 GiB free including installation overhead. Choose whether to preview the workspace 5 viewer, Power Saver pause and startup boost, then stage guest tools. Existing VM allocations stay intact. |
| `./richy vm android` | Reuse the SDK or review Google's terms before downloading Android 16. Choose a launcher and an optional Settings test on an idle phone. Every cold boot recalculates 2 or 4 virtual CPUs and 2–4 GiB of RAM. Closing Richy Phone or switching to Web stops a phone the app started. A previously running device stays up. |

The guides can also run from interactive `./richy setup`. They do not automatically accept licenses, sign in, resize disks or stop existing guests. Use the detailed instructions below for manual setup and guest verification.

## Windows test environment

Use [the Windows VM setup guide](_tools/windows/CONTEXT.md) to provision a native Omarchy guest or connect your existing VM. Run this read-only check first.

```bash
./richy windows check
```

For a new VM, `./richy windows install` opens Omarchy's interactive installer. The optional Richy viewer uses workspace 5, reconnects after sleep and can boost startup on battery. Review the [performance options](_tools/windows/CONTEXT.md#performance-options) before enabling Power Saver pausing or idle memory reclamation. Pausing also suspends tests.

With Windows signed in, `./richy windows guest` stages the navigation helper on the shared drive. Follow the [first live test](_tools/windows/CONTEXT.md#first-live-test) to verify a new Explorer window, its accessible controls and the exact text displayed in Notepad. Each case uses a separate Windows test folder. You supply your own Windows license and guest Codex login.

## Phone emulator

Use **Richy Phone** to install an APK in Android 16, test a local website with touch input or capture a layout at four screen sizes. The GTK app and terminal commands use the same device profiles. Both engines are optional.

```bash
./richy phone check
# For mobile web, install Chromium, Node.js and npm first.
./richy phone setup web
./richy phone web demo
# For native apps, review the Android SDK terms when prompted.
./richy phone setup android
./richy phone start
./richy phone test
./richy phone stop
# With GTK 4 and Python GObject installed, add the app to your menu.
./richy phone setup desktop
./richy phone
```

Ask [Richy Phone](.agents/skills/richy-phone/SKILL.md) to test a flow, for example “Use $richy-phone to save the trail on the compact demo, verify the result and show me the screenshot.” You can run the same touch test directly.

```bash
./richy phone web demo --profile compact --tap-button 'Save trail' --expect-text 'Trail saved' --check-layout
```

The [phone setup and testing guide](_tools/phone/CONTEXT.md) covers packages, KVM, APK installation, local web servers and troubleshooting. Android uses an x86_64 AOSP image without the Play Store. The browser runs in a temporary Chromium profile. Neither engine runs iOS apps.

## Test by use

These live checks are optional. Choose the target you set up.

| Target | Before running | Command |
| --- | --- | --- |
| Mobile web | Complete [web setup](_tools/phone/CONTEXT.md#mobile-web). This uses Chromium on the host and works without an Android emulator. | `./richy test-use run web` taps **Save trail** and verifies **Trail saved**. |
| Android | Complete [Android setup](_tools/phone/CONTEXT.md#android-16) and start with the emulator stopped. | `./richy test-use run android` starts the test phone, checks Settings and shuts down the phone it started. |
| Windows | Complete [guest setup](_tools/windows/CONTEXT.md#guest-setup) and sign in to Windows. | `./richy test-use run windows` prepares an Explorer and Notepad case for the guest. |

Once all three are ready, you can run them together.

```bash
./richy test-use run all --task release-check
```

For `windows` or `all`, **pending** (exit 3) means the guest still needs to finish. Open the printed `results.windows.mapped_entry` or `guest_entry` once in the signed-in guest. Keep the VM awake. On Omarchy, replace `RUN_ID` below with the top-level `run_id` from the first command.

```bash
./richy test-use collect RUN_ID --wait 60
```

If the result is still pending, repeat only the collection command. Check each target for failures or blockers. The [test-by-use guide](tests/by_use/README.md) covers custom app checks, power controls and per-target results. To include live phone checks and a completed Windows case in a [regression run](tests/evals/regression.md), use `./richy regress --phone --windows-case CASE_ID` with `results.windows.case_id`. This reruns both phone checks and uses the saved guest result. It sends scores if you enabled Langfuse.

## Use the AI workflow

The [workspace map](CONTEXT.md) routes each task. [AGENTS.md](AGENTS.md) explains how Richy chooses tools, tests changes and records a handoff. Use the [Omarchy skill](.agents/skills/omarchy/SKILL.md) for the host desktop. [Richy Navigation](.agents/skills/richy-navigation/SKILL.md) routes work to the intended device. Use [test by use](tests/by_use/README.md) to verify the user-facing result.

| Try asking Richy | What happens |
| --- | --- |
| “Simplify the save flow and check it with touch and a keyboard.” | [UI & Web Designer](.agents/skills/web-designer/SKILL.md) checks the current flow, makes a focused change and verifies the result. |
| “Show me where README.md is in this project.” | [Show Me](.agents/skills/show-me/SKILL.md) selects the file in Files. |
| “Show me the last regression run.” | Richy opens the interactive report in a separate browser profile on hidden workspace 3. Press **Super+3** to see it. |
| “Check worker capacity before splitting this task.” | Richy reads active claims from Git and groups them by worker. |
| “Compare this run with the previous passing baseline.” | Richy reports recovered, regressed and missing cases using the local evidence. |

### Resume a task

`./richy status` shows the latest **workspace** checkpoint. `./richy resume` inside a Richy chat retrieves only the **current chat's** checkpoint and sourced facts. A new chat starts unbound. See the [resume contract](01_resume/CONTEXT.md), [task memory](memory/CONTEXT.md) and [recovery test](tests/evals/README.md).

### Track improvements

```bash
./richy improve
./richy workers capacity
```

The first command ranks the latest replay failures by severity and frequency. The second reads shared claims from `origin`, even with no issue tracker. Use [your own repository](#your-own-repository) before assigning work. Use `./richy workers capacity --slots 3` for a three-slot estimate or `./richy setup --non-interactive --slots 3` to save that planning limit. It is advisory. See the [worker guide](02_work/workers/CONTEXT.md) for branch, path and review checks.

**Automatic filing is off by default.** A confirmed regression needs a passing baseline and two consecutive matching assertion failures on the same failing revision. Use the following commands only when you intend to share results. Substitute an actual issue from your own repository for `GH-12`.

| Command | Effect |
| --- | --- |
| `./richy regress --file-regressions` | File or reuse issues for confirmed failures from one run on the configured private GitHub repository. |
| `./richy setup --non-interactive --auto-file on` | Enable filing for future runs in this clone. Use `--auto-file off` to disable it. |
| `./richy regress --issue GH-12` | Update the issue's **Richy regression** comment with results and any verified Langfuse link. |
| `./richy improve --issue GH-12` | Read local history for the issue, including tracked outcomes and recoveries. This command doesn't publish. |

See [filing rules and metrics](tests/evals/regression.md#track-regressions-by-issue) and the [regression workflow](tests/evals/CONTEXT.md).

### Show files and search public sites

```bash
./richy show reveal README.md
./richy show flow 'Intake' 'Review' 'Delivery' --title 'Project stages'
./richy show report
```

Keep workspace 3 hidden when launching browser views. See [native previews, charts and image generation](_tools/show/CONTEXT.md). For public searches, use `omarchy install dev-env node` if you need Node.js, check `node --version` and `npm --version`, then run `./richy setup --non-interactive --social`.

```bash
./richy reddit search "linux kernel"
./richy reddit feed python --sort top --time week
./richy instagram profile nasa
./richy instagram posts natgeo --browse
./richy marketplace "standing desk"
```

Marketplace covers the Chicago area. Use `--refresh` to relearn a public operation. If Reddit requests verification, run `./richy reddit verify`, complete the check in the dedicated window and close it before retrying. See the [public search guide](_tools/marketplace/CONTEXT.md).

## Deploy on another machine

Follow [First-time setup](#first-time-setup) on each desktop. If you already have a private workspace, clone it instead of creating another copy. Review the recovery hook and connect your own services on that machine. Local setup uses a fresh history of test runs, handoffs and task facts.

Connection choices live inside the Git directory and are shared by linked worktrees. The [ignore rules](.gitignore) exclude local memory, checkpoints, reports and runtime data. GitHub and model provider sign-ins, browser profiles and Langfuse credentials are managed separately. Review staged files before pushing. Keep private work and credentials out of public issues.

## Update Richy

Run these commands from the checkout you want to update. **Use an origin you trust.** Applying or staging an update runs the candidate's code and tests as your user. Review `git remote get-url origin` locally before opting in. Richy checks only `origin/main` and accepts a single GitHub HTTPS or SSH URL without embedded credentials, or a local Git mirror.

### Automatic updates

Choose automatic updates in `./richy setup`, or enable them explicitly.

```bash
./richy setup --non-interactive --auto-updates on
./richy update status
```

1. A per-checkout systemd user timer checks daily, with up to 15 minutes of random delay. Missed checks run when the user timer becomes active again. Private remotes need noninteractive Git access.
2. On a clean `main`, Richy checks for a fast-forward and runs a configuration-only setup check and `./richy regress --offline` in a temporary clone with a fresh home. Failed candidates leave your checkout unchanged.
3. The next **new Richy Terminal chat** installs the exact tested commit, checks setup and skills, and starts the launcher again. Reattaching to an existing session keeps it running. No chat is restarted by the timer.

Use `./richy update stage` to run the scheduled check now. `./richy update status` shows the configured schedule, timer name, pending revisions and rollback state. Inspect the timer with `systemctl --user status TIMER_NAME`. Disable the schedule and discard pending activation with `./richy setup --non-interactive --auto-updates off`. Enabling a schedule is a local decision and does not transfer through backups.

### Manual updates and recovery

| Command | Behavior |
| --- | --- |
| `./richy update check` | Fetch a preview with the commit IDs, up to 20 change summaries and diff statistics. Keeps working files intact. |
| `./richy update apply` | Fetch, test and install the current candidate immediately. Use this when the checkout is idle. |
| `./richy update rollback` | Restore the previous code revision if the last installed update is still at the tip of a clean main branch. The timer skips that failed or reverted revision until another release arrives. Manual apply can retry it. |

If installed checks fail, Richy attempts the same rollback automatically. Changes to the working tree, a different branch or a moved commit stop installation or rollback. Resolve local changes yourself and run `./richy update status` before retrying. Code rollback leaves preferences, credentials, notes and external dependencies alone. Use [encrypted recovery copies](#backups-and-workspace-sync) for settings.

For a private copy, `origin` points to **your** repository. Review public changes with `git fetch upstream` and `git diff main...upstream/main` if you have an upstream remote. Integrate any wanted changes into your own main branch. Template copies have independent history. Changing the trusted origin requires reviewing the URL and enabling updates again. The updater never pushes to a remote.

If your clone predates this feature, first check that `git status --short --branch` shows clean `main`, run `git pull --ff-only origin main`, then run `./richy setup --check` and `./richy regress --offline`.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Git asks for a login when downloading the public version | Use the exact HTTPS clone command in [step 2](#2-clone-richy). Check Git URL rewrites and network access. |
| A command is missing or offline checks fail | Recheck the packages in step 1. Run `python3 -m unittest discover -s tests` for detailed diagnostics. |
| Richy asks for your own origin or Git prompts during a worker check | Use a private repository and [verify the remote and helper](#check-your-destination). |
| Issues work but Projects verification fails | Check the project permission, board number, owner, link and status options in [GitHub Projects](#github-projects). Use project number `0` to continue without a board. |
| A second checkout opens the first session | The desktop launcher and tmux session are shared per user. Finish the existing session before switching. Review `~/.local/share/richy/checkout` if another installation owns the launcher. |
| Desktop signals don't appear | Check `systemctl --user is-active richy-attention.path` and the [desktop setup](#desktop-and-voice). |
| A new chat has no prior task | This is expected. Resume the original Codex chat and check its [recovery hook](https://developers.openai.com/codex/hooks/). |

## License

Richy's original code and documentation use the [MIT License](LICENSE). Bundled skills retain their own notices for [Blast Radius](.agents/skills/blast-radius/LICENSE), [Diagnosing Bugs](.agents/skills/diagnosing-bugs/LICENSE), [ICM Architect](.agents/skills/icm-architect/LICENSE) and [Omarchy](.agents/skills/omarchy/LICENSE).
