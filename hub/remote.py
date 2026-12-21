"""Use the operator's established SSH trust to attach to a Linux launcher on the tailnet."""

import re
import subprocess
from .files import require, slug
from .session import binary


def command(target, folder, project, provider):
    require(
        re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_-]{0,31}@[a-zA-Z0-9][a-zA-Z0-9.-]+\.ts\.net", target),
        "Use user@machine.tailnet.ts.net. Connect and verify its SSH host key first.",
    )
    require(
        re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*", folder),
        "Use a simple home-relative Richy folder.",
    )
    require(provider in ("codex", "claude", "opencode"), "Unknown remote provider.")
    project = slug(project)
    # No arbitrary shell string or prompt crosses the launcher boundary.
    name = "richy-" + project + "-" + provider
    run = (
        f"cd ./{folder} || exit 1; "
        f"if tmux list-clients -t ={name} 2>/dev/null | grep -q .; then echo 'Session already attached'; exit 2; fi; "
        f"exec tmux new-session -A -s {name} ./richy hub open {project} --provider {provider}"
    )
    return [
        "-tt",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ForwardAgent=no",
        "-o",
        "ClearAllForwardings=yes",
        "-o",
        "ConnectTimeout=12",
        target,
        run,
    ]


def attach(target, folder, project, provider):
    args = command(target, folder, project, provider)
    print("Opening a live session on", target, "with", provider, "for", project, flush=True)
    return {"ssh_exit": subprocess.call([binary("ssh"), *args])}
