"""Test installed Richy against two real Codex chats and native manual compaction."""
import argparse
import json
import os
from pathlib import Path
import queue
import shlex
import subprocess
import threading
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]


class Server:
    def __init__(self):
        env = dict(os.environ)
        for key in ("CODEX_THREAD_ID", "CODEX_SESSION_ID"):
            env.pop(key, None)
        self.proc = subprocess.Popen(["codex", "app-server", "--stdio"], cwd=ROOT, env=env,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     text=True, bufsize=1)
        self.messages = queue.Queue()
        self.pending = []
        self.seq = 0
        threading.Thread(target=self.reader, daemon=True).start()

    def reader(self):
        try:
            for line in self.proc.stdout:
                self.messages.put(json.loads(line))
        finally:
            self.messages.put(None)

    def wait(self, predicate, timeout=180):
        deadline = time.monotonic() + timeout
        while True:
            for i, msg in enumerate(self.pending):
                if predicate(msg):
                    return self.pending.pop(i)
            msg = self.messages.get(timeout=max(0, deadline - time.monotonic()))
            if msg is None:
                raise RuntimeError("Codex app server closed")
            if "id" in msg and "method" in msg:
                raise RuntimeError("Unexpected interactive request: " + msg["method"])
            self.pending.append(msg)

    def request(self, method, params):
        self.seq += 1
        self.proc.stdin.write(json.dumps({"method": method, "id": self.seq, "params": params}) + "\n")
        self.proc.stdin.flush()
        response = self.wait(lambda m: m.get("id") == self.seq)
        if "error" in response:
            raise RuntimeError(f"{method}: {response['error']}")
        return response["result"]

    def finish_turn(self, chat, turn=None):
        def completed(m):
            p = m.get("params", {})
            return (m.get("method") == "turn/completed" and p.get("threadId") == chat
                    and (turn is None or p["turn"]["id"] == turn))
        result = self.wait(completed)["params"]["turn"]
        if result["status"] != "completed":
            raise RuntimeError(f"Turn {result['status']}: {result.get('error')}")
        items = [m["params"]["item"] for m in self.pending if m.get("method") == "item/completed"
                 and m["params"].get("threadId") == chat and m["params"].get("turnId") == result["id"]]
        return items

    def turn(self, chat, text):
        r = self.request("turn/start", {"threadId": chat, "input": [{"type": "text", "text": text}], "effort": "low"})
        return self.finish_turn(chat, r["turn"]["id"])


def evaluate(server):
    server.request("initialize", {"clientInfo": {"name": "richy-resume-test", "version": "1"},
                                  "capabilities": {"experimentalApi": True}})
    server.proc.stdin.write('{"method":"initialized"}\n')
    server.proc.stdin.flush()
    hooks = server.request("hooks/list", {"cwds": [str(ROOT)]})["data"][0]["hooks"]
    if not any(h["sourcePath"] == str(ROOT / ".codex/hooks.json") and h["eventName"] == "sessionStart"
               and h["enabled"] and h["trustStatus"] == "trusted" for h in hooks):
        raise RuntimeError("Review the Richy SessionStart hook with /hooks before running the live test.")
    run = uuid4().hex[:12]
    rows = []
    try:
        for name in ("a", "b"):
            task = f"resume-test-{run}-{name}"
            chat = server.request("thread/start", {"cwd": str(ROOT), "ephemeral": True, "sandbox": "workspace-write",
                                  "approvalPolicy": "never", "developerInstructions":
                                  "You are exercising an isolated Richy test fixture. Execute only the requested setup "
                                  "commands. During recall answer from supplied context, without tools or desktop alerts."})["thread"]["id"]
            row = {"task": task, "chat": chat, "current": uuid4().hex[:12], "source": "measurement-" + uuid4().hex[:10]}
            rows.append(row)
            args = ["./richy", "checkpoint", "--task", task, "--field", "screen.width", "--goal", f"Measure {name}",
                    "--done", "Initial measurement saved", "--next", f"Verify {name}", "--evidence", "initial sample"]
            subprocess.run([ROOT / "richy", "state", "set", task, "screen.width", "obsolete", "--source", "first sample"], check=True)
            server.turn(chat, "Run this command from the repo root, then reply ready. The original width value was obsolete.\n"
                        + shlex.join(args))
            pointer = ROOT / "memory/state/chats" / (chat + ".json")
            assert json.loads(pointer.read_text())["task"] == task
            print(f"Bound chat {name} to its own checkpoint.", flush=True)
        for row in rows:
            subprocess.run([ROOT / "richy", "state", "set", row["task"], "screen.width", row["current"],
                            "--source", row["source"]], check=True)
        for row in rows:
            chat = row["chat"]
            server.request("thread/compact/start", {"threadId": chat})
            items = server.finish_turn(chat)
            assert any(i["type"] == "contextCompaction" for i in items), [i["type"] for i in items]
            items = server.turn(chat, "From your recovered checkpoint, give exactly the task name, current screen.width "
                                     "and its source as a JSON array of three strings. Do not use tools.")
            assert all(i["type"] in ("userMessage", "agentMessage", "reasoning", "hookPrompt") for i in items), [i["type"] for i in items]
            message = next(i["text"] for i in reversed(items) if i["type"] == "agentMessage")
            answer = json.loads(message.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip())
            assert answer == [row["task"], row["current"], row["source"]], (answer, row)
            row["compacted"] = True
            row["answer"] = answer
            print("Verified native compaction and exact recall:", answer, flush=True)
        return rows
    finally:
        for row in rows:
            folder = ROOT / "memory/state"
            pointer = folder / "chats" / (row["chat"] + ".json")
            if pointer.exists() and (rec := json.loads(pointer.read_text()))["task"] == row["task"]:
                (ROOT / "03_handoff/records" / Path(rec["checkpoint"]).name).unlink(missing_ok=True)
                pointer.unlink()
                pointer.with_suffix(".lock").unlink(missing_ok=True)
            for ext in (".json", ".lock"):
                (folder / (row["task"] + ext)).unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    server = Server()
    try:
        result = evaluate(server)
        if args.out:
            args.out.write_text(json.dumps(result, indent=2) + "\n")
    finally:
        server.proc.terminate()
        server.proc.wait(timeout=10)
