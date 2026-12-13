# Test by using the target surface

Richy owns the acceptance check. Use the Windows testing agent when the behavior belongs to a Windows app, its UI, or the guest workspace. For an Omarchy or Richy CLI change, Richy runs the normal entry point on the host and checks what the user receives. For a cross-machine flow, check both ends.

## Windows handoff

This optional integration expects a Windows VM with its own signed-in Codex CLI. Share the Linux folder `~/Windows` as `\\host.lan\Data` in the guest or map it to `Z:`. Only share with a guest you trust. The folder contains test requests, scripts and responses. For provisioning, shared-drive checks and the optional viewer, see [Windows setup](../../_tools/windows/CONTEXT.md). Each test includes its own copy of the read-only Richy.cmd helper. If your mapping differs, use your actual path to the generated `RichyUseTests` folder.

The guest launcher uses `codex exec --approve-for-me` for each staged test. This keeps the workspace-write sandbox and sends requests for desktop access to automatic review. Only the guest tester uses this setting. Review can still block an action. Keep the blocked receipt and use a fresh case after a fix. A previously staged case contains its own copy of the old launcher.

1. Send one bounded case using `./richy test-use send --task TASK --steps 'User action and observable outcome'`. An optional `--fixture PATH` becomes `fixture.txt` in the guest's private case workspace. An optional `--expect 'exact text'` keeps the acceptance value on the host. Use test data appropriate to the guest.
2. In the signed-in Windows VM, Richy opens the printed **guest_entry** in the guest command prompt, or uses Win+R with the mapped drive entry. Verify the target guest and case path first. The stable launcher writes a guest acknowledgment before resolving the new case on the shared drive. This launches the guest's installed Codex under the dedicated tester instructions in the case. Each case gets its own conversation and workspace under `%LOCALAPPDATA%\Richy\UseTests`. The host and guest exchange the request and result through the existing shared drive. Launch once per case.
3. Run `./richy test-use collect CASE_ID --wait 30` until the tester returns. The guest reports actions and observed behavior. Check the evidence against the acceptance criterion. Exit 0 means pass, 1 means failure, 2 means blocked or invalid, and 3 means pending. A failed or blocked check needs a diagnosis and another attempt. Save the verified result and case ID with the owning task.
