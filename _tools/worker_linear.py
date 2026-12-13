"""Publish one shared claims report using the local Codex Linear connection."""

import json
import os
import select
import subprocess
import time


MARKER = "<!-- richy-worker-claims -->"
HEADING = "## Richy worker claims"


class LinearSession:
    def __enter__(self):
        self.process = subprocess.Popen(
            ["codex", "app-server", "--stdio"], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        self.buffer = bytearray()
        self.request_id = 0
        try:
            self.request("initialize", {"clientInfo": {"name": "richy", "version": "1"},
                                        "capabilities": {"experimentalApi": True}})
            self.send({"method": "initialized"})
            thread = self.request("thread/start", {"ephemeral": True, "sandbox": "read-only",
                                                   "cwd": os.getcwd(), "approvalPolicy": "never"})
            self.thread = thread["thread"]["id"]
            return self
        except BaseException:
            self.close()
            raise

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self.process.stdin.close()
        self.process.terminate()
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        finally:
            self.process.stdout.close()

    def send(self, message):
        self.process.stdin.write(json.dumps(message).encode() + b"\n")
        self.process.stdin.flush()

    def request(self, method, params):
        """JSON-RPC over stdio. Notifications can interleave with the reply."""
        self.request_id += 1
        self.send({"id": self.request_id, "method": method, "params": params})
        deadline = time.monotonic() + 30
        while True:
            while b"\n" not in self.buffer:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not select.select([self.process.stdout], [], [], remaining)[0]:
                    raise RuntimeError(f"Codex timed out during {method}. Check the Linear connection.")
                chunk = os.read(self.process.stdout.fileno(), 65536)
                if not chunk:
                    raise RuntimeError(f"Codex exited before answering {method}.")
                self.buffer.extend(chunk)
            line, _, tail = self.buffer.partition(b"\n")
            self.buffer = tail
            packet = json.loads(line)
            if "method" in packet and "id" in packet:
                raise RuntimeError("Codex needs interactive input. Publish the report in the connected chat.")
            if packet.get("id") == self.request_id:
                if "error" in packet:
                    raise RuntimeError(f"Codex {method} failed: {packet['error'].get('message')}")
                return packet["result"]

    def call(self, tool, **arguments):
        response = self.request("mcpServer/tool/call", {
            "threadId": self.thread, "server": "codex_apps",
            "tool": f"linear.{tool}", "arguments": arguments,
        })
        if response.get("isError"):
            raise RuntimeError(f"Linear {tool} failed. Check the issue and the connected account.")
        for part in response.get("content", []):
            if part.get("type") == "text":
                return json.loads(part["text"])
        raise RuntimeError(f"Linear {tool} returned no result.")


def report_text(text, marker=MARKER):
    # Linear may omit the HTML marker when converting Markdown back from rich text.
    return "\n".join(line.rstrip() for line in text.splitlines() if line.strip() != marker).strip()


def sync(issue, body, *, heading=HEADING, marker=MARKER):
    """Create or refresh the connected user's top-level Richy report on an issue."""
    if marker not in body.splitlines() or heading not in body.splitlines():
        raise ValueError("Expected a Richy report with its heading and marker.")
    with LinearSession() as linear:
        author = linear.call("get_user", query="me")["id"]
        cursor = None
        while True:
            args = {"issueId": issue, "limit": 100}
            if cursor is not None:
                args["cursor"] = cursor
            page = linear.call("list_comments", **args)
            for comment in page["comments"]:
                if comment.get("parentId") or (comment.get("author") or {}).get("id") != author:
                    continue
                lines = comment["body"].splitlines()
                if marker not in lines and comment["body"].lstrip().splitlines()[:1] != [heading]:
                    continue
                if report_text(comment["body"], marker) != report_text(body, marker):
                    return linear.call("save_comment", id=comment["id"], body=body)["id"]
                return comment["id"]
            if not page.get("hasNextPage"):
                return linear.call("save_comment", issueId=issue, body=body)["id"]
            next_cursor = page.get("cursor")
            if not next_cursor or next_cursor == cursor:
                raise RuntimeError("Linear returned an incomplete comment page.")
            cursor = next_cursor
