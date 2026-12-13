# Omarchy step review

Use **deterministic** for a step whose named inputs and rules determine its answer. Use **judgment** when the user’s intent, preferences, or competing explanations determine what to do. A **mixed** operation has both. Separate the choice, the command, and the check. Permission is a separate question even when the command is fully specified.

| Workflow | Deterministic operation and evidence | Judgment or user decision |
| --- | --- | --- |
| Command discovery and privileges | Read the installed command’s help, package ownership, and exit status. | Select the target machine and least disruptive supported operation. Authorization depends on the action. |
| Apps, defaults and launchers | Query the current default. Validate the chosen desktop file with the helper. Check the resulting window or file association separately. | Select the client and account route. Decide whether an app should become the default. |
| Hyprland, workspaces and input | Query mapped clients and monitor geometry. Run the existing terminal-width helper for Richy Terminal, and check config errors after a change. | Choose the intended monitor, keybinding, layout and acceptable gaps. Diagnose differences. |
| Shell, dock and widgets | Read configured positions and widget IDs. Check the requested widget after shell reload. | Choose placement and whether the interaction feels right. |
| Themes, fonts and backgrounds | Inspect active names and user overlay files. Apply an explicitly chosen theme through its command. | Select colors, legibility and visual fit. |
| Hooks | Check script location, executable mode and whether the named event produces its expected effect. | Choose a trigger, side effects and retry behavior appropriate to the task. |
| System, network, power and updates | Query the active profile, service state, available memory and resource limits. Record measurements before and after. | Decide whether to pause a workload, interrupt a session or trade responsiveness for power. |
| Capture and sharing | Capture the chosen region and check its dimensions. Repeated spinner samples can measure changes in that region. | Choose the relevant surface and decide whether visual change establishes readiness. The user chooses the sharing destination. |

## First extraction

A launcher can produce a warning even when the native validator returns zero. Classify this read-only step with `./richy check-launcher PATH`. It reports `clean` (exit 0), `diagnostics` (exit 1), or `unavailable` (exit 2), and includes the native messages. A valid file can still point at a missing application. Selecting the remedy and verifying that the application opened remain separate steps.

For another improvement pass, review the observed calls in order, state the narrow question whose answer is rule-defined, and replay a candidate against independent cases, including missing evidence. Compare correctness and answer-producing model calls. Keep observations about user-visible behavior distinct from static checks.
