---
name: diagnosing-bugs
description: Investigate a reported failure or regression whose cause is uncertain. Reproduce the specific symptom, test competing explanations and verify the fix on the affected machine.
license: MIT
---

# Diagnosing bugs

Turn the user's observation into a check that can fail for the same reason. Name the entry point, the expected behavior, and the condition that triggers it. For a window that opens too narrow, measure its edges against the usable display bounds at the same scale. For a failure that happens at login, capture the order of events in the affected boot.

For Richy Terminal on Omarchy, run `./richy terminal-width` from the workspace root. It measures the mapped startup window on workspace 1 against its own monitor. A measured result (exit 0) reports exact full-display and usable-area matches. An inconclusive result (exit 1) gives the missing evidence. Use the user's request to decide which monitor and bounds they meant, whether a gap is a problem, and what further observation would establish a cause or confirm cold-boot behavior.

1. Establish a failing example. Save the smallest useful observation, such as the failing input and exit status, the window geometry, or the timestamped service error. An intermittent failure may need several observations. If reproducing it would disrupt the user's session, start with existing evidence and name any condition you could only approximate.
2. Locate the cause. Choose a probe whose outcome distinguishes the plausible explanations. For example, a compositor reporting a window on the wrong workspace points to placement, while the terminal exiting before a window exists points to startup. Change one relevant input at a time.
3. When a fix is in scope, make the smallest change supported by the observation. Where a regression test can exercise the failing behavior through a real entry point, run it before and after the change. Rerun the original check and remove temporary instrumentation.
4. Report what failed, what explained it, and what the final check observed. If the original condition still needs a cold boot, a different device, or another event, identify that remaining check in the handoff.

Adapted for local desktop and CLI work from [Matt Pocock’s diagnosing-bugs](https://github.com/mattpocock/skills/blob/de544d8daf3a6da0c6e55fee8b0c136bef0b1b8e/skills/engineering/diagnosing-bugs/SKILL.md). Richy records the result in its existing handoff. [License](LICENSE)
