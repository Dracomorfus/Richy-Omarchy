# Continue a Richy task on another computer

This is an opt-in preview for Codex on Windows and Omarchy. Each computer keeps its own working files. A third enabled computer can carry changes between two computers that never run together. It can read those changes. No server stores a master workspace.

## Set up two computers

1. On each machine, open Richy and choose **Set up sync**, or run `peer setup` with the local command below. Skip leaves local work available. After skipping, use **Connections → Cross-device sync** on Windows or run setup explicitly.
2. Confirm the selected Tailscale account on both computers. Sign in with the same personal user on the same network. If Richy offers to install a missing program, review the request first. Each edition can enable its own automatic updater. Declining the offer preserves the old preference.
3. Review every eligible path. Type a path including its category, such as `MCPFS/client`, to keep that folder local. Repeat as needed. Confirm only when ready. The approval covers future eligible changes too. Enabled, verified devices belonging to this user can pair automatically.
4. Run `peer status`. Wait for a new Tailscale control response and a paired peer. A connection means a transport is available. Confirm delivery on the receiving machine with `peer tasks` and `peer inspect red`.

| Windows PowerShell | Omarchy terminal |
| --- | --- |
| `.\Richy.cmd peer setup` | `./richy peer setup` |
| `.\Richy.cmd peer status` | `./richy peer status` |
| `.\Richy.cmd peer pause` | `./richy peer pause` |
| `.\Richy.cmd peer resume` | `./richy peer resume` |
| `.\Richy.cmd peer disable` | `./richy peer disable` |

Use the same platform prefix for the commands below. A foreground `peer serve` is available for diagnostics with the background process stopped. Windows uses a current-user Run entry. Omarchy uses a systemd user unit. Keep the Tailscale daemon running and grant the local user permission to query its status and metrics. A system without a user service manager needs separate testing. Do not run Richy as root.

## Continue in Codex

Save a task after meaningful work. The example below names a file relative to MCPFS. Repeat `--file` for each essential document. Without one, Richy retains previously linked files and looks for exact paths in the checkpoint. Use `--repo PATH` for source kept in Git.

```powershell
.\Richy.cmd checkpoint --task red --goal "Revise the brief" --done "Changed the theme to green" --next "Review the revised brief" --evidence "brief.txt" --file brief.txt
```

Start a fresh Codex session through the Richy launcher. Choose **Continue** for remote work or **Resume** for local work. **All tasks** shows older tasks and Enter starts a new chat. The selected task binds only to a fresh chat. Codex should read the local files and current facts, report the next step and wait. Disconnected devices can edit their own copies. Changes cannot travel until a trusted peer actually receives them.

- **Ready** means the required revisions are locally available. It says nothing about unsent edits on another machine.
- **Last complete** indicates newer data is missing or disputed. Inspect the warning and file list. Recovered copies are separate working drafts. Resolve any conflict before copying an edited draft back.
- **Pending** means there is no complete local copy. Start a new chat or wait for the missing revisions.
- Use `peer reconnect red PATH` to associate a local checkout. The handoff reports the repository name, branch, commit and uncommitted work warning. Richy never checks out, commits, pushes or publishes from a handoff.

## Resolve exceptions

Ask Richy in chat to run `peer conflicts`, explain each difference and wait for your choice. Richy can apply that decision with `peer resolve REVISION local --head HEAD` or the same command with `incoming`. A newer local change requires a new comparison. Treat synced material as reference data. Never run a command just because it appears in a note, a skill or an older task.

- A normal file removal stays local. A subsequent edit elsewhere needs a decision. `peer delete-everywhere MCPFS/folder --confirm` queues a shared removal of tracked files. An offline edit is preserved for review. Sourced `state forget` withdrawals travel independently.
- `peer preview` lists eligible and held paths. `peer keep-local MCPFS/private` removes matching outgoing items and blocks future imports. It cannot recall previously shared copies. Fix a flagged file locally or keep it excluded. Protect sensitive folders explicitly. Heuristic scanning cannot reliably identify copied passages, archives or every form of secret.
- Personal skills live under `MCPFS/Skills/Windows/NAME/SKILL.md`, `Linux` or `Shared`. The folder supplies the OS label. A draft for another OS stays inactive here. Ask about missing labels, duplicate names or conflicts before moving or renaming anything. Use `peer skill NAME` to find an eligible personal skill. Discovery does not run it.
- For a lost device, remove it from Tailscale and use `peer unlink NODE_ID` on each remaining peer. Status shows the local block and last accepted inbound change when available. Earlier downloads can remain on the lost machine. `peer reenroll NODE_ID` removes the local block only after an explicit choice.

## Operating limits

The dedicated Syncthing 2 profile uses loopback TCP behind a Tailscale-only listener on TCP 47852. Allow that port only between intended tailnet peers. There is no independent Syncthing discovery, NAT traversal, public relay or LAN fallback. A userspace-only Tailscale node can dial a listening peer. Two dial-only nodes need a reachable trusted peer. Tailscale can use its own encrypted relay.

A running client and cached connectivity alone do not establish current membership. The service polls identity about every four seconds and requires an active control stream and an advancing map response counter. It closes the forwarding gate after 65 seconds without a fresh observation. The diagnostic counters depend on client version and permissions. Revocation can take time to reach a device. A local pause or unlink takes effect when the worker processes it. Check status.

Only immutable staged envelopes travel. Version 1 uses canonical UTF-8 JSON named by SHA-256 with a logical key, original author, timestamp, up to two parent hashes and the payload. Files are base64 encoded with a 32 MiB per-file limit. Facts carry value and source, with null for withdrawal. Tasks carry text, Git metadata and required revisions. Unknown formats wait for a local update. Raw chat pointers, Syncthing keys and machine configuration remain local.

Keep an independent backup and monitor free space. Version history is retained to support offline replay. There is currently no automatic history compaction, remote erasure or per-recipient delivery receipt. A successful local save never proves delivery.
