# Richy features, shortcuts and deployment priorities

[First-time setup](README.md#first-time-setup) · [Shortcuts](#keyboard-shortcuts) · [Skills](#project-skills) · [Live tests](#test-on-a-real-interface) · [Deployment priorities](#deployment-priorities)

Start with the public clone on Omarchy. You can check the installation, list the eight skills and replay tests locally before signing in. Choose Codex, Claude Code or OpenCode for chat. Grok uses an xAI connection through OpenCode. Add the desktop launcher, services and virtual devices as you need them.

## What you can do today

| Task | What Richy does | Start here |
| --- | --- | --- |
| Prepare a development environment | Preview missing tools, install the selected client and locked dependencies, then check again. | [Development setup](INTEGRATIONS.md#first-installation) |
| Connect one account | Sign in to a model provider, GitHub or Langfuse. Open Instagram, Reddit or Marketplace for manual browser sign-in. | [Account guide](INTEGRATIONS.md#connect-services) |
| Set a model for future sessions | Select a client and model for new chats and workers. Compare permissions and compatibility. | [Model selection](README.md#choose-a-model) |
| Update Richy | Preview a release, test it before installation and roll back if needed. Optionally stage updates daily and activate on the next new chat. | [Updates](README.md#update-richy) with `./richy update check` |
| Back up or restore a workspace | Save encrypted Richy settings locally, in a dedicated private GitHub repository or on Google Drive. Include notes and handoffs by choice. | [Backup and sync](README.md#backups-and-workspace-sync) with `./richy backup setup` |
| Provision a test device | Shows the full optimized Windows CPU and RAM ceilings alongside native installer choices. Sizes Android on demand and releases phones started by the preview when it closes. | [Guided provisioning](README.md#guided-vm-provisioning) with `./richy vm plan` |
| Return to a conversation | Restores the current chat’s checkpoint and sourced task facts. The optional Codex hook also runs after compaction. `./richy status` shows the latest workspace handoff across chats. | [Chat recovery](01_resume/CONTEXT.md) and [task memory](memory/CONTEXT.md) |
| Keep a terminal session | Reattaches to the same tmux session. The optional desktop installer adds a menu entry and signals for questions and completed tasks. | [Launch and sign in](README.md#4-start-richy-terminal) or [add desktop integration](README.md#desktop-and-voice) |
| Find or show something | Selects a file in Folio, previews Markdown, opens PDFs and images, extracts video frames, and draws charts and timelines. Interactive reports open in a separate browser profile on hidden workspace 3. Image generation needs a configured model. | [Show Me](.agents/skills/show-me/SKILL.md) and [viewer requirements](_tools/show/CONTEXT.md) |
| Split coding work | Reserves paths for workers in separate Git worktrees, estimates capacity, checks submissions against claims and tracks review. Interrupted work can be recovered. | [Create your own repository](README.md#your-own-repository) before [sharing worker claims](02_work/workers/CONTEXT.md) |
| Check for regressions | Compares runs, reports missing or failed cases and ranks recurring problems. Optional Langfuse tracing verifies scores. Automatic issue filing starts disabled. | [Regression checks](tests/evals/regression.md) and [tracking options](README.md#track-improvements) |
| Connect a tracker | Supports GitHub Issues and Projects, Linear or no tracker. Shared claims still use the Git remote when issue tracking is off. | [Connect services](README.md#connect-services) |
| Read public posts and listings | Searches Reddit, reads public Instagram profiles and posts, and searches the first page of Chicago-area Facebook Marketplace listings. API Anything can refresh a changed operation. Browser checks use hidden workspace 3. | [Public search setup](_tools/marketplace/CONTEXT.md). Sign-in requirements and human verification can interrupt a read. |
| Check desktop integration | Validates a desktop entry or measures an existing Richy startup window on workspace 1. | `./richy check-launcher FILE.desktop` and `./richy terminal-width` |

## Keyboard shortcuts

| Keys | Where | Result |
| --- | --- | --- |
| **Super + backtick** | Optional [drop-down installer](README.md#desktop-and-voice) with explicit Quake replacement | Shows or hides a half-height panel connected to the same chat. Choose a different key to keep Quake. |
| **Your terminal shortcut** | Optional `--terminal-shortcut` | Focuses or opens the regular Richy Terminal. Conflicts are checked before installation. |
| **F8** | Richy Terminal with [voice dependencies](README.md#desktop-and-voice) | Opens the local dictation popup. Wait for “Listening” before speaking. |
| **Enter**, then **Enter** | Dictation, then the chat | The first press inserts the transcript as a draft. Review it before sending with the second press. |
| **Esc** or **Ctrl+C** | Dictation popup | Cancels recording and discards the draft. |
| **Ctrl+B**, then **D** | tmux in Richy Terminal | Detaches and leaves the session running. Reopen the launcher or run `./_tools/terminal` to return. |
| **Any key** | Green completion popup | Dismisses the checkmark when desktop signals are enabled. |
| **Tab**, then **Enter** | Interactive charts | Moves to a chart option and activates it. |
| **Super+3** or **Super+5** | Standard Omarchy workspace bindings | Switches to the browser workspace or the optional Windows viewer. These keys follow your Omarchy configuration. |

**Windows guest only.** [Richy Navigation](.agents/skills/richy-navigation/SKILL.md) uses **Win+E** to open Explorer, **Alt+D** to select its address bar and **Enter** to open a path. **Ctrl+Alt+R** for resume, **Ctrl+Alt+M** for memory and **Ctrl+Alt+J** for the latest handoff require separate guest bindings. The installer leaves them unassigned.

## Project skills

| Skill | Example request |
| --- | --- |
| [Omarchy](.agents/skills/omarchy/SKILL.md) | “Check whether this launcher is valid and opens the right app.” |
| [Richy Navigation](.agents/skills/richy-navigation/SKILL.md) | “Open the test document in Windows and verify what the editor displays.” |
| [Richy Phone](.agents/skills/richy-phone/SKILL.md) | “Tap Save trail in the compact mobile demo and verify the confirmation.” |
| [UI & Web Designer](.agents/skills/web-designer/SKILL.md) | “Simplify the save flow and check it with touch and a keyboard.” |
| [Show Me](.agents/skills/show-me/SKILL.md) | “Show me the last regression report by tool.” |
| [Blast Radius](.agents/skills/blast-radius/SKILL.md) | “Which other commands could this launcher change affect?” |
| [Diagnosing Bugs](.agents/skills/diagnosing-bugs/SKILL.md) | “Reproduce the failed test, isolate the cause and retest the fix.” |
| [ICM Architect](.agents/skills/icm-architect/SKILL.md) | “Organize this project so a new chat can find the right instructions.” |

## Test on a real interface

| Target | What the built-in check verifies | Setup and command |
| --- | --- | --- |
| Mobile web | Taps **Save trail**, checks **Trail saved** and verifies the layout in a touch-enabled Chromium session. Four screen sizes are available. | [Web setup](_tools/phone/CONTEXT.md#mobile-web), then `./richy test-use run web` |
| Android | Starts an idle Android 16 test phone, checks Settings, saves a screenshot and stops the device it started. Custom cases can install a trusted APK, tap a label and check a visible control. | [Android setup](_tools/phone/CONTEXT.md#android-16), then `./richy test-use run android` |
| Windows | Stages a guest case that checks Explorer controls and reads the test file in Notepad. Launch the printed command once inside the signed-in VM. | [Guest setup](_tools/windows/CONTEXT.md#guest-setup), then `./richy test-use run windows` |

For all three, use `./richy test-use run all`. A pending Windows case returns exit 3. After launching the guest case, use the top-level run ID with `./richy test-use collect RUN_ID --wait 60`. Repeat collection if needed. The [test guide](tests/by_use/README.md) explains how to interpret each result.

**Performance options.** [Richy Phone](_tools/phone/CONTEXT.md#runtime-and-automated-checks) uses KVM for Android, sizes the device to the host and reduces background preview work. A temporary Power Saver boost ends within 90 seconds. Use `--no-boost` to skip it. The [Windows viewer](_tools/windows/CONTEXT.md#performance-options) supports recovery, login startup, temporary boosts, reduced CPU priority, optional pausing and memory reclamation. Keep pausing off if background tests must continue.

## Deployment priorities

**Available now.** The [desktop setup wizard](README.md#desktop-and-voice) can install the global command, workspace 1 startup, shared drop-down, configurable keyboard shortcuts and F8 speech dependencies. Preview changes with `./richy setup --desktop-plan --desktop --autostart --global-command --shortcut SUPER+ALT+Y --voice`.

| Check after installation | Expected result |
| --- | --- |
| Run `richy skills` from another directory. | The global command lists the same eight skills. |
| Sign in with login startup enabled. | One full-width terminal appears on workspace 1. |
| Toggle the panel twice. | The same tmux chat stays attached across the drop-down and regular terminal. |
| Move the drop-down from Super + backtick to a free shortcut. | The original Quake toggle works again. |
| Use F8 to dictate a draft, then cancel another. | Neither action sends a message automatically. |

**Also available.** Choose a [persistent model](README.md#choose-a-model) and opt into [automatic updates](README.md#automatic-updates).

**Remaining proposal.** Offer the three Windows guest shortcuts in setup. Verify resume, memory and handoff inside Windows and confirm the host bindings stay unchanged. No release date is scheduled.
