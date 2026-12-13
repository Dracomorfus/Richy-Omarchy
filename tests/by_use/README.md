# Test by using the target surface

Choose the surface the user will actually use. Richy runs Omarchy and terminal checks directly. Use the Windows tester for guest apps, the Android emulator for native phone apps and isolated mobile Chromium for responsive web flows. For a feature spanning several surfaces, exercise each relevant path. Keep the results separate. A smoke test establishes that a test environment works. A feature verdict needs a case for the feature itself.

## Run and collect

Run from the Richy checkout. Start with one target or use `all` for the three built-in cases.

```bash
./richy test-use run android
./richy test-use run web
./richy test-use run windows
./richy test-use run all --task release-check
```

| Target | Action and evidence |
| --- | --- |
| Android | Boot a named Richy AVD, open Settings, check the resumed activity, focused window and rendered list, save a private image and stop the device started for this test. |
| Web | Tap **Save trail** in the bundled demo, verify **Trail saved** in the same touch session, check the viewport and layout, and capture the result. |
| Windows | Stage one Explorer and Notepad case for the dedicated tester. Launch once inside the signed-in VM using the instructions below. The host checks the case ID, exact observation, actions and guide revision. |
| All | Run Android and web sequentially, then stage Windows. A missing dependency or an active virtual device blocks its own check without skipping the other targets. |

Use the printed `run_id` with `./richy test-use collect RUN_ID --wait 60`. Collection reads the stored phone and browser results and checks the Windows reply without replaying actions. The Windows `case_id` identifies the individual guest handoff. The run stays incomplete until all requested targets have evidence. Keep the run ID and the status of each target in the task handoff.

Exit 0 means pass, 1 means failed expectation, 2 means blocked or invalid and 3 means awaiting the guest. A failed or blocked target takes precedence over pending. Inspect each result. Preserve a failed run, fix the cause and run a fresh case. Local receipts in `.richy-runtime/by-use/runs/`, captures in `.richy-runtime/phone/` and guest exchange files can contain private test data. Keep them out of shared reports.

## Test a feature

Use [Richy Phone](../../.agents/skills/richy-phone/SKILL.md) for navigation, test data and recovery, and the [phone setup guide](../../_tools/phone/CONTEXT.md) for dependencies. Choose a trusted app package and an observable condition. The following Android example reads a page without changing the network settings.

```bash
./richy test-use run android --package com.android.settings --select 'Network & internet' --expect-label 'Airplane mode'
./richy test-use run web --url http://localhost:3000 --profile compact --tap-button 'Show details' --expect-text 'Product details'
```

- Use `--apk ./app-debug.apk` with `--package` to install or update a trusted build. Choose an exact `--expect-label` or `--expect-id`. Verify the expected package stays in focus. For multi-screen flows and package handoffs use the phone skill, check each step, and record the evidence.
- By default, an existing Android device is left alone. Only use `--use-running` when targeting a matching, ready test phone is appropriate. That option changes the visible app and leaves the VM running. Never switch profiles or wipe a phone to clear a blocker.
- Web `--url` alone checks touch, viewport and overflow. Add the expected text to verify content. A button tap requires an expected result. Use `--landscape` for web and `--profile` for either engine. Mobile Chromium runs on the host and cannot validate Android or iOS app behavior.
- Android uses KVM and automatic graphics selection, with software rendering in displayless sessions. For a controlled comparison use `--gpu software` or `--gpu host` in a desktop session. On Power Saver the launcher requests a temporary performance hold for at most 90 seconds during cold startup and verification. It releases the hold on exit. Use `--no-boost` for a power-constrained run.

## Windows handoff

For a built-in case, use `results.windows.mapped_entry` or `results.windows.guest_entry` from the run. Skip the custom send step. Verify the correct unlocked guest, open the printed command once and keep the VM awake. On a workspace with automatic pausing, switching away can suspend the test. Never treat an acknowledgment, a copied file or a pending case as proof of a working Windows UI.

This optional integration expects a Windows VM with its own signed-in Codex CLI. Share the Linux folder `~/Windows` as `\\host.lan\Data` in the guest or map it to `Z:`. Only share with a guest you trust. The folder contains test requests, scripts and responses. For provisioning, shared-drive checks and the optional viewer, see [Windows setup](../../_tools/windows/CONTEXT.md). Each test includes its own copy of the read-only Richy.cmd helper. If your mapping differs, use your actual path to the generated `RichyUseTests` folder.

The guest launcher uses `codex exec --approve-for-me` for each staged test. This keeps the workspace-write sandbox and sends requests for desktop access to automatic review. Only the guest tester uses this setting. Review can still block an action. Keep the blocked receipt and use a fresh case after a fix. A previously staged case contains its own copy of the old launcher.

1. For a custom Windows feature, send one bounded case using `./richy test-use send --task TASK --steps 'User action and observable outcome'`. An optional `--fixture PATH` becomes `fixture.txt` in the guest's private case workspace. An optional `--expect 'exact text'` keeps the acceptance value on the host. Use test data appropriate to the guest.
2. In the signed-in Windows VM, Richy opens the printed **guest_entry** in the guest command prompt, or uses Win+R with the mapped drive entry. Verify the target guest and case path first. The stable launcher writes a guest acknowledgment before resolving the new case on the shared drive. This launches the guest's installed Codex under the dedicated tester instructions in the case. Each case gets its own conversation and workspace under `%LOCALAPPDATA%\Richy\UseTests`. The host and guest exchange the request and result through the existing shared drive. Launch once per case.
3. Run `./richy test-use collect CASE_ID --wait 30` until the tester returns. The guest reports actions and observed behavior. Check the evidence against the acceptance criterion. Exit 0 means pass, 1 means failure, 2 means blocked or invalid, and 3 means pending. A failed or blocked check needs a diagnosis and another attempt. Save the verified result and case ID with the owning task.
