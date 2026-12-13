---
name: richy-navigation
description: Choose the correct navigation route for the Omarchy host, a Windows guest, or Richy Phone. Use for cross-device tasks, Windows accessibility and keyboard navigation. Use richy-phone for Android and mobile web tests.
---

# Richy Navigation

Identify the requested target before sending input. A phone window on Omarchy still controls a virtual device. Use workspace files directly for file tasks.

| Target | Route |
| --- | --- |
| Android app, APK, virtual phone or tablet | Follow [Richy Phone](../richy-phone/SKILL.md). From the Richy checkout on the host, check `./richy phone status` and confirm the foreground package before acting. |
| Mobile or responsive web flow | Use [Richy Phone](../richy-phone/SKILL.md) in Web mode. Each CLI run has a new touch-enabled Chromium context. |
| Omarchy desktop or a host application | Use the [Omarchy skill](../omarchy/SKILL.md). For a requested desktop presentation use [Show Me](../show-me/SKILL.md). |
| Windows VM | Use the guest instructions below. |

Keep observations separate when a task crosses devices. Confirm the visible result on each requested target. Never send host or Windows shortcuts to the phone.

## Windows guest only

Use the [guest test workflow](../../../tests/by_use/README.md) for an isolated case. Each case includes a local Richy.cmd. For other guest work, run `./richy windows guest` on the host and open the resulting folder in the guest. Custom Ctrl+Alt shortcuts below only apply when separately configured.

Use workspace files directly for file tasks. For GUI work, identify the target first. Run `.\Richy.cmd windows` inside the guest to get top-level window titles, process IDs and WindowId handles. Run `.\Richy.cmd controls -WindowId 1234` with the selected WindowId to inspect visible accessibility labels, access keys, automation IDs and focus. Recheck the window after navigation. A control can be missing or beyond the 200-control limit. Use native accessibility or Computer Use on the intended app if needed. Never copy unrelated titles, labels or private control contents into test results.

| Destination | Keyboard route |
| --- | --- |
| Resume Richy | Ctrl+Alt+R |
| Open durable memory | Ctrl+Alt+M |
| Read newest handoff | Ctrl+Alt+J |
| Explorer path | Win+E, Alt+D, type absolute path, Enter |
| Switch running windows | Alt+Tab |
| Next or previous control | Tab or Shift+Tab |
| Cycle panes | F6 |
| Context menu or cancel | Shift+F10 or Esc |
| Activate focused control | Enter or Space |

Read the focused label before acting. For a move or copy, use Explorer Cut or Copy, navigate by path, paste, and verify the destination. Use dragging when the application specifically requires it. In noVNC, use its special-keys toolbar if the host intercepts a shortcut. For agent-driven UI, enable Computer use inside the Windows ChatGPT app and keep the target window visible.
