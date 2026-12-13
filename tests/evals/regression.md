# Run the regression checks

Run commands from the Richy checkout. The normal entry point is `./richy regress`. It replays the project tests locally. When you opt into Langfuse, it records one trace with grouped scores and checks the results in Langfuse. It does not launch apps, poll the guest or search Facebook unless you select that check. No background service is required.

## Setup

Use [guided setup](../../README.md#deploy-on-another-machine) to connect services. Local replay uses Git, Python, fd and desktop-file-utils. The SDK lives in a separate environment. The publisher reads only the three Langfuse settings from the owner's `~/.local/share/richy/langfuse.env` file (mode 600). Use `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_BASE_URL` with the project's HTTPS endpoint. Never put keys in a case, command line or report.

```sh
./richy setup
./richy setup --verify
```

The npm step is optional and supports the [social tools](../../_tools/marketplace/CONTEXT.md). Use `./richy setup --non-interactive --langfuse off` to stop tracing for this clone. Missing credentials or a delivery failure after opting in will fail a traced run.

## Choose the evidence

| Command | Scope |
| --- | --- |
| `./richy regress --offline` | Run the local suites in fixtures. No Langfuse connection or live UI. |
| `./richy regress` | Run the same tests and verify delivery if Langfuse is enabled. |
| `./richy regress --issue GH-12` | Share the result on an existing issue. Substitute a GitHub number or Linear ID for the configured tracker. This updates the author's **Richy regression** comment with counts, run ID, revision and any verified trace link. Only use it with permission to share these details. |
| `./richy regress --marketplace` | Also execute a public Chicago guitar search through the installed MCP client. |
| `./richy regress --social` | Include the Marketplace check above plus five live checks across Reddit, Instagram and Marketplace. Browser checks require hidden workspace 3 and unchanged keyboard focus. |
| `./richy regress --show` | Exercise Files selection, preview, Markdown, PDF, images, a video frame, a chart, process steps, interactive HTML, a public example page and offline keyboard controls. Leave workspaces 8 and 3 hidden. |
| `./richy regress --show-case CASE_ID` | Include the two measured model runs for a saved [Show Me benchmark](show_model.py) with a matching skill revision and prompt. Combine with `--show` for fresh app checks. |
| `./richy regress --phone` | Run [test by use](../by_use/README.md) for Android Settings and the mobile web touch demo. Start with the emulator stopped. Only the results and timings enter the trace. Combine with `--windows-case CASE_ID` for a completed Windows handoff. |
| `./richy regress --windows-focus` | On the already focused Windows viewer, test Win+R and Escape with label recognition. |
| `./richy regress --prepare-windows` | Stage a new dedicated Explorer and Notepad case with the current guide. |
| `./richy regress --windows-case CASE_ID` | Collect evidence for the specified case and compare its result with the private marker and guide revision. |
| `./richy regress --compare RUN_ID` | Repeat a previous run's checks, report changes and fail for any missing case. Supply matching live flags. |

For `--social`, close the dedicated Reddit verification window first. A verification challenge or a busy profile fails the live check. Use the [site guide](../../_tools/marketplace/CONTEXT.md) to prepare a new verification window if needed. Live traces include workspace and focus results. Page contents and profile data stay out of the report.

Live flags can be combined. For Explorer and Notepad, use the [guest tester](../by_use/README.md) to launch the printed guest entry once, check the result, then collect it with the regression command. A receipt represents that case's observed run. Collecting it again does not retest the app. Missing, malformed, blocked or pending evidence cannot pass. The [focus check](../by_use/focus.py) reads the standard English Run label in the lower left on this host's XWayland viewer. It needs workspace 5, an unlocked signed-in desktop, Hyprland, libXtst, grim and Tesseract. It never types a command. Leave the viewer focused for this brief check.

The [Windows setup guide](../../_tools/windows/CONTEXT.md) covers host and guest prerequisites. The Explorer check stages Richy.cmd in its private case folder and requires confirmation of a successful controls query. The tester requests a reviewed accessibility check scoped to a new Explorer window and its own synthetic document. Existing user windows are outside the test. The guest's [review policy](../by_use/README.md) is separate from Computer Use's per-application approvals. If approval is denied, keep the blocked receipt and diagnose the reason before staging a fresh case.

## Track regressions by issue

1. Run `./richy regress --offline` on a known working revision. If a later run fails, repeat the suite on the same failing revision. Inspect `./richy improve`. A case needs a passing baseline and two consecutive replay assertion failures with the same target and name on the same failing revision. A missing comparison case, unavailable service, error, skip or live check cannot establish a confirmed failure. An invalid or interrupted run breaks the confirmation history. Get a fresh passing baseline after a gap.
2. Priority runs from P0 (highest) to P3. Start with high severity for state, resume, checkpoint, workers, setup, improve and regress. Other targets start at medium. Override a case for one command with `./richy improve --severity test_suite.Class.test_case=critical`. Low, medium, high and critical map to P3, P2, P1 and P0. Three or more failures in at least half the comparable pass/fail samples over the last ten runs promote the case one level, up to P0. Ties use failure rate and count.
3. With permission to open GitHub issues, use `./richy improve --file` for the latest completed evidence. Include any severity overrides on that command. Use `./richy regress --file-regressions` to perform that check automatically on one new run or enable [persistent filing](../../README.md#track-improvements). A failing run still exits nonzero. Explicit `--issue` updates only the selected ticket. Offline replay never publishes. Review the returned filing receipt and retry the latest run with `./richy improve --file` if delivery failed.
4. GitHub receives the target, case name, severity, priority, sample counts, run IDs and a verified trace link when available. A marker based on target and case identifies an existing open issue. Richy reuses that issue and refreshes its own triage comment. It stops on ambiguous matches. Serialize filing through a single coordinator when using multiple clones. A clone's lock cannot serialize another machine. Board sync is optional.
5. After a repair, use `./richy regress --issue GH-12` with the real identifier. Use `./richy improve --issue GH-12` to inspect the linked run timeline, tracked case outcomes, whole-suite pass percentages, and changes from the first and previous linked runs. Only explicit fail-to-pass transitions count as recovery. Newly added and missing cases are separate. Inspect both the tracked case and the rest of the suite. Reports and issue associations stay in this checkout under `.richy-runtime/regression/`. A fresh clone starts without that local history.

## Compare native Astra and the Show Me skill

Run `python3 tests/evals/show_model.py` to use two ephemeral GPT-6.3-Astra sessions at medium reasoning with the same six synthetic requests in separate temporary folders. The second gets the project skill and CLI. This consumes model usage. The benchmark records the proposed routes, ambiguity handling and artifact checks as pass indicators with observed command counts, usage and timing. It never executes model-supplied commands. Compare both measurements as individual samples. The script prints a case ID for `--show-case`. A saved case records the earlier trials, including their original tool implementation.

The [live suite](show.py) separately calls fixed commands through Richy's entry point. Desktop trials check each new window's app, workspace, title and focus, then close only matching test windows. The keyboard test uses the pinned Playwright dependency and offline Chrome. It checks switching views, table controls and displayed values. Fixture generation uses ImageMagick, FFmpeg and librsvg. The external example is https://example.org/. Live captures and model answers are excluded from Langfuse.

## Interpret the data

- Each command, desktop helper and skill has its own result. Skill cases exercise documented behavior on controlled inputs. They do not evaluate unrestricted model judgment. Workers use temporary remotes and simulated GitHub and Linear clients. Dictation uses a synthetic draft. No live microphone, third-party messaging or repository push is needed.
- Every [MCP search](../../_tools/marketplace/client.mjs) uses local-only mode. Live regression traces include call order, attempt status, elapsed milliseconds, tool choice, argument checks and listing counts. The relevance check is a keyword heuristic. Listings, screenshots, prompts, raw results, case markers and credentials stay out of Langfuse.
- Trace nesting mirrors the report. Since the exporter runs after the checks, use each case's recorded `ms` for test timing. A read-back mismatch returns nonzero. Inspect the sanitized result, the environment and the SDK version before rerunning. Offline success establishes only local results.
- For a model-backed test, expose measured calls through `self.generations` as a list of objects with `model`, `usage_details` containing integer `input` and `output` token counts, and optional observed `cost_usd`. The exporter sends these as generation observations. Keep missing cost unknown. The current Windows receipt reports no usage, and the local fixtures require no model.
- Use `python3 -m unittest discover -s tests` for detailed local failure diagnostics. The regression report keeps only the case identity, outcome and safe metrics. Exit 1 means a check failed. Exit 2 means the requested run or its delivery could not be verified.
