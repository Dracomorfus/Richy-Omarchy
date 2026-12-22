"""Richy native client. Only the chosen project is eligible for upload."""

import base64
import contextlib
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import urllib.parse
import urllib.request
import urllib.error
from .files import (
    atomic,
    json_bytes,
    manifest,
    Problem,
    read,
    regular,
    require,
    safe_dest,
    scan,
    sha,
    slug,
    timestamp,
    validate,
    validate_manifest,
)


def profile():
    if os.getenv("RICHY_HUB_PROFILE"):
        return Path(os.environ["RICHY_HUB_PROFILE"]).resolve()
    return Path(os.getenv("LOCALAPPDATA", Path.home() / ".local" / "share")) / "RichyHub"


def workspace():
    return Path(os.getenv("RICHY_HUB_WORKSPACE", profile() / "MCPFS")).resolve()


def url_check(url):
    parsed = urllib.parse.urlsplit(url)
    require(
        parsed.hostname
        and not (
            parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path.strip("/")
        ),
        "Use the hub origin without credentials or paths.",
    )
    local = parsed.hostname in ("127.0.0.1", "localhost", "::1")
    require(
        parsed.scheme == "https" or (parsed.scheme == "http" and local),
        "Use verified HTTPS outside the local test.",
    )
    return url.rstrip("/")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def transport():
    handlers = [urllib.request.ProxyHandler({}), NoRedirect]
    if os.name == "nt":
        # A cached, expired intermediate can shadow a valid server-supplied chain.
        # Use only roots trusted for server authentication, and require a full chain.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        for data, encoding, trust in ssl.enum_certificates("ROOT"):
            if encoding == "x509_asn" and (trust is True or ssl.Purpose.SERVER_AUTH.oid in trust):
                context.load_verify_locations(cadata=data)
        handlers.append(urllib.request.HTTPSHandler(context=context))
    return urllib.request.build_opener(*handlers)


class Client:
    def __init__(self, path=None):
        self.path = path or profile()
        self.config = read(self.path / "device.json", {})
        self.http = transport()

    def pair(self, url, name):
        url = url_check(url)
        name = slug(name)
        if self.config:
            require(
                self.config["url"] == url and self.config["name"] == name,
                "Already registered. Use a different private profile.",
            )
        else:
            self.config = dict(url=url, name=name, token=secrets.token_hex(32))
            atomic(self.path / "device.json", self.config)
        fp = sha(self.config["token"].encode())
        return self.call("pair", fingerprint=fp, name=name)

    def call(self, op, **data):
        require(self.config, "Run hub pair first.")
        headers = {"Content-Type": "application/json"}
        if op != "pair":
            headers["Authorization"] = "Bearer " + self.config["token"]
        req = urllib.request.Request(
            url_check(self.config["url"]) + "/v1/" + op, json_bytes(data), headers
        )
        try:
            with self.http.open(req, timeout=5 if op == "status" else 30) as r:
                return json.loads(r.read(50 * 1024 * 1024))
        except urllib.error.HTTPError as e:
            if e.code == 409:
                try:
                    message = json.loads(e.read(4000))["error"]
                except (ValueError, KeyError):
                    message = "Request rejected."
                raise Problem(re.sub(r"[\x00-\x1f\x7f]", "", message)[:200]) from None
            raise Problem("Hub request failed (%s). Check its status." % e.code) from None
        except (ValueError, OSError, TimeoutError):
            raise Problem(
                "Hub unavailable. Check Tailscale, HTTPS and the saved URL. Work remains local."
            ) from None

    def vault_sync(self):
        items = self.call("vault-list")
        for name, version in items.items():
            packet = self.call("vault-sync", name=slug(name), version=version)
            require(set(packet) == {"encrypted", "version"}, "Invalid encrypted record.")
            atomic(self.path / "vault" / (slug(name) + ".enc"), packet)
        return items


class Project:
    def __init__(self, client, name, folder=None):
        self.client = client
        self.name = slug(name)
        self.root = (folder or workspace()) / self.name
        self.meta = client.path / "local" / self.name
        self.meta.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.state_file = self.meta / "state.json"
        regular(self.root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        require(not self.meta.is_relative_to(self.root), "Do not place the device profile in a project.")
        self.load()

    def load(self):
        self.state = read(self.state_file, dict(session=secrets.token_hex(16), rev=0, files={}, gen=None))

    @contextlib.contextmanager
    def exclusive(self):
        with (self.meta / "client.lock").open("a+b") as f:
            try:
                if os.name == "nt":
                    import msvcrt

                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise Problem("Project already open locally. Return to its window.") from None
            self.load()
            yield self

    def persist(self):
        atomic(self.state_file, self.state)

    def rpc(self, op, **data):
        return self.client.call(op, project=self.name, session=self.state["session"], **data)

    def preview(self):
        raw, skipped = scan(self.root)
        return {
            "folder": str(self.root),
            "eligible": list(raw),
            "excluded_count": len(skipped),
            "bytes": sum(map(len, raw.values())),
            "revision": self.state["rev"],
        }

    def accept(self):
        self.preview()
        self.state["approved"] = True
        self.persist()

    def settle(self):
        if "pending" in self.state:
            request = self.state["pending"]
            ack = self.rpc("commit", **request)
            self.state.update(
                rev=ack["rev"], files=request["files"], gen=None if ack["released"] else request["gen"]
            )
            del self.state["pending"]
            self.persist()

    def update(self, rev):
        if self.state["rev"] == rev:
            return
        require(
            rev > self.state["rev"],
            "Hub is behind this device. Check for a restored or different server.",
        )
        remote = self.rpc("fetch", rev=rev)["files"]
        validate_manifest(remote)
        local = manifest(scan(self.root)[0])
        # Check the combined namespace before the first download or write.
        # Each side alone may be portable even when their folder names collide.
        validate_manifest({**local, **remote})
        previous = self.state["files"]
        incoming = {}
        for k, row in remote.items():
            if local.get(k) == row or previous.get(k) == row:
                continue
            require(
                local.get(k) == previous.get(k),
                "Conflicting local edit. Preserve both and reconcile before updating.",
            )
            safe_dest(self.root, k)
            data = base64.b64decode(self.rpc("download", rev=rev, path=k)["data"], validate=True)
            require(sha(data) == row["sha"] and len(data) == row["size"], "Download verification failed.")
            incoming[k] = data
        validate(incoming)
        # Every object was verified before the first write. A crash replays the same revision.
        for key, data in incoming.items():
            target = safe_dest(self.root, key)
            before = local.get(key)
            require(
                (not target.exists() and before is None)
                or (target.is_file() and before and sha(target.read_bytes()) == before["sha"]),
                "Document changed during download. Retry.",
            )
            atomic(target, data)
        self.state.update(rev=rev, files=remote)
        self.persist()

    def pull(self):
        self.settle()
        head = self.rpc("head")
        self.update(head["rev"])
        return head

    def acquire(self):
        require(self.state.get("approved"), "Review with hub preview, then enable this project.")
        self.settle()
        if not self.state["rev"] and not scan(self.root)[0]:
            require(
                self.rpc("head")["rev"], "Create a guide with hub init or add a document before claiming."
            )
        self.persist()
        head = self.rpc("claim")
        self.state["gen"] = head["gen"]
        self.persist()
        try:
            self.update(head["rev"])
        except Exception:
            if not self.state.get("busy"):
                self.drop()
            raise
        return head

    def drop(self):
        require(
            not self.state.get("busy") and not self.state.get("pending"),
            "Resolve the active turn or pending save first.",
        )
        self.rpc("release", gen=self.state["gen"])
        self.state["gen"] = None
        self.persist()

    def save(self, release=False):
        require(not self.state.get("busy"), "Active or interrupted turn. Verify its result first.")
        self.acquire()
        raw, _ = scan(self.root)
        files = {
            **self.state["files"],
            **manifest(raw),
        }  # A local removal never deletes another device's copy.
        validate_manifest(files)
        args = dict(base=self.state["rev"], gen=self.state["gen"])
        missing = self.rpc("prepare", files=files, **args)["missing"]
        for key in missing:
            require(key in raw, "A required local document is missing.")
            self.rpc(
                "upload",
                path=key,
                data=base64.b64encode(raw[key]).decode(),
                sha=files[key]["sha"],
                **args,
            )
        require(manifest(scan(self.root)[0]) == manifest(raw), "Files changed while saving. Retry.")
        self.state["pending"] = dict(files=files, release=release, save=secrets.token_hex(16), **args)
        self.persist()
        self.settle()
        return {"revision": self.state["rev"], "released": release, "files": len(files)}

    def checkpoint(self, task, direction, reason, next_step):
        task = slug(task)
        self.acquire()
        stamp = timestamp()
        tag = stamp.replace(":", "") + "-" + secrets.token_hex(4)
        device = self.client.config["name"]
        handoff = f"State/Tasks/{task}/Sessions/{device}/{self.state['session']}/{tag}.md"
        edits = {
            "State/Direction.md": f"# {task}\n\n{direction}\n\n## Next\n\n{next_step}\n\n[Latest handoff]({handoff[6:]})\n",
            f"State/Decisions/{tag}.md": f"# {task}\n\n{reason}\n\nSource: owner checkpoint on {device} at {stamp}\n",
            handoff: f"# {task} · {device}\n\n{stamp}\n\n{direction}\n\n## Why\n\n{reason}\n\n## Next\n\n{next_step}\n",
        }
        validate({k: v.encode() for k, v in edits.items()})
        for k, data in edits.items():
            atomic(safe_dest(self.root, k), data.encode())
        return self.save()

    def search(self, text):
        found = []
        for key, data in scan(self.root)[0].items():
            if key.endswith(".md"):
                for n, line in enumerate(data.decode("utf-8-sig", "replace").splitlines(), 1):
                    if text.casefold() in line.casefold():
                        found.append({"file": key, "line": n, "text": line[:240]})
                        if len(found) == 60:
                            return found
        return found
