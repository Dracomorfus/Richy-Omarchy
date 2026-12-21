"""One coordinator. An atomic project head publishes only verified immutable revisions."""

import base64
from pathlib import Path
import re
import threading
import time
from .files import (
    atomic,
    check_path,
    json_bytes,
    Problem,
    read,
    require,
    sha,
    slug,
    timestamp,
    validate,
    validate_manifest,
)


def digest(value):
    require(isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value), "Invalid fingerprint.")
    return value


def ident(value):
    require(isinstance(value, str) and re.fullmatch("[a-f0-9]{32}", value), "Invalid session identifier.")
    return value


class Store:
    def __init__(self, root, vault=None):
        self.root = Path(root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.guard = threading.RLock()
        self.vault = vault

    def members(self, kind):
        return [read(p) for p in sorted((self.root / kind).glob("*.json")) if p.is_file()]

    def admin(self, op, fp=None):
        # Local machine operator only. No HTTP route can invoke this method.
        if op == "devices":
            return {k: self.members(k) for k in ("pending", "approved", "revoked")}
        fp = digest(fp)
        p = self.root / "pending" / (fp + ".json")
        a = self.root / "approved" / (fp + ".json")
        block = self.root / "revoked" / (fp + ".json")
        if op == "approve":
            item = read(p)
            require(
                item and time.time() - item["requested"] < 1800 and not block.exists(),
                "Request missing, revoked or expired.",
            )
            require(
                all(u["name"] != item["name"] for u in self.members("approved")),
                "That device name is already approved. Choose a distinct name or revoke the old device first.",
            )
            atomic(a, item)
            p.unlink(missing_ok=True)
            return {"approved": fp}
        if op == "revoke":
            item = read(a)
            require(item, "Device not approved.")
            atomic(block, item)
            a.unlink(missing_ok=True)
            return {"revoked": fp}
        raise Problem("Unknown operator command.")

    def request(self, token, op, body):
        with self.guard:
            require(isinstance(body, dict), "Invalid request.")
            if op == "pair":
                fp = digest(body["fingerprint"])
                name = slug(body["name"])
                require(not (self.root / "revoked" / (fp + ".json")).exists(), "Retired identity.")
                if (self.root / "approved" / (fp + ".json")).exists():
                    return {"paired": True}
                p = self.root / "pending" / (fp + ".json")
                if p.exists() and time.time() - read(p)["requested"] < 1800:
                    return {"pending": fp}
                for f in (self.root / "pending").glob("*.json"):
                    if f.stat().st_mtime < time.time() - 1800:
                        f.unlink(missing_ok=True)
                require(len(self.members("pending")) < 32, "Pairing queue full.")
                atomic(p, dict(name=name, fingerprint=fp, requested=time.time()))
                return {"pending": fp}
            fp = sha(digest(token).encode())
            user = read(self.root / "approved" / (fp + ".json"))
            require(
                user and not (self.root / "revoked" / (fp + ".json")).exists(), "Device not approved."
            )
            now = time.time()
            activity = self.root / "presence" / (fp + ".json")
            if now - read(activity, {}).get("at", 0) > 15:
                atomic(activity, {"at": now})
            if op == "status":
                devices = []
                for u in self.members("approved"):
                    t = read(self.root / "presence" / (u["fingerprint"] + ".json"), {}).get("at")
                    devices.append(
                        dict(
                            name=u["name"],
                            id=u["fingerprint"][:12],
                            last_seen=t,
                            recent=bool(t and now - t < 75),
                        )
                    )
                projects = {
                    p.parent.name: self.view(read(p))
                    for p in (self.root / "projects").glob("*/HEAD.json")
                }
                return dict(device=user["name"], devices=devices, projects=projects)
            if op.startswith("vault-"):
                require(self.vault, "Vault service unavailable.")
                return self.vault(op, body, user)
            key = slug(body["project"])
            proj = self.root / "projects" / key
            hp = proj / "HEAD.json"
            state = read(hp, dict(rev=0, gen=0, writer=None, receipts={}))
            session = ident(body["session"])
            actor = fp + ":" + session
            owner = state["writer"]
            if op == "head":
                return self.view(state, actor)
            if op == "claim":
                require(
                    not owner or owner["actor"] == actor,
                    "Project in use by "
                    + (owner or {}).get("name", "another device")
                    + ". Your prompt has not run.",
                )
                if not owner:
                    state["gen"] += 1
                    state["writer"] = dict(actor=actor, name=user["name"], since=timestamp())
                    atomic(hp, state)
                return self.view(state, actor)
            if op == "fetch":
                rev = body["rev"]
                require(type(rev) is int and 0 < rev <= state["rev"], "Unknown revision.")
                return read(proj / "revisions" / str(rev) / "manifest.json")
            if op == "download":
                rev = body["rev"]
                require(type(rev) is int and 0 < rev <= state["rev"], "Unknown revision.")
                name = check_path(body["path"])
                ref = read(proj / "revisions" / str(rev) / "manifest.json")["files"][name]
                data = (proj / "objects" / digest(ref["sha"])).read_bytes()
                require(sha(data) == ref["sha"], "Corrupt object.")
                return {"data": base64.b64encode(data).decode()}
            if op == "commit":
                rid = ident(body["save"])
                receipt = state["receipts"].get(rid)
                if receipt:
                    require(
                        receipt["actor"] == actor and receipt["request"] == sha(json_bytes(body)),
                        "Mismatched retry.",
                    )
                    return {"rev": receipt["rev"], "released": receipt["released"]}
            require(
                owner and owner["actor"] == actor and body["gen"] == state["gen"],
                "Ownership changed. Reload the project.",
            )
            if op == "release":
                state["writer"] = None
                atomic(hp, state)
                return self.view(state)
            require(state["rev"] == body["base"], "Revision changed. Reconcile before saving.")
            if op == "prepare":
                validate_manifest(body["files"])
                return {
                    "missing": [
                        k for k, v in body["files"].items() if not (proj / "objects" / v["sha"]).exists()
                    ]
                }
            if op == "upload":
                name = check_path(body["path"])
                data = base64.b64decode(body["data"], validate=True)
                validate({name: data})
                require(sha(data) == digest(body["sha"]), "Upload verification failed.")
                obj = proj / "objects" / body["sha"]
                if not obj.exists():
                    atomic(obj, data)
                return {"ok": True}
            require(op == "commit", "Unknown operation.")
            files = body["files"]
            validate_manifest(files)
            old = {}
            if state["rev"]:
                old = read(proj / "revisions" / str(state["rev"]) / "manifest.json")["files"]
            require(old.keys() <= files.keys(), "Global removal is disabled.")
            for v in files.values():
                obj = proj / "objects" / v["sha"]
                require(
                    obj.is_file()
                    and obj.stat().st_size == v["size"]
                    and sha(obj.read_bytes()) == v["sha"],
                    "Missing or corrupt upload.",
                )
            if old != files:
                rev = state["rev"] + 1
                item = dict(rev=rev, parent=rev - 1, device=user["name"], at=timestamp(), files=files)
                atomic(proj / "revisions" / str(rev) / "manifest.json", item)
                state["rev"] = rev
            release = body["release"] is True
            if release:
                state["writer"] = None
            receipts = state["receipts"]
            receipts[rid] = dict(
                rev=state["rev"], actor=actor, released=release, request=sha(json_bytes(body))
            )
            state["receipts"] = dict(sorted(receipts.items(), key=lambda r: r[1]["rev"])[-128:])
            atomic(hp, state)
            return {"rev": state["rev"], "released": release}

    @staticmethod
    def view(state, actor=None):
        owner = state["writer"]
        return dict(
            rev=state["rev"],
            gen=state["gen"],
            writer=owner and owner["name"],
            mine=bool(owner and owner["actor"] == actor),
        )
