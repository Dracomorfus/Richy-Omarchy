---
name: web-designer
description: Design, implement or critique a website, responsive layout or product UI. Use for UI/UX, simplifying a flow, visual hierarchy, accessible states, making interactions feel snappy, or translating visual references into tested improvements.
---

# UI & Web Designer

Start with the job the visitor came to do. Pick one visible success condition and a signal of friction. Respect a request for critique only. For implementation, inspect the project, run it, and change the smallest part of the flow that solves the problem.

## Establish the baseline

- Walk the current route with realistic, non-sensitive content. At desktop and narrow widths, identify the first thing you notice, the next action, and the moment the result becomes clear. Record the steps, mistakes or delay. Separate measured behavior from guesses about the user.
- For a new page, sketch the order of content in plain words. Put the answer or value first, pair the next action with the information needed to choose it, then supply detail. Use the first functional version as the baseline.
- Inspect the existing components, type, spacing, color, imagery and interaction conventions. Preserve what already helps. Give a critique in priority order, with a concrete change and a way to check each observation.

## Make decisions at the point of friction

| Observation | First change to try | Verify |
| --- | --- | --- |
| Several actions compete | Give the primary action a specific verb and object. Lower the emphasis of secondary actions. Place the main action beside its consequence. | Can you tell what happens next without opening a menu? |
| The page is hard to scan | Align related edges, shorten headings, tighten spacing within a group and widen it between groups. Use real content to choose line length. Remove decorative boxes that repeat the same grouping. | Blur or squint at both widths. Does the intended order survive? Read long labels and large numbers unblurred. |
| Mobile feels like a squeezed desktop | Order content by task in the DOM. Let controls wrap before labels truncate. Collapse optional detail first. Reserve image dimensions and keep the focal point in the crop. | Check reflow, zoom, the on-screen keyboard and sticky elements covering content. |
| A small icon is easy to miss | Give the button padding around the glyph. Keep adjacent buttons separate and make the focus ring show the whole target. | Tap just outside the glyph on each edge, then between controls. Confirm only the intended action fires. |
| A menu feels slow on repeat use | Move the highlight immediately on each keypress. In a toolbar, delay the first pointer tooltip briefly, then let nearby labels follow the pointer while scanning. | Hold an arrow key, reverse and press Enter. Check that the highlighted command runs. Leave the toolbar and return to check the delay resets. |
| A click seems to do nothing | Reflect the press immediately. Keep the control in place, show pending work locally and prevent duplicate submission. Defer expensive unrelated work. | Simulate a slow reply, a second tap and a failed request. Check that input survives retry. |
| A transition delays the next step | Remove sequencing that blocks input. Use short, interruptible motion only to explain a state or position change. | Reverse direction mid-transition. With reduced motion, the same information and controls must remain. |
| An error strands the user | Name the problem near the relevant field, preserve valid work and offer a specific recovery action. | Cause the error and finish without retyping unrelated values. |

For a remote save, keep the button width stable, acknowledge with “Saving…”, announce “Saved” after the server confirms, and restore “Retry save” with the draft intact on failure. For reversible optimistic actions, define rollback first. A static local toggle needs no fake wait.

Use semantic controls, explicit labels, visible focus, logical tab order and accessible status messages. Keep hover-only information available to keyboard and touch. Check contrast, empty, loading, success, disabled and error states where they exist. A dialog should support Escape and restore focus to its trigger.

For issues with motion, dense controls or formatted input, use the [interaction examples](references/interaction-examples.md). Try the relevant change on both the first use and a quick repeat. A press can acknowledge input immediately while the outcome is still pending. Keep the visible result accurate if the user cancels, reverses direction or gets an error.

## Learn from a visual reference

Use the references the user provides or asks you to review. For a recording, watch the interaction through its outcome. A thumbnail or caption alone cannot establish how it works. Leave the source unchanged.

Record the observed change, what might explain it, where it could hurt and how you would test it. Separate observations from interpretation. Apply a technique only where it addresses the current task. Keep account details and private media out of project files. Report missing playback or audio explicitly.

## Verify through use

Run the project's own build and interaction tests first. For a simple button flow, the optional [flow checker](scripts/check-flow.mjs) uses Node.js 22 or newer, npm and a local installation of Chromium, Chrome or Microsoft Edge. From the repository root, install the locked dependency once, then try the [bundled demo](scripts/demo.html).

```sh
npm ci --prefix .agents/skills/web-designer --ignore-scripts --no-audit --no-fund
node .agents/skills/web-designer/scripts/check-flow.mjs demo "Save trail" "Trail saved"
```

Repeat with your local development URL, exact accessible button name and a unique result absent before activation. Use only disposable state. The checker repeats the action in fresh Chromium contexts at 320px with touch and reduced motion, and 1280px via Tab and Enter. Use a trusted loopback URL such as `http://127.0.0.1:3000` with same-origin assets and no external redirects. The checker filters requests by origin. Use the project's own tests for sign-in, multi-step actions, cross-origin dependencies and persistent effects.

Inspect the before and after PNGs at both sizes in the private temporary directory printed by the script. Verify the feedback is legible, focus is visible and no overlay hides the result. Repeat the failure path. Automated layout checks alone cannot establish visual quality or accessibility. See [reflow](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html), [focus visibility](https://www.w3.org/WAI/WCAG22/Understanding/focus-visible.html) and [interaction motion](https://www.w3.org/WAI/WCAG22/Understanding/animation-from-interactions.html).

For a speed claim, measure the same build conditions, data, device and cache state over repeated runs. Measure input to first feedback separately from time to completion. Inspect a performance trace for blocking JavaScript, network waits or layout work before optimizing. Use [INP guidance](https://web.dev/articles/optimize-inp) for field data. A scripted timeout or a single local run cannot establish field responsiveness.

Report the task, change, before and after evidence, trade-offs and untested surfaces. Stop when the agreed goal is met. Remove additions that make the task harder or have no clear benefit.
