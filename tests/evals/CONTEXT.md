# Compare Richy tool and skill behavior

## Inputs

- Reference [runner](regress.py), [exporter](publish.py), [Windows verifier](navigation.py), project skills and the top-level `tests/test_*.py` suites.
- A previously checked run ID for comparison, when available. Use one that includes the same live checks.

## Process

1. Run `./richy regress --offline` to establish a local baseline before changing a Richy tool, skill or learned operation. For a confirmed failure, first add a small sanitized case reproducing it through the relevant entry point. Include an example where the evidence is missing or misleading. See [surface cases](../test_surfaces.py) and [guide checks](../test_guides.py).
2. Fix the source of the failure. Keep judgment separate from checks with fixed answers. Register new entry points in [the runner](regress.py). Run `./richy regress --compare RUN_ID` with the appropriate live options from [the run guide](regression.md). Use a fresh Windows case when the guest behavior changes.
3. Compare recovered, regressed and missing cases. Confirm the Langfuse receipt when tracing is enabled. When something fails, use the case name in the report to rerun the corresponding test with fixture data. Add the new case permanently, correct the tool or guide, and repeat the comparison before adopting it. Never turn a blocked check into a successful fixture.
4. Use `./richy improve` for local priorities. When a GitHub issue update is authorized, follow the [filing and recovery guide](regression.md#track-regressions-by-issue). Check `./richy setup --check` for persistent automatic filing and project settings. Use `--offline` for private replay.

## Outputs

Each run writes private `report.json` and `check.md` files under `.richy-runtime/regression/RUN_ID/`. The report identifies commands, skill revisions, case outcomes, measured timings and delivery status. Keep the comparison and any verified trace link in the task handoff. On a fresh machine, [choose connections](../../README.md#deploy-on-another-machine) before sending metrics or sharing an issue update.

## Check

Require exit 0 and a passing verdict for the tested scope. A comparison fails on missing previous cases, even when all selected cases passed. Runs with tracing require matching remote observations and scores. A requested issue update must also succeed. A replay cannot certify that a real application worked.
