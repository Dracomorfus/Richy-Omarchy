---
name: richy-navigation
description: Operate the Richy Windows workspace with keyboard routes, native accessibility controls, Computer Use, and compact file-backed handoffs.
---

The Richy.cmd helper and Ctrl+Alt shortcuts below require a separately configured guest. Confirm they exist before using them. Otherwise use standard Windows shortcuts and available accessibility tools.

Read the active stage contract. Use workspace files directly for file tasks. For GUI work, identify the target first. If installed, run .\Richy.cmd windows for process IDs and titles, then .\Richy.cmd controls -WindowId 1234 for that process's accessible control names, access keys and automation IDs. A control can be absent from the accessibility tree. Use Computer Use on its visible app when necessary.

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
