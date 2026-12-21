# Richy Hub

Use the included picker locally, or connect several trusted devices to one self-hosted coordinator. The picker is off by default. Enabling it starts no service, signs in to no provider and uploads no files. A paired picker requests device presence and project status when opened or refreshed.

## Start here

Finish [local setup](README.md) first. From the checkout, try the menu once or make it the default for interactive launches.

```
./richy hub
./richy setup --hub
./richy setup --hub-status
./richy setup --no-hub
```

In Richy Terminal press **F9** for the picker and **F9** again to return to a running chat. An existing custom F9 binding takes precedence. New local chats retain your normal model and permissions. With Codex, **Resume local chat** opens its native history picker. Workers and piped commands skip the menu. Use `./richy hub menu --plain` for the numbered project menu on a paired device.

| Key | Action |
| --- | --- |
| ↑ ↓ and Enter | Move and open a selection |
| ← → or Tab | Switch between Sessions, Projects and Devices |
| / and Esc | Search a title, project, model or provider, then clear the filter or go back |
| Page Up, Page Down, Home, End | Jump through a long list |
| Space and F2 | Pin or rename a saved Hub chat on this device |
| N and R | Create a project or refresh the list |
| V | Confirm whether to fetch encrypted vault entries |
| Q | Close a menu |

## Connect a device

Use the coordinator's HTTPS origin and a distinct device name. The example hostname is a placeholder. Compare the full fingerprint with the operator over a trusted channel. A pending device has no project access. Approval expires if left pending for 30 minutes.

```
./richy hub pair https://hub.example.ts.net laptop
./richy hub status
./richy hub
```

Choose **Projects** and press **N**. Review the eligible documents before enabling sync. Cancelling setup leaves a local draft. A new project first appears on the server when claimed. Choose a fresh chat, the latest matching chat or a handoff. Sign in to your chosen provider locally. Use **Session options** for the model and review setting. Automatic review is optional for Codex and Claude. OpenCode and Grok use OpenCode rules. Grok requires a connected `xai/grok-...` model.

## Move work between devices

1. Finish a turn. Use `/title NAME` to label the local session and `/note` to write a short direction for the next device.
2. Use `/release` to save and give up the writer slot. Use `/quit` to close the chat. After five quiet minutes a session also attempts to save and release. Check status after a network interruption.
3. On the other device refresh with **R**, open the project and choose **Continue from handoff**. The new provider sees the synced direction as reference. Native session IDs, titles, pins, transcripts and CLI logins stay on the original device.

A successful turn creates a local history entry. Opening a saved entry checks the project, native identity, provider, model, review policy and working files. A change to the documents can invalidate an older session. Use a fresh chat or the synced handoff in that case. After an interrupted turn verify the provider has stopped and inspect local edits before using `./richy hub recover PROJECT --confirm`. That command clears the interruption marker only. Resolve conflicts locally and retry saving from the original writer. Keep that device available until it releases.

## What is shared

The profile defaults to `~/.local/share/RichyHub` on Linux and `%LOCALAPPDATA%\RichyHub` on Windows. Project folders live under its `MCPFS` directory. Use distinct absolute paths in `RICHY_HUB_PROFILE` and `RICHY_HUB_WORKSPACE` to relocate them. Keep them out of source checkouts, backup roots and other automatic sync folders.

Only approve a dedicated document project that you are willing to share, including future eligible additions. Review `./richy hub preview PROJECT`. Use `.richy-local` for project-relative exclusions, one path per line. Mark a private subtree with `.richy-private`. See the [file rules](hub/files.py) for extensions, exclusions and limits. The filter cannot identify every secret. Previously published revisions persist. Local deletion never deletes remote content.

Use one Hub per trust group. Approved devices can access **all projects and vault entries**. Server operators can read project documents. Vault ciphertext uses a separate local key service and the same operator controls both services. Keep credentials outside projects. Back up the records and key volume separately and protect the device profile. Revoke a lost device promptly. Revocation prevents future access and cannot erase existing copies.

## Run the coordinator

On a dedicated Linux host, install Docker Compose v2 and configure a trusted HTTPS reverse proxy on a restricted network. Run from this checkout. The service publishes only the host loopback port 47854. Keep its storage private. No server installation is needed on client machines.

```sh
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:47854/health
docker compose exec -T hub python -m hub devices
```

Forward the private HTTPS origin to `http://127.0.0.1:47854`. For example, on a dedicated Tailscale node, inspect `tailscale serve status` before assigning an unused HTTPS endpoint. Keep public forwarding off. Use a complete certificate chain. Only loopback accepts plain HTTP on the client.

Compare the fingerprint from each device, then administer it from the coordinator.

```sh
docker compose exec -T hub python -m hub approve FINGERPRINT
docker compose exec -T hub python -m hub revoke FINGERPRINT
```

Release projects before retiring a device. Keep persistent volumes when stopping the containers. Avoid running two coordinators on one records volume. Run `./richy hub --help` for manual project operations and optional vault commands.
