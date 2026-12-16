"""Opt-in two-process Syncthing transport test. No personal profile or tailnet traffic."""

import asyncio
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_tools"))
from peer.engine import Engine
from peer.transport import Gate, Profile, sync_local


async def trial(root):
    left, right = [
        Engine(root / side, root / (side + "-local"), kind)
        for side, kind in (("a", "Windows"), ("b", "Linux"))
    ]
    for e in (left, right):
        with e.lock():
            e.cfg.update(enabled=True, device=uuid4().hex)
    with left.lock():
        left.files.mkdir(parents=True)
        (left.files / "brief.txt").write_text("green")
        left.checkpoint(
            "red", dict(goal="Report", done="green", next="Review", evidence="brief.txt"), ["brief.txt"]
        )
    a, b = Gate(Profile(left), "node-a"), Gate(Profile(right), "node-b")
    try:
        await a.listen("127.0.0.2", {"node-b": "127.0.0.3"}, time.monotonic() + 75)
        await b.listen("127.0.0.3", {"node-a": "127.0.0.2"}, time.monotonic() + 75)
        assert a.listener and b.listener, "Loopback fixture is unavailable"
        await a.dial("node-b")
        assert a.paired and b.paired
        await a.update()
        await b.update()
        for second in range(60):
            await asyncio.sleep(1)
            for gate in (a, b):
                assert gate.profile.proc.poll() is None, "Syncthing startup failed"
            for e in (left, right):
                sync_local(e)
            if second % 8 == 0:
                await a.dial("node-b")
            if (right.files / "brief.txt").exists() and not (right.files / "reply.txt").exists():
                with right.lock():
                    if right.tasks() and right.packet("red")["status"] == "ready":
                        assert (right.files / "brief.txt").read_text() == "green"
                        (right.files / "reply.txt").write_text("ack")
            if (left.files / "reply.txt").is_file():
                assert (left.files / "reply.txt").read_text() == "ack"
                print("PASS real Syncthing pair, task and return file over loopback", second + 1, "s")
                a.close()
                b.close()
                return
        raise AssertionError("Two-way transport timed out")
    finally:
        a.close()
        b.close()
        await asyncio.sleep(0.3)


async def carry(root):
    a, c, b = [
        Engine(root / i, root / (i + "-local"), kind)
        for i, kind in (("desktop", "Windows"), ("middle", "Windows"), ("laptop", "Linux"))
    ]
    for peer in (a, c, b):
        with peer.lock():
            peer.files.mkdir(parents=True)
            peer.cfg.update(enabled=True, device=uuid4().hex)
    for label in ("Windows", "Linux", "Shared"):
        p = a.files / "Skills" / label / ("demo" + label) / "SKILL.md"
        p.parent.mkdir(parents=True)
        p.write_text("example")
    (a.files / "brief.txt").write_text("carried")
    with a.lock():
        a.checkpoint(
            "carry", dict(goal="Offline", done="draft", next="check", evidence="brief.txt"), ["brief.txt"]
        )
    for sender, receiver in ((a, c), (c, b)):
        first, second = Gate(Profile(sender), "first"), Gate(Profile(receiver), "second")
        try:
            await first.listen("127.0.0.4", {"second": "127.0.0.5"}, time.monotonic() + 65)
            await second.listen("127.0.0.5", {"first": "127.0.0.4"}, time.monotonic() + 65)
            await first.dial("second")
            await first.update()
            await second.update()
            for tick in range(50):
                await asyncio.sleep(1)
                sync_local(receiver)
                if tick % 10 == 0:
                    await first.dial("second")
                with receiver.lock():
                    if (
                        receiver.tasks()
                        and receiver.tasks()[0]["status"] == "ready"
                        and (receiver.files / "Skills/Shared/demoShared/SKILL.md").exists()
                        and (
                            receiver.os == "Linux"
                            or (receiver.files / "Skills/Windows/demoWindows/SKILL.md").exists()
                        )
                    ):
                        break
            else:
                raise TimeoutError("Third peer failed to carry the task")
            assert (receiver.files / "brief.txt").read_text() == "carried"
        finally:
            first.close()
            second.close()
            await asyncio.sleep(0.3)
    assert not (c.files / "Skills/Linux").exists()
    assert not (b.files / "Skills/Windows").exists()
    assert not (b.files / "Skills/Linux").exists(), "Middle Windows peer must never hold the Linux payload"
    print("PASS real Syncthing A to C, A offline, C to B, OS filters preserved")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="richy-peer-loop-") as tmp:
        asyncio.run(trial(Path(tmp)))
        asyncio.run(carry(Path(tmp)))
