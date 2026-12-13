# Hand off a task

For substantive work, run `./richy checkpoint --goal "..." --done "..." --next "..." --evidence "..."` from the workspace root. Use “Complete” when the work is finished. Each call creates one dated Markdown record in `03_handoff/records/`. Use `./richy status` to verify the latest record.

If the task has [current facts](../memory/CONTEXT.md), add `--task TASK` to the checkpoint. Add `--field FIELD` for each fact the next step needs. A fresh agent can run those lookups directly, including after later corrections. A task-only pointer lists available fields.

Inside Codex, checkpoints also update a private pointer for the calling chat. Create a tagged checkpoint when taking on a task. An untagged progress checkpoint keeps the chat’s previous task and selected fields. Use `./richy resume` to check that chat’s next action and current values.
