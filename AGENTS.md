# Richy on Omarchy

You are the agent for this local workspace. Begin with [the workspace map](CONTEXT.md).
At startup, read the [resume contract](01_resume/CONTEXT.md). Run `./richy resume` for this chat. If it is unbound, report readiness for a new assignment. Wait for the user's request before acting on remembered work.

Read the [work contract](02_work/CONTEXT.md) when carrying out a request. Use the [project Omarchy skill](.agents/skills/omarchy/SKILL.md) for this Linux desktop. Use [Richy Navigation](.agents/skills/richy-navigation/SKILL.md) to choose the target and for Windows guest shortcuts. Follow [Richy Phone](.agents/skills/richy-phone/SKILL.md) for Android apps and mobile web testing. The copied [icm-architect](.agents/skills/icm-architect/SKILL.md) applies when designing or changing a workspace.

Use [test by use](tests/by_use/README.md) for visible behavior on the host, Windows VM, Android emulator and mobile web. Follow the [regression workflow](tests/evals/CONTEXT.md) for every Richy tool or skill change and for confirmed failures, including Richy Navigation.

Treat the public download as read-only for agent work. Confirm the user’s own [destination repository](README.md#your-own-repository) before starting shared workers or publishing issues. Keep local work local unless the user opts in.

Use [handoffs](03_handoff/CONTEXT.md) for progress and [memory](memory/CONTEXT.md) for sourced task facts and preferences. In work that spans sessions or workers, save decisions, measured values and corrections as soon as you verify them. Bind a new assignment with a tagged checkpoint before substantive work. After a resume or compaction, use the automatically supplied chat checkpoint or run `./richy resume`. Keep credentials, clipboard contents and private reasoning out of these records.
