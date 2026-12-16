"""A private Syncthing profile behind a short-lived Tailscale-only forwarding gate."""

import asyncio
import copy
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import time
import xml.etree.ElementTree as XML
from dataclasses import dataclass
from pathlib import Path

from .engine import atomic, read, wire
from .platform import lock

PORT = 47852
FRESH = 65
STID = re.compile(r"(?:[A-Z2-7]{7}-){7}[A-Z2-7]{7}")
NODE = re.compile(r"[a-zA-Z0-9_-]{3,96}")


def binary(name):
    exe = shutil.which(name)
    if not exe and os.name == "nt":
        if name == "tailscale":
            path = Path(os.environ["ProgramFiles"]) / "Tailscale" / "tailscale.exe"
            exe = str(path) if path.is_file() else None
        elif name == "syncthing":
            root = Path(os.environ["LOCALAPPDATA"]) / "Microsoft/WinGet/Packages"
            options = sorted(
                root.glob("Syncthing.Syncthing_Microsoft.Winget.Source_*/syncthing-windows-*/syncthing.exe")
            )
            exe = str(options[-1]) if options else None
    if not exe:
        raise ValueError("Missing " + name)
    return exe


def ts(*args):
    return subprocess.run(
        [binary("tailscale"), *args], check=True, timeout=7, capture_output=True, text=True, encoding="utf8"
    ).stdout


def status():
    return json.loads(ts("status", "--json"))


def verified(net):
    me = net.get("Self") or {}
    user = me.get("UserID")
    who = net.get("User", {}).get(str(user), {})
    if (
        net.get("BackendState") != "Running"
        or not me.get("Online")
        or not user
        or not who.get("LoginName")
        or not NODE.fullmatch(me.get("ID", ""))
        or me.get("Tags")
        or me.get("Expired")
        or net.get("Health")
    ):
        raise ValueError("Tailscale identity or health not verified")
    return str(user), me["ID"]


def address(node):
    for s in node["TailscaleIPs"]:
        if ipaddress.ip_address(s) in ipaddress.ip_network("100.64.0.0/10"):
            return s
    raise ValueError("No Tailscale IPv4 address")


class Freshness:
    """Wait for a control-plane response after startup. Cached peer reachability is insufficient."""

    def __init__(self):
        self.previous = self.last = None

    def verify(self, metrics, timestamp):
        data = {k: int(v) for k, v in re.findall(r"^(controlclient_map_\w+) (\d+)$", metrics, re.M)}
        count = data.get("controlclient_map_response_message")
        if count is None or data.get("controlclient_map_requests_active") != 1:
            self.previous = self.last = None
            return False
        if self.previous is not None:
            if count > self.previous:
                self.last = timestamp
            elif count < self.previous:
                self.last = None
        self.previous = count
        return self.last is not None and timestamp - self.last < FRESH


def peers(net, cfg):
    owner, node = verified(net)
    if owner != cfg["owner"] or node != cfg["node"]:
        raise ValueError("Tailscale identity changed. Set up again.")
    allowed = {}
    for p in net.get("Peer", {}).values():
        if (
            str(p.get("UserID")) == owner
            and p.get("Online")
            and not p.get("Expired")
            and not p.get("Tags")
            and not p.get("ShareeNode")
            and NODE.fullmatch(p["ID"])
            and p["ID"] not in cfg["revoked"]
            and (not cfg.get("only") or p["ID"] in cfg["only"])
        ):
            allowed[p["ID"]] = address(p)
    return address(net["Self"]), allowed


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def element(parent, name, value):
    child = parent.find(name)
    if child is None:
        child = XML.SubElement(parent, name)
    child.text = str(value)


class Profile:
    def __init__(self, engine):
        self.local = engine.local
        self.path = engine.local / "syncthing"
        self.path.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.exe = binary("syncthing")
        self.config = self.path / "config.xml"
        self.proc = None
        if not self.config.exists():
            subprocess.run(
                [self.exe, "generate", "--home=" + str(self.path)],
                capture_output=True,
                timeout=30,
                check=True,
            )
        cert = self.path / "cert.pem"
        if not cert.is_file():
            raise ValueError("Missing profile identity")
        self.id = subprocess.run(
            [self.exe, "device-id", "--home=" + str(self.path)],
            timeout=10,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        if not STID.fullmatch(self.id):
            raise ValueError("Invalid Syncthing identity")
        self.port = free_port()
        self.os = engine.os

    def configure(self, remotes):
        root = XML.parse(self.config).getroot()
        for e in list(root):
            if e.tag in ("folder", "device"):
                root.remove(e)
        gui = root.find("gui")
        gui.set("enabled", "false")
        element(gui, "address", "127.0.0.1:0")
        options = root.find("options")
        for tag in ("listenAddress", "globalAnnounceServer", "stunServer"):
            for x in options.findall(tag):
                options.remove(x)
        for name in (
            "globalAnnounceEnabled",
            "localAnnounceEnabled",
            "relaysEnabled",
            "natEnabled",
            "startBrowser",
            "announceLANAddresses",
            "crashReportingEnabled",
        ):
            element(options, name, "false")
        for key, value in {
            "autoUpgradeIntervalH": 0,
            "urAccepted": -1,
            "stunKeepaliveStartS": 0,
            "reconnectionIntervalS": 5,
            "listenAddress": f"tcp://127.0.0.1:{self.port}",
        }.items():
            element(options, key, value)
        outgoing = {}
        for remote, port in remotes:
            device = copy.deepcopy(root.find("defaults/device"))
            device.set("id", remote.st)
            device.set("introducer", "false")
            for addr in device.findall("address"):
                device.remove(addr)
            element(device, "address", f"tcp://127.0.0.1:{port}")
            root.append(device)
            for label in {"Shared", remote.os}:
                outgoing.setdefault(label, []).append(remote.st)
            for label in {"Shared", self.os}:
                self.folder(root, remote.st, label, "receiveonly", [remote.st])
        for label, partners in outgoing.items():
            self.folder(root, self.id, label, "sendonly", partners)
        atomic(self.config, XML.tostring(root))

    def folder(self, root, sender, label, mode, partners):
        name = "richy-" + sender.replace("-", "").lower()[:32] + "-" + label.lower()
        dest = (
            self.local
            / ("send" if mode == "sendonly" else "receive")
            / (label if mode == "sendonly" else name)
        )
        (dest / ".stfolder").mkdir(parents=True, exist_ok=True)
        folder = copy.deepcopy(root.find("defaults/folder"))
        folder.attrib.update(
            id=name,
            label=name,
            path=str(dest),
            type=mode,
            rescanIntervalS="10",
            fsWatcherEnabled="true",
            fsWatcherDelayS="1",
            ignorePerms="true",
        )
        for child in folder.findall("device"):
            folder.remove(child)
        for st in [self.id, *partners]:
            XML.SubElement(folder, "device", id=st)
        root.append(folder)

    def start(self, remotes):
        self.stop()
        self.configure(remotes)
        if not remotes:
            return
        # Richy supervises the child directly. A separate monitor can orphan the
        # process holding the profile database when Windows closes the gate.
        env = {k: v for k, v in os.environ.items() if not k.startswith("ST")}
        env["STMONITORED"] = "true"
        self.proc = subprocess.Popen(
            [
                self.exe,
                "serve",
                "--home=" + str(self.path),
                "--no-restart",
                "--no-port-probing",
                "--no-browser",
                "--no-upgrade",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
        )

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=6)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        self.proc = None


@dataclass(frozen=True)
class Hello:
    node: str
    st: str
    os: str

    def encode(self, action):
        return wire({"v": 1, "action": action, "node": self.node, "st": self.st, "os": self.os}) + b"\n"

    @classmethod
    def decode(cls, raw, expected):
        if len(raw) > 512:
            raise ValueError("Invalid hello")
        packet = json.loads(raw)
        if (
            packet["v"] != 1
            or packet["node"] != expected
            or not STID.fullmatch(packet["st"])
            or packet["os"] not in ("Windows", "Linux")
            or packet["action"] not in ("pair", "sync")
        ):
            raise ValueError("Unverified endpoint")
        return cls(expected, packet["st"], packet["os"]), packet["action"]


async def pipe(source, dest):
    try:
        while chunk := await source.read(65536):
            dest.write(chunk)
            await dest.drain()
    except (OSError, RuntimeError):
        pass
    finally:
        dest.close()


class Gate:
    """Only this process can forward an isolated instance's loopback traffic."""

    def __init__(self, profile, node):
        self.profile = profile
        self.me = Hello(node, profile.id, profile.os)
        self.allowed = {}
        self.paired = {}
        self.servers = {}
        self.writers = set()
        self.listener = None
        self.valid_until = 0
        self.deadline = {}
        self.changed = False
        self.ip = None
        self.expiry = None
        self.identities = {}

    def current(self, node):
        return time.monotonic() < self.valid_until and node in self.allowed

    def close(self):
        if self.expiry:
            self.expiry.cancel()
            self.expiry = None
        self.valid_until = 0
        for server in self.servers.values():
            server.close()
        self.servers.clear()
        if self.listener:
            self.listener.close()
            self.listener = None
        for writer in list(self.writers):
            writer.close()
        self.paired.clear()
        self.changed = False
        self.allowed.clear()
        self.profile.stop()

    async def listen(self, ip, allowed, until):
        if self.ip != ip or self.allowed != allowed:
            self.close()
            self.ip = ip
            self.allowed = allowed
        self.valid_until = until
        if self.expiry:
            self.expiry.cancel()
        self.expiry = asyncio.get_running_loop().call_later(max(0, until - time.monotonic()), self.close)
        if not self.listener:
            try:
                self.listener = await asyncio.start_server(self.incoming, ip, PORT, limit=1024)
            except OSError:
                # Userspace Tailscale has no local interface. Dial using tailscale nc.
                self.listener = False

    async def connection(self, node):
        if not self.current(node):
            raise ValueError("Expired identity")
        host = self.allowed[node]
        if self.listener:
            return (
                *await asyncio.wait_for(asyncio.open_connection(host, PORT, local_addr=(self.ip, 0)), 4),
                None,
            )
        proc = await asyncio.create_subprocess_exec(
            binary("tailscale"),
            "nc",
            host,
            str(PORT),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        return proc.stdout, proc.stdin, proc

    def remember(self, remote):
        if not self.current(remote.node) or remote.st == self.me.st:
            raise ValueError("Stale peer")
        if remote.node in self.paired and self.paired[remote.node] != remote:
            raise ValueError("Changed profile")
        identity = [remote.st, remote.os]
        if self.identities.get(remote.node, identity) != identity or any(
            peer != remote.node and data[0] == remote.st for peer, data in self.identities.items()
        ):
            raise ValueError("Changed identity. Unlink and re-enroll this device.")
        self.identities[remote.node] = identity
        if remote.node not in self.paired:
            self.paired[remote.node] = remote
            self.changed = True
        self.deadline[remote.node] = time.monotonic() + 45

    async def accept(self, reader, writer, node):
        raw = await asyncio.wait_for(reader.readline(), 5)
        remote, action = Hello.decode(raw, node)
        self.remember(remote)
        return action

    async def bridge(self, left, right, r2, w2):
        self.writers.update((right, w2))
        try:
            await asyncio.gather(pipe(left, w2), pipe(r2, right))
        finally:
            self.writers.discard(right)
            self.writers.discard(w2)
            right.close()
            w2.close()

    async def incoming(self, reader, writer):
        try:
            addr = writer.get_extra_info("peername")[0]
            node = next((k for k, v in self.allowed.items() if v == addr), None)
            if not self.current(node):
                return
            action = await self.accept(reader, writer, node)
            if action == "pair":
                writer.write(self.me.encode("pair"))
                await writer.drain()
            else:
                r2, w2 = await asyncio.open_connection("127.0.0.1", self.profile.port)
                if self.current(node):
                    await self.bridge(reader, writer, r2, w2)
                else:
                    w2.close()
        except (OSError, ValueError, KeyError, TypeError, asyncio.TimeoutError):
            pass
        finally:
            writer.close()

    async def dial(self, node, local=None):
        proc = writer = None
        try:
            reader, writer, proc = await self.connection(node)
            if not self.current(node):
                return
            writer.write(self.me.encode("sync" if local else "pair"))
            await writer.drain()
            if local:
                await self.bridge(*local, reader, writer)
            else:
                await self.accept(reader, writer, node)
        except (OSError, ValueError, TypeError, KeyError, asyncio.TimeoutError):
            pass
        finally:
            if writer:
                writer.close()
            if local:
                local[1].close()
            if proc and proc.returncode is None:
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass
                await proc.wait()

    async def update(self):
        if any(self.deadline[n] < time.monotonic() for n in self.paired):
            self.close()
            return
        if self.profile.proc and self.profile.proc.poll() is not None:
            raise ValueError("Syncthing exited")
        if not self.changed or time.monotonic() >= self.valid_until:
            return
        remotes = []
        for n, peer in list(self.paired.items()):
            if n not in self.servers:
                self.servers[n] = await asyncio.start_server(
                    lambda r, w, node=n: self.dial(node, (r, w)), "127.0.0.1", 0
                )
            remotes.append((peer, self.servers[n].sockets[0].getsockname()[1]))
        self.changed = False
        self.profile.start(remotes)


def inspect_identity():
    metrics = ts("debug", "metrics")
    return metrics, status()


async def serve(engine):
    profile = Profile(engine)
    fresh = Freshness()
    gate = None
    check = scan = announce = 0
    report = engine.local / "service.json"
    jobs = set()
    mode = "Starting"
    try:
        while True:
            cfg = read(engine.config, {})
            if not cfg.get("enabled"):
                break
            tick = time.monotonic()
            if gate and (
                tick >= gate.valid_until
                or cfg.get("paused")
                or any(n in cfg["revoked"] for n in gate.allowed)
            ):
                gate.close()
                gate = None
                mode = "Waiting for verification"
            if cfg.get("paused"):
                mode = "Paused"
                fresh = Freshness()
            elif tick >= check:
                check = tick + 4
                try:
                    metrics, net = await asyncio.to_thread(inspect_identity)
                    ip, allowed = peers(net, cfg)
                    if not fresh.verify(metrics, tick):
                        raise ValueError("Waiting for a fresh control response")
                    if gate is None:
                        gate = Gate(profile, cfg["node"])
                        gate.identities = cfg.get("identities", {}).copy()
                    await gate.listen(ip, allowed, fresh.last + FRESH)
                    if tick >= announce:
                        announce = tick + 12
                        for n in allowed:
                            job = asyncio.create_task(gate.dial(n))
                            jobs.add(job)
                            job.add_done_callback(jobs.discard)
                    await gate.update()
                    mode = "Connected" if gate.paired else "Waiting for paired Richy devices"
                except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                    if (
                        not isinstance(exc, ValueError)
                        or str(exc) != "Waiting for a fresh control response"
                    ):
                        fresh = Freshness()
                    if gate:
                        gate.close()
                        gate = None
                    mode = str(exc)[:120] if isinstance(exc, ValueError) else "Cannot verify Tailscale"
            if tick >= scan and not cfg.get("paused"):
                scan = tick + 5
                try:
                    await asyncio.to_thread(sync_local, engine, gate.identities.copy() if gate else {})
                except (OSError, ValueError, TypeError):
                    mode = "Local check pending"
            atomic(report, wire(dict(at=time.time(), status=mode, peers=list(gate.paired) if gate else [])))
            await asyncio.sleep(1)
    finally:
        if gate:
            gate.close()
        for task in jobs:
            task.cancel()
        profile.stop()
        atomic(report, wire(dict(status="Stopped", at=time.time(), peers=[])))


def sync_local(engine, identities=None):
    with engine.lock():
        if identities:
            for node, identity in identities.items():
                if node not in engine.cfg["revoked"]:
                    engine.cfg.setdefault("identities", {}).setdefault(node, identity)
        engine.reconcile()


def run(engine):
    with lock(engine.local / "service.lock", blocking=False):
        asyncio.run(serve(engine))
