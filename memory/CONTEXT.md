# Record a durable fact

Run `./richy note --fact "..." --evidence "..."` for an established preference, decision or fact. Check its dated file in `memory/entries/`. Cite a user statement, checked file or observation, and recheck changeable facts before use.

For work that spans sessions or workers, use the issue ID or a stable task name. Record an exact result as soon as you check it. Choose a field name another agent can recognize, such as `terminal.width`, `test.export-pdf` or `decision.queue`. Keep a ruled-out approach with its evidence if the next agent might retry it. Use the same key when the answer changes.

```sh
./richy state set TASK FIELD 'exact value' --source 'file and revision, test result, or user decision'
./richy state get TASK FIELD
./richy state forget TASK FIELD --source 'evidence that withdrew it'
```

For a known field, pass the JSON returned by `get` directly to downstream code. It carries the exact value and source together. Use the model to decide what that observation means for the task.

When the evidence is a successful tool response in JSON, copy its field directly. For example, after checking a saved terminal-width measurement, run `./richy state capture TASK terminal.width terminalWidthLogicalPx --source 'saved measurement path and time' < measurement.json`. Missing, null or compound fields fail without changing the saved value. A withdrawal needs explicit evidence and its own `forget` call.

The coordinator maintains the owner-private JSON files in `memory/state/`. JSON preserves the exact value and source for machine lookup. Linked worktrees on this machine read the same records by default. Workers use `state --local` for findings in their own checkout. Each independent clone has its own store. A missing or withdrawn field returns status `unknown` and exit code 1. A read error exits 2. Verify changeable values at their source before acting. Summaries can point to evidence. Only checked evidence establishes or changes a fact.

If a question names a field in ordinary text, `./richy state find TASK 'question'` lists matching current names. For example, “terminal width” matches `terminal.width`. Read a matching record with `get`. When the list is ambiguous or empty, inspect the available names and the underlying evidence before answering.
