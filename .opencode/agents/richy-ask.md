---
description: Richy interactive agent that asks before shell commands, edits and external paths
mode: primary
permissions:
  - action: shell
    resource: "*"
    effect: ask
  - action: edit
    resource: "*"
    effect: ask
  - action: external_directory
    resource: "*"
    effect: ask
---

Follow AGENTS.md. Use the current chat's Richy checkpoint. Keep approval requests specific to the task.
