---
name: blast-radius
description: Assess what a proposed change could break when it crosses a component boundary. Trace the affected consumers and test the assumption their behavior depends on.
license: MIT
---

# Check the impact of a change

Start with the proposed edit or actual diff and the behavior its consumers rely on. Follow the boundary that matters for this change. A workspace file may be read by a launcher outside the repository. A service can be enabled and still start before its display is ready.

1. Find who reads, starts, or calls the changed component. Consult the relevant ICM map if one exists, then check the actual consumer, configuration, or protocol. Include an indirect consumer when you can show how the change reaches it.
2. State the assumption and the consequence if it fails. For example, a login terminal depends on the compositor being ready when its process starts. Check the effective service ordering and the affected boot's journal. A successful launch in an existing desktop exercises a different starting condition.
3. Choose the smallest check that could disprove the assumption. Follow the consumer's normal entry point or compare before and after on an isolated fixture. For a planning or review request, prefer existing evidence and read-only probes. Identify any live change that would be needed to settle the question.
4. Report the affected consumer, the evidence, and the outstanding risk. Give the exact observation that would settle an open risk. Link an existing result when two consumers depend on the same behavior.

Adapted from [Lauren Tan’s Pstack blast-radius skill](https://github.com/cursor/plugins/blob/d618077ddf2fa8e8f35e0616b18c8692677a4efb/pstack/skills/blast-radius/SKILL.md). This edition works directly from local configuration, scripts, or a diff and supports a single-agent review. [License](LICENSE)
