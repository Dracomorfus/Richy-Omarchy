# Work on the requested desktop

Start from the user's current request and any applicable handoff. Treat a reported problem as a request to fix it unless the user asks only for an explanation. Reproduce the failure, make the repair, and verify it through the entry point the user relies on. If a test fails, use its result to adjust the fix and retry. Continue until the intended behavior works or a specific blocker prevents further progress.

Before asking permission, check whether the request already covers the action and its effects. Run routine commands, edits, service checks, and retries directly. During testing, use the same authorization for the next in-scope step. Ask only when a consequential choice still belongs to the user, such as whether to discard unsaved work to complete a repair. Name the specific action and consequence, then wait for the answer.

In the main Richy Terminal chat, run `./richy attention question` immediately before asking a question that needs the user's answer, including a structured input prompt. After verifying the requested outcome and recording any handoff, run `./richy attention done` as the last tool call before reporting completion. Startup readiness, progress updates, worker results, and blocked work do not signal completion.

For Omarchy use the [project skill](../.agents/skills/omarchy/SKILL.md), native files, and documented app commands. Its [step review](../.agents/skills/omarchy/step-review.md) identifies what Richy can run and what needs judgment. Use [Richy Navigation](../.agents/skills/richy-navigation/SKILL.md) to choose between the host, Windows guest and Richy Phone. Windows shortcuts apply only inside that guest. Verify the machine and target from available context before UI actions.

| When | Use |
| --- | --- |
| Design, simplify or review a website or product interface | [UI & Web Designer](../.agents/skills/web-designer/SKILL.md) |
| Deploy Richy or change the tracker, tracing or desktop installation | [Guided setup and connection checks](../README.md#deploy-on-another-machine) |
| Rank recurring test failures, file confirmed regressions or measure issue recovery | [Issue evidence and filing](../tests/evals/regression.md#track-regressions-by-issue) |
| A reported failure has an uncertain cause | [Diagnosing bugs](../.agents/skills/diagnosing-bugs/SKILL.md) |
| A Richy skill, helper, or MCP operation changes or fails | [Run and compare the regression suite](../tests/evals/CONTEXT.md) |
| Run an Android app, test an APK or check a mobile website | [Richy Phone navigation and tests](../.agents/skills/richy-phone/SKILL.md) and [device setup](../_tools/phone/CONTEXT.md) |
| Show me, find a file in Files, display a visual or open something for the user on Omarchy | [Use the Show Me skill](../.agents/skills/show-me/SKILL.md) and [native presentation tools](../_tools/show/CONTEXT.md) |
| Reddit posts, public Instagram profiles or posts, or Chicago-area Facebook Marketplace listings | [Use API Anything and background Chrome on workspace 3](../_tools/marketplace/CONTEXT.md) |
| Install, tune or test Windows on Omarchy | [Windows test desktop and guest setup](../_tools/windows/CONTEXT.md) |
| An optional Windows guest has a sign-in or wake problem | [Check the Windows viewer and session](windows-signin.md) |
| The user asks what a change could break, or the change depends on another component | [Check the impact of a change](../.agents/skills/blast-radius/SKILL.md) |
| An everyday request or a project brief has independent coding tasks worth running together | [Coordinate coding workers and path claims](workers/CONTEXT.md) |

For each user-facing change follow [test by use](../tests/by_use/README.md). Exercise the actual user flow on the affected targets. Run Omarchy and terminal checks on the host. Delegate Windows UI cases to the dedicated guest tester, run Android cases on Richy Phone and test responsive sites in mobile Chromium. Use `./richy test-use run all` to check all three environments. Launch the printed Windows case in the signed-in guest and collect the run before reporting success. Keep per-target evidence, resolve blocked or pending cases and retest failed paths.

For a routine status request, follow the [resume contract](../01_resume/CONTEXT.md). For completed work, check the user-visible outcome on the intended machine and cite what the observation proves in the [handoff](../03_handoff/CONTEXT.md).

Use `./richy setup --check` to see the selected tracker and tracing mode. For a requested Langfuse trace, load `~/.local/share/richy/langfuse.env` only in the tracing process. Record the task, skill revision, ordered tool calls and their relevant results. Verify observations against the local result. When the user has authorized a status update to a specific issue, use `./richy regress --issue ISSUE` to link the verified trace from GitHub Issues or Linear. Keep evidence in the local handoff when sharing is off.
