# Connect a client or account

Richy lets each Git clone choose a chat client and model. The same choice applies to the next coding worker and to linked worktrees. A running tmux session keeps its current client. Detach and reattach to continue working, or exit the chat and run `./_tools/terminal` for a fresh one.

## First installation

On Omarchy, start with Git and Python 3.11 or newer. In the clone run `./richy setup` and choose a provider. The first run checks only core requirements. It shows found and missing items, the exact Omarchy package action, and a manual fallback before downloading anything. Optional tools stay deferred until the core chat is ready; rerun setup after your first chat to review them.

| Command | Effect |
| --- | --- |
| `./richy setup --check` | Inspect core chat readiness, local settings and optional desktop/development requirements without connecting. Exit 1 means configuration checks failed or the configured client is missing. In a fresh clone, inspect `core.ready` for the default client. |
| `./richy setup --dev --check --provider claude` | Print the Claude development plan. Exit 1 means missing dependencies. |
| `./richy setup --dev --provider opencode` | Review and install missing dependencies. This leaves saved account and model preferences alone. |
| `./richy setup --dev --non-interactive` | Install the saved client's optional development environment without a Richy confirmation. Package manager prompts may still apply. |
| `./richy integrations` | Display client availability and local service choices. This performs no network checks. |
| `./richy integrations connect NAME` | Open the service's sign-in flow in a terminal or browser. |
| `./richy integrations verify NAME` | Check one account or model catalog without sending a model prompt. |
| `./richy setup --verify` | Check the configured tracker, linked project and Langfuse connection. |

The development plan checks the selected CLI, Git, SSH, GnuPG, Python, compiler and build tools, terminal and search tools, GitHub CLI, uv, Node.js 22.13+, npm and a Chromium browser. It checks the direct dependencies against both npm locks and the pinned Langfuse SDK. For missing system packages it offers the exact `omarchy pkg add` action; if Omarchy is unavailable, it prints manual package steps and does not guess another installer. It uses `npm ci --ignore-scripts` for missing or mismatched module trees and uv for the SDK. Recheck after installing. Installing the SDK alone sends no metrics. The optional Google Chrome and KVM indicators are separate from development readiness. Voice, Windows, Android images and browser profiles have their own setup steps.

## Choose a model

Use an account you control. Complete registration, authentication, billing and consent in the provider's interface. Never paste keys into a Richy chat, a model ID, a tracked file or an issue. A provider can receive prompts, code and tool results and may charge for usage. Only use trusted workspaces, clients and provider configurations.

| Selection | How it runs | Compatibility |
| --- | --- | --- |
| `codex` | ChatGPT or API sign-in through Codex CLI. Native interactive chat and isolated Codex workers. | Default for existing clones. Keeps workspace-write, on-request interactive approvals and the optional Codex recovery hook. |
| `claude` | Native Claude Code with `claude auth login`, an alias such as `sonnet` or a supported model ID. | Interactive default permissions. Workers use print mode with file read, search and edit tools only. Have the coordinator run shell tests. |
| `opencode` | OpenCode 2.5+ within 2.x. Interactive `mini` and worker `run` both use standalone mode. | Use `provider/model` from the connected catalog. Older 1.x releases lack the tested launch contract. Provider tools, context size and permissions vary. |
| `grok` | xAI through OpenCode with an explicit `xai/grok-…` model. | Requires an xAI connection with access to the selected model. A browser login does not establish API access. |

Choose **one** route. For Claude Code, for example, run the following.

```bash
./richy integrations connect claude
./richy integrations use claude sonnet
./richy integrations verify claude
./_tools/terminal
```

For OpenCode, run `./richy integrations connect opencode` and choose a provider. For Grok, use `./richy integrations connect grok`. List available IDs with `./richy integrations models`. Paste the exact ID into the setup prompt or replace the example below.

```bash
./richy integrations use opencode PROVIDER/MODEL
./richy integrations verify opencode
./_tools/terminal
```

OpenCode can route other model families through its [supported providers and custom endpoints](https://opencode.ai/docs/providers/). Configure those in OpenCode's own user profile. Choose models with tool calling and file editing for worker tasks. OpenCode verification checks catalog membership and a matching credential source. Exit 2 means verification needs manual follow-up, including for local or free endpoints. A listed model or stored credential cannot prove inference access. Try a small prompt in the new chat before assigning work.

Use `./richy integrations use codex default` to return to Codex and clear the override. For scripts use `./richy setup --non-interactive --provider claude --model sonnet`. Changing provider drops the previous model unless you specify a new ID. Settings go in the shared Git directory. No client credentials are copied into preferences.

### What carries over

- Every launcher passes the same startup instructions. Richy commands, project skills on disk, checkpoint files, claims, worktree checks and regressions remain available. In clients without automatic skill discovery, ask the agent to read the relevant `SKILL.md` under `.agents/skills`.
- Use `./richy resume` inside the same chat. Native session identifiers take precedence over a per-launch fallback. If a client omits its identifier, start a fresh launcher per chat. Cross-client conversation history, Codex Apps, hooks and plug-ins do not migrate. Linear still requires Codex Apps.
- Claude and OpenCode use their own permission systems and may retain local history. OpenCode runs with its configured rules and can execute shell commands. Review them before running workers. A Git worktree and a post-run path check cannot sandbox a process. Richy adds no blanket approval flags. Claims, branch validation and rejected out-of-scope changes still apply.
- Tested with Omarchy OpenCode 2.5.1 and Claude Code 2.1.346 using local provider fixtures. Commercial model access, quotas, external MCP permissions and login flows depend on the account. See the [OpenCode CLI](https://opencode.ai/docs/cli/) and [Claude Code CLI](https://code.claude.com/docs/en/cli-reference).

## Interactive permissions and recovery

Review the project before trusting it. Inspect requested modes and the local OpenCode rules with `./richy setup --permissions`. This runs OpenCode diagnostics in the checkout. It does not send a model prompt. `*` means every resource and `pattern` marks a narrower rule with its contents hidden. An unavailable rule list gives no assurance. Saved grants and additional policies can also affect the outcome.

Enable only the choices you want. Each command affects new interactive chats on this machine. Replace `--` with `--no-` on the named option to undo a choice.

```bash
./richy setup --non-interactive --codex-auto-review
./richy setup --non-interactive --claude-auto-review
./richy setup --non-interactive --opencode-ask
```

- **Codex** requests [automatic review](https://learn.chatgpt.com/docs/sandboxing/auto-review) with workspace-write. The reviewer may refuse an action. Disabling the option restores client selection. Workers still use workspace-write without interactive escalation.
- **Claude Code** normally starts in Manual. [Auto mode](https://code.claude.com/docs/en/permission-modes) uses a classifier on supported accounts and models. Check the mode indicator for fallback. `./richy setup --permissions --probe-claude-mode` sends a small tool-free request in a temporary directory and exits with code 2 on mismatch or missing confirmation. This can consume credit. It checks the selected Claude model when Claude is selected, otherwise the client default. A successful probe does not certify individual decisions or enable a shell sandbox. Worker tools remain limited to reading, searching and editing files.
- **OpenCode and Grok** use [client permission rules](https://opencode.ai/docs/permissions/). The optional `richy-ask` agent asks for shell commands, edits and access outside the project. Launch stops if the rules cannot be verified or a conflicting deny is present. This policy adds prompts. It provides neither isolation nor model review. Workers retain their own client rules.

Claude loads this checkout’s `.agents` as a local skills plugin. Review [.claude/settings.json](.claude/settings.json) and the [Codex hook](.codex/hooks.json) before trusting either. Both recover only the matching session after resume or compaction. Use `./richy resume` if hooks are disabled or you use OpenCode. Model logins, plugins and chat transcripts stay with each client.

Review choices live in `richy-review.json` in the local Git common directory. Linked worktrees share these choices. Backups do not transfer them.

## Portable provider tools

Install [Bubblewrap](https://github.com/containers/bubblewrap) and Python 3. User namespaces must be available. The sandbox has a private network and separate writable storage. Other supported invocations begin with `python3 -m pytest`, `python3 -m compileall`, `node --test` or `sh -n` and require those tools in the system runtime. Choose the switches separately for future launches. Use the matching `--no-` switch to undo a choice. Review the checkout and client plugins before trusting them.

```bash
./richy bridge check
./richy setup --non-interactive --guarded-tools
./richy setup --non-interactive --opencode-review
./richy setup --permissions
```

**Guarded tools.** Codex keeps its native reviewer and sandbox. Claude starts with file tools and the Richy stdio server. OpenCode and Grok use Build with host shell, subagent and external-directory denials. The launcher inspects the loaded shell and directory rules before starting. If you also select ask-first, edits still prompt. Only the test subprocess is isolated. Provider processes, native editor access, other client plugins and MCP connections retain their own permissions. Guarded mode limits desktop and terminal operations. Use a separate trusted session for tasks requiring those operations.

**Offline tests.** `./richy bridge run python3 -m unittest discover -s tests` runs on an ephemeral source copy. The `sandbox_run` MCP tool accepts an argument array and returns the exit status and up to 32 KiB of output. Workers receive only this Richy tool. Check the number of tests. The snapshot skips hidden paths, links, project memory, common secret files and large files. Only include projects safe to share with your model. Review test output for sensitive content. Only standard runtime dependencies are available. No command falls back to running project code directly on the host.

**OpenCode review and recovery.** The [server plugin](https://opencode.ai/docs/build/plugins/server) adds `richy_checkpoint` and reads the matching checkpoint on context generation and compaction. Use a new launcher per project. No other chat is searched. The optional reviewer sends eligible existing-file paths and replacement text up to 3,200 characters to the current session model in a separate tool-free request. This can use credit. A native deny stays denied and an explicit ask still prompts. An uncertain result, unrecognized high-impact operation or unavailable reviewer requests confirmation. Noninteractive clients can reject such prompts. Raw shell commands never receive a model-issued grant. Review applies to interactive OpenCode and Grok, independently of the deterministic test command checks. The launcher checks for plugin registration when review is selected.

**Shared apps.** The same server is available to compatible clients with `./richy bridge serve`. Scope GitHub reads with `RICHY_GITHUB_REPO=owner/repo` in the launching environment and an authenticated GitHub CLI. To read Linear issues configure `RICHY_LINEAR_TEAM` and supply a separate `LINEAR_API_KEY` through a trusted local secret manager. Never put a key in the repository, prompt or MCP arguments. These two tools return issue summaries only. They use the selected account and can send results to the model. No sign-in or Codex app permissions transfer. Check which tools are advertised with `./richy bridge status`. This inventory does not verify sign-in or isolation.


## Connect services

| Name | How to finish |
| --- | --- |
| `github` | Use the GitHub CLI web flow. Select your own repository in `./richy setup` to opt into Issues or Projects. Account login alone enables no comments or automatic filing. |
| `langfuse` | Supply the project HTTPS origin and hidden API keys. Richy verifies the project before offering to enable sanitized regression metrics. An existing owner-only credential file is reused. |
| `linear` | Connect Linear in Codex Apps. Check with `./richy integrations verify linear` and choose it in setup if needed. |
| `instagram`, `reddit`, `marketplace` | Opens the provider in your default browser. Complete sign-in and human verification there. Check the account manually. Richy does not copy cookies. Public search tools use separate sessions. For saved Instagram content use a signed-in browser integration. For the separate Reddit profile see the [browser guide](_tools/marketplace/CONTEXT.md). |

For example, `./richy integrations connect instagram` opens Instagram and `./richy integrations verify github` checks the GitHub account. Review [service setup](README.md#connect-services) before enabling external reports.
