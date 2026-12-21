"""Hub transport. Bind only through the localhost port in compose.yaml."""

import http.client
import http.server
import json
import os
from pathlib import Path
import socket
import socketserver
import threading
from .files import Problem, atomic, json_bytes, read, require, slug, timestamp
from .store import Store

SOCKET = "/run/richy/keys.sock"


def key_request(request):
    class Local(http.client.HTTPConnection):
        def connect(self):
            self.sock = socket.socket(socket.AF_UNIX)
            self.sock.settimeout(6)
            self.sock.connect(SOCKET)

    con = Local("localhost")
    try:
        con.request(
            "POST", "/v1/key", body=json_bytes(request), headers={"Content-Type": "application/json"}
        )
        res = con.getresponse()
        require(res.status == 200, "Key service locked or unavailable.")
        return json.loads(res.read())
    finally:
        con.close()


def vault(root, op, body, user):
    if op == "vault-list":
        return {p.stem: read(p)["version"] for p in root.glob("*.enc")}
    name = slug(body["name"])
    path = root / (name + ".enc")
    current = read(path, {"version": 0})
    version = current["version"]
    if op == "vault-store":
        require(body["version"] == version, "Entry changed. Check the current version first.")
        value = body["value"]
        require(isinstance(value, str) and 0 < len(value) <= 16384, "Invalid vault input.")
        version += 1
        enc = key_request(dict(action="seal", item=name, version=version, value=value))
        atomic(path, dict(version=version, encrypted=enc["encrypted"]))
        result = {"version": version}
    else:
        require(version > 0 and body["version"] == version, "Unknown or stale vault item.")
        if op == "vault-sync":
            return current
        require(op == "vault-use", "Unknown vault operation.")
        result = key_request(dict(action="open", item=name, **current))
    with (root / "audit.jsonl").open("ab") as f:
        f.write(
            json_bytes(
                dict(device=user["fingerprint"][:12], item=name, op=op, version=version, at=timestamp())
            )
            + b"\n"
        )
    return result


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Never log request paths, payloads, headers or credential values.

    def reply(self, code, obj):
        data = json_bytes(obj)
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health" and self.server.mode == "hub":
            self.reply(200, {"service": "richy-hub", "protocol": 1})
        else:
            self.reply(404, {})

    def do_POST(self):
        try:
            require(
                not self.headers.get("Origin")
                and self.headers.get("Content-Type") == "application/json"
                and not self.headers.get("Transfer-Encoding"),
                "Invalid request.",
            )
            require(self.path.startswith("/v1/"), "Unknown route.")
            op = self.path[4:]
            length = int(self.headers["Content-Length"])
            limit = 46 * 1024 * 1024 if op == "upload" else 1024 * 1024
            require(0 < length <= limit, "Request too large.")
            auth = self.headers.get("Authorization", "")
            if self.server.mode == "hub" and op != "pair":
                require(auth.startswith("Bearer "), "Device not approved.")
            body = json.loads(self.rfile.read(length))
            result = self.server.dispatch(auth[7:], op, body)
        except Problem as exc:
            return self.reply(409, {"error": str(exc)})
        except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
            return self.reply(400, {"error": "Invalid request."})
        except Exception:
            return self.reply(503, {"error": "Operation unavailable. Check the local service."})
        self.reply(200, result)


class Bounded(http.server.ThreadingHTTPServer):
    slots = threading.BoundedSemaphore(6)

    def get_request(self):
        conn, addr = super().get_request()
        conn.settimeout(25)
        return conn, addr

    def process_request(self, request, addr):
        self.slots.acquire()
        super().process_request(request, addr)

    def process_request_thread(self, *args):
        try:
            super().process_request_thread(*args)
        finally:
            self.slots.release()


def serve(root):
    import fcntl

    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / "coordinator.lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        store = Store(root, lambda op, b, u: vault(root / "vault", op, b, u))
        server = Bounded(("0.0.0.0", 8080), Handler)
        server.mode = "hub"
        server.dispatch = store.request
        server.serve_forever()


def keys():
    from cryptography.fernet import Fernet

    path = Path("/keys/host.key")
    if not path.exists():
        with path.open("xb") as f:
            f.write(Fernet.generate_key())
            f.flush()
            os.fsync(f.fileno())
    cipher = Fernet(path.read_bytes())

    def dispatch(_, op, body):
        require(op == "key", "Invalid operation.")
        if body["action"] == "seal":
            return {"encrypted": cipher.encrypt(json_bytes(body)).decode()}
        result = json.loads(cipher.decrypt(body["encrypted"].encode()))
        require(
            result["item"] == body["item"] and result["version"] == body["version"],
            "Wrong vault version.",
        )
        return {"value": result["value"]}

    Path(SOCKET).unlink(missing_ok=True)
    server = socketserver.UnixStreamServer(SOCKET, Handler)
    server.mode = "key"
    server.dispatch = dispatch
    server.serve_forever()
