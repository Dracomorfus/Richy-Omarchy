"""Drive each real launcher's task picker up to the Codex process boundary."""

import os
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_tools"))
import harness
from peer import cli
from peer.engine import Engine, read


def exercise(folder):
    windows = cli.system.WINDOWS
    engine = Engine(folder / "home", folder / "private", "Windows" if windows else "Linux")
    engine.files.mkdir(parents=True)
    file = engine.files / "draft.txt"
    file.write_text("before")
    skill = engine.files / "Skills" / "Shared" / "sample" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("inert")
    with engine.lock():
        engine.cfg.update(enabled=True, device=uuid4().hex)
        engine.checkpoint("red", dict(goal="Prepare", done="Ready", next="Publish release",
                                      evidence="draft.txt"), ["draft.txt"])
        engine.cfg["device"] = uuid4().hex
        engine.checkpoint("blue", dict(goal="Local task", done="Edited", next="Review", evidence="draft"))

    calls = []

    def intercept(args, env):
        assert "CODEX_THREAD_ID" not in env and "RICHY_CHAT_ID" not in env
        calls.append(args[-1])
        file.write_text("after")
        return 0

    with ExitStack() as stack:
        replace = stack.enter_context
        replace(patch.dict(os.environ, CODEX_THREAD_ID=str(uuid4())))
        replace(patch.object(cli.system, "engine", return_value=engine))
        replace(patch.object(cli.system, "enabled", return_value=True))
        replace(patch.object(harness.connections, "read", return_value={"provider": "codex"}))
        replace(patch.object(sys.stdin, "isatty", return_value=True))
        replace(patch.object(sys.stdout, "isatty", return_value=True))
        replace(patch("builtins.input", side_effect=["1", "2", ""]))
        replace(patch("builtins.print"))
        if windows:
            import native
            replace(patch.object(native, "config", return_value={"github": "test"}))
            replace(patch.object(native, "home", return_value=engine.home))
            replace(patch.object(harness, "locate", return_value="codex"))
            def launch(args, env):
                result = intercept(args, env)
                cli.flush()
                return result
            replace(patch.object(harness, "run_session", side_effect=launch))
        else:
            replace(patch.object(harness.shutil, "which", return_value="codex"))
            replace(patch.object(harness.subprocess, "call", side_effect=intercept))
        assert cli.active_skills() == {"sample": skill}
        for _ in range(3):
            try:
                harness.launch()
            except SystemExit as exc:
                assert exc.code == 0
        assert len(calls) == 3
        assert "peer continue red" in calls[0] and "wait" in calls[0]
        assert "Publish release" not in calls[0] and "peer continue blue" in calls[1]
        assert calls[2].endswith(harness.START)
        with engine.lock():
            assert engine.obj(engine.db["heads"]["MCPFS/draft.txt"])["data"] == engine.get("MCPFS/draft.txt")
        assert len(read(engine.index)["ready"]) == 2
    print("PASS", engine.os, "launcher, selected task, new chat, skill lookup, local exit flush. Codex stubbed.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        exercise(Path(temp))
