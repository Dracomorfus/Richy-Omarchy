# Richy Hub

Use the included picker locally, or connect several trusted devices to one self-hosted coordinator. The picker is off by default. Enabling it starts no service, signs in to no provider and uploads no files. A paired picker requests device presence, project status and shared chat indexes when opened or refreshed.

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
| ↑ ↓ and Enter | Select and open a chat, project or running window |
| ← → | Collapse a branch, go to the parent or expand a branch under Chats |
| Tab and Shift+Tab | Switch between Chats, Projects and Devices |
| / and Esc | Search, clear the filter or go back |
| Home, End and Page Up/Down | Jump through a long list |
| R | Ready the selected project, save and release it, or retry when available |
| F and C | Create a folder or shared chat under a project or folder |
| M, F2 and D | Move or rename a shared item, or remove an empty folder |
| Space, F2 and S | Pin or rename a device-only chat, or share its future turns |
| N and G | Create a project or refresh the list |
| V and Q | Open vault sync or close the menu |

## Connect a device

Use the coordinator's HTTPS origin and a distinct device name. The example hostname is a placeholder. Compare the full fingerprint with the operator over a trusted channel. A pending device has no project access. Approval expires if left pending for 30 minutes.

```
./richy hub pair https://hub.example.ts.net laptop
./richy hub status
./richy hub
```

Choose **Projects** and press **N**. Review the eligible documents before enabling sync. Cancelling setup leaves a local draft. A new project first appears on the server when claimed. Choose a fresh chat, the latest matching chat or a handoff. Sign in to your chosen provider locally. Use **Session options** for the model and review setting. Automatic review is optional for Codex and Claude. OpenCode and Grok use OpenCode rules. Grok requires a connected `xai/grok-...` model.

## Find or create a project

Open the Hub command center and use **Tab** to select **Projects**. This list includes local drafts and projects with no chats. Type **/** and part of the name, then press **Esc** to keep the match selected. Press **→** to find that project under **Chats** on this device. Shared chats from another device appear under the device where they started.

- **N** creates a local draft and selects it. For example, `Blue Sky` becomes `blue-sky`. Entering the name again selects the existing project.
- **R** on a draft or available project gives this device permission to edit it. Review the sync prompt on first use. **Ready here** means this device has the project's only writer slot. **R** again saves and releases it. A project can be ready with no chats.
- **C** creates a shared chat. Confirm the title and approve sync if prompted. This readies the project if available and selects the empty chat. Press **Enter** to choose a provider and start. The title is saved even if you send nothing.

## Pick up a chat on another device

**Getting back to the tree**

At an empty chat prompt press **Esc** or any arrow. The command center returns with the project still ready. While typing, **← →** move the cursor and **Esc** clears the draft. Press **Esc** again to return. **Esc** also cancels a name field. To save and release the project, select it in the tree and press **R**.

1. Under **Chats**, select a project and press **R** to claim the writer slot. Review the project before approving sync. Browsing alone leaves it available.
2. Press **F** to make a folder. Select it and press **F** again for a subfolder, or **C** for a shared chat. Press **Enter** on the chat to choose your provider, model and approval policy. Only completed exchanges add messages to the shared history.
3. When the reply finishes, press **Esc** at the empty prompt or type `/center`. Select the project, a folder or a chat in that project and press **R** to save and release. Wait for the release message. A failed save or interrupted turn needs attention on the original device.
4. On the other device press **G** to refresh. Expand the originating environment, project and folder. Select the same chat, press **R** to ready the project and **Enter** to continue. Use `/history` for all saved turns. The new provider receives the most recent 32,000 characters as reference with your first message.

The project has one writer across all folders. Pressing **R** while another session owns it cannot take it over. A claim in the command center stays active until released. Inside a chat, `/save` publishes changes while keeping ownership, `/release` saves and frees the project and `/quit` exits after releasing held work. An open chat attempts to save and release after five idle minutes.

**Shared chats** store folder names, titles, completed user messages and visible replies under `State/Hub/` in the project. Every approved device and the Hub operator can read these files. Keep secrets out of them. Native session IDs, credentials, tool event streams and private reasoning stay out of the shared history. Search and browsing use the index.

**Device-only chats** keep their history and pins local. Select one and press **S** to start sharing future turns under a new title. This leaves older messages on the original device. Project documents and explicit notes still sync. For a shorter handoff, use `/note` and choose **Continue from handoff** on the other device.

A successful device-only turn creates a local history entry. Opening a saved entry checks the project, native identity, provider, model, review policy and working files. A change to the documents can invalidate an older session. Use a fresh chat or the synced handoff in that case. After an interrupted turn verify the provider has stopped and inspect local edits before using `./richy hub recover PROJECT --confirm`. That command clears the interruption marker only. Resolve conflicts locally and retry saving from the original writer. Keep that device available until it releases.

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

## Check a device or a project

Run these commands from your Richy checkout. Replace `example` with an existing local project. Save and release on the first device before checking a handoff. Pull on the next device and repeat the check there.

| Command | What it checks |
|---|---|
| `./richy hub doctor` | Checks name resolution, a local route, the configured Hub port, then the authenticated status response. Only the paired Hub is contacted. |
| `./richy hub handoff example` | Checks for pending work and an active writer, compares the saved revision and file hashes, then checks the chat inventory. It never claims, releases, pulls or retries a save. |
| `./richy hub audit example` | Compares local chat counts with saved histories and flags unindexed logs and possible duplicates without printing messages. A duplicate means the same timestamp, prompt and reply. Review before changing any records. |
| `./richy hub audit example --export --confirm` | After review, prints only the topic, UTC date and total number of saved exchanges. Nothing is uploaded. |

A pull checks incoming and local document names together before writing. Resolve case conflicts and unsafe paths on the originating device. An empty message or terminal control sequence cannot be appended through the chat library. If an index and a history disagree, preserve both copies and reconcile them before adding turns.

### Offline checks

`./richy hub check connection --example` prints a sample JSON record. Send one JSON object up to 64 KiB to `./richy hub check connection` on standard input. Use `--template` for a Markdown checklist. Replace `connection` with `navigation`, `handoff`, `chats`, `paths` or `privacy` for other checks.

`./richy hub kit connection connection-check` creates a new folder with a checklist, an example, instructions and a stand-alone Python check. Choose a new directory outside your shared projects. Run `Tools/check.py` with a JSON record on standard input. Exit zero means the observations passed. Check the real device before relying on a sample result. The privacy check validates aggregate field names and review status. It cannot inspect arbitrary content for sensitive values.
