# Check a Windows guest after sleep

Start with the [Windows setup and recovery guide](../_tools/windows/CONTEXT.md#recovery). Confirm the user has a VM and identify its viewer, console and shared folder before using the [Windows tester](../tests/by_use/README.md). Richy runs on the host without a VM.

1. Check the guest power state in its VM manager. If the VM pauses when hidden, make the viewer visible and check again.
2. Compare the remote desktop with the VM console. A drawn frame can be stale. Look for an active desktop or an actionable sign-in prompt. Let the user handle credentials.
3. When the console is responsive and the viewer is stale, reconnect the viewer. Get the user's decision before interrupting active sessions or restarting a guest with unsaved work.
4. Verify the actual desktop and keyboard input. In the focused guest, open Run with Win+R and dismiss it with Esc. Record what worked and the time until the desktop was usable. Distinguish a viewer reconnect from a full guest restart.

The optional automated focus check assumes an English Windows desktop and an XWayland viewer on workspace 5. See [live checks](../tests/evals/regression.md#choose-the-evidence) before running it.
