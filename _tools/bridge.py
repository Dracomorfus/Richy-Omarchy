"""Richy stdio tools. Only a fresh, offline copy can execute project code."""
import argparse
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import urllib.request
import zipfile
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
MAX_SOURCE = 32 * 1024 * 1024
SKIP = {"node_modules", "venv", "build", "dist", "__pycache__", "memory", "03_handoff", "vault", "private"}
SOURCE = {".py", ".js", ".mjs", ".cjs", ".ts", ".txt", ".md", ".json", ".toml", ".ini", ".sh",
          ".yaml", ".yml", ".html", ".css", ".csv", ".xml", ".rst", ".ps1"}
PRIVATE = re.compile(r"secret|credential|password|token|private|^auth\.|^machine\.|^settings\.|^config\.json$", re.I)


def review(argv):
    """Decisions apply only to offline snapshots. Never authorize a host process."""
    if (not isinstance(argv, list) or not 1 <= len(argv) <= 48 or
            any(not isinstance(s, str) or not re.fullmatch(r"[a-zA-Z0-9_./*:=+-]{1,180}", s)
                or s.startswith("/") or ".." in s for s in argv)):
        return "deny"
    for prefix in (["python3", "-m", "unittest"], ["python3", "-m", "pytest"],
                   ["python3", "-m", "compileall"], ["node", "--test"], ["sh", "-n"]):
        if argv[:len(prefix)] == prefix:
            return "allow"
    return "deny"


def snapshot(root):
    """Copy ordinary source files only. Never mount a live worktree into the child."""
    root = root.resolve(strict=True)
    buf = io.BytesIO()
    total = count = 0
    with zipfile.ZipFile(buf, "w") as archive:
        for folder, dirs, files in os.walk(root):
            def eligible(name):
                p = Path(folder) / name
                return (not name.startswith(".") and name.lower() not in SKIP and not PRIVATE.search(name)
                        and not p.is_symlink() and not getattr(p, "is_junction", lambda: False)())
            dirs[:] = [d for d in dirs if eligible(d)]
            for name in files:
                p = Path(folder) / name
                if not eligible(name) or (p.suffix.lower() not in SOURCE and name != "richy"):
                    continue
                st = p.lstat()
                if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > 2**21:
                    continue
                count += 1
                total += st.st_size
                if total > MAX_SOURCE or count > 5000:
                    raise ValueError("Test snapshot too large.")
                with p.open("rb") as f:
                    if not os.path.samestat(st, os.fstat(f.fileno())) or p.resolve() != p:
                        raise ValueError("Source changed during snapshot.")
                    data = f.read(st.st_size + 1)
                if len(data) != st.st_size:
                    raise ValueError("Source changed during snapshot.")
                archive.writestr(p.relative_to(root).as_posix(), data)
    return buf.getvalue()


# This interpreter and the test process run INSIDE the new namespaces.
BOOT = r"""
import io, os, resource, subprocess, sys, zipfile, tempfile
for key, limit in [(resource.RLIMIT_CPU,45),(resource.RLIMIT_FSIZE,8388608),
                   (resource.RLIMIT_NOFILE,256),(resource.RLIMIT_NPROC,128),
                   (resource.RLIMIT_AS,2147483648),(resource.RLIMIT_CORE,0)]:
    resource.setrlimit(key, (limit, limit))
zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())).extractall('/work')
with tempfile.TemporaryFile() as out:
    status = subprocess.call(sys.argv[1:], stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
    out.seek(0)
    sys.stdout.buffer.write(out.read(32768))
    sys.exit(status if 0 <= status < 126 else 125)
"""


def backend():
    if sys.platform.startswith("linux") and Path("/usr/bin/bwrap").is_file():
        return ["/usr/bin/bwrap"]
    if os.name == "nt":
        wsl = Path(os.environ["SystemRoot"]) / "System32/wsl.exe"
        if wsl.is_file():
            return [str(wsl), "--exec", "/usr/bin/bwrap"]
    return None


def run(root, argv):
    if review(argv) != "allow":
        raise ValueError("Only offline test commands are eligible.")
    command = backend()
    if not command:
        raise ValueError("No sandbox. Install Bubblewrap and Python 3 on Linux or in WSL 2.")
    # Explicit user namespace is required by --disable-userns. No host home, network or repository mounts.
    command += ["--unshare-user", "--unshare-all", "--disable-userns", "--die-with-parent", "--new-session",
                "--cap-drop", "ALL", "--clearenv", "--ro-bind", "/usr/bin", "/usr/bin",
                "--ro-bind", "/usr/lib", "/usr/lib", "--ro-bind-try", "/usr/lib64", "/usr/lib64",
                "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
                "--proc", "/proc", "--dev", "/dev", "--size", "134217728", "--tmpfs", "/tmp",
                "--size", "134217728", "--tmpfs", "/work", "--chdir", "/work",
                "--setenv", "HOME", "/tmp", "--setenv", "PATH", "/usr/bin", "--setenv", "LANG", "C.UTF-8",
                "/usr/bin/python3", "-I", "-c", BOOT, *argv]
    try:
        proc = subprocess.run(command, input=snapshot(root), cwd=ROOT, capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("Sandbox unavailable or timed out. No host retry.") from exc
    if proc.stderr or proc.returncode and not proc.stdout:
        raise ValueError("Sandbox or test runtime failed. Run bridge check and verify the guest prerequisites.")
    return {"exit": proc.returncode, "output": proc.stdout[:32768].decode("utf-8", "replace")}


TEST = {"type": "array", "items": {"type": "string"}, "maxItems": 48}
SPECS = {
    "sandbox_run": ("Run tests on an offline source copy. Use python3 -m unittest discover -s tests, "
                    "python3 -m pytest, python3 -m compileall, node --test or sh -n. Check exit and test count.",
                    "argv", TEST),
    "github_issue": ("Read a GitHub issue summary from the configured repository.", "number",
                     {"type": "integer", "minimum": 1}),
    "linear_issue": ("Read an issue summary for the configured Linear team.", "id", {"type": "string"}),
}


def available(worker):
    names = ["sandbox_run"]
    if not worker:
        if re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_-][A-Za-z0-9_.-]*", os.getenv("RICHY_GITHUB_REPO", "")):
            names.append("github_issue")
        if os.getenv("LINEAR_API_KEY") and re.fullmatch("[A-Z][A-Z0-9]{0,15}", os.getenv("RICHY_LINEAR_TEAM", "")):
            names.append("linear_issue")
    return names


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def invoke(name, args, root, worker):
    if name not in available(worker) or not isinstance(args, dict) or set(args) != {SPECS[name][1]}:
        raise ValueError("Tool unavailable or invalid arguments.")
    if name == "sandbox_run":
        return run(root, args["argv"])
    if name == "github_issue":
        n = args["number"]
        if type(n) is not int or not 0 < n < 2**31:
            raise ValueError("Invalid issue number.")
        repo = os.environ["RICHY_GITHUB_REPO"]
        proc = subprocess.run(["gh", "api", "--hostname", "github.com", f"repos/{repo}/issues/{n}",
                               "--jq", "{number,title,state,html_url}"], cwd=ROOT, capture_output=True,
                              stdin=subprocess.DEVNULL, check=True, timeout=15)
        return json.loads(proc.stdout)
    key = args["id"]
    if not isinstance(key, str) or not re.fullmatch(os.environ["RICHY_LINEAR_TEAM"] + r"-[1-9]\d{0,8}", key):
        raise ValueError("Issue outside configured team.")
    body = {"query": "query($key:String!){issue(id:$key){identifier title url state{name}}}", "variables": {"key": key}}
    req = urllib.request.Request("https://api.linear.app/graphql", json.dumps(body).encode(),
                                 {"Authorization": os.environ["LINEAR_API_KEY"], "Content-Type": "application/json"})
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=15) as result:
        issue = json.load(result)["data"]["issue"]
    if not issue or issue["identifier"] != key:
        raise ValueError("Unexpected issue.")
    return issue


FIELDS = ("task", "goal", "done", "next", "evidence")


def chat_call(name, values, chat):
    """A launcher-bound Claude session. Callers cannot select another session ID."""
    fields = FIELDS if name == "checkpoint" else ()
    if (not isinstance(values, dict) or set(values) != set(fields)
            or not all(isinstance(v, str) and v.strip() and len(v) <= 3200 for v in values.values())):
        raise ValueError("Invalid chat arguments.")
    env = dict(os.environ)
    for key in ("CODEX_THREAD_ID", "OPENCODE_SESSION_ID", "CLAUDE_CODE_SESSION_ID"):
        env.pop(key, None)
    env["RICHY_CHAT_ID"] = chat
    entry = "richy.py" if (ROOT / "richy.py").is_file() else "richy"
    proc = subprocess.run([sys.executable, "-B", str(ROOT / entry), name,
                           *(f"--{k}={values[k]}" for k in fields)], env=env, cwd=ROOT, capture_output=True,
                          text=True, encoding="utf-8", stdin=subprocess.DEVNULL, timeout=10, check=True)
    if name == "checkpoint":
        return "Saved this chat's checkpoint."
    return json.loads(proc.stdout) if name == "resume" else proc.stdout.splitlines()


def dispatch(method, params, root, worker, chat=None):
    if method == "initialize":
        versions = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
        version = params.get("protocolVersion")
        return {"protocolVersion": version if version in versions else versions[0],
                "serverInfo": {"name": "richy", "version": "1.0"}, "capabilities": {"tools": {}}}
    if method == "ping":
        return {}
    if method == "tools/list":
        tools = []
        for name in available(worker):
            description, key, schema = SPECS[name]
            tools.append({"name": name, "description": description,
                          "inputSchema": {"type": "object", "properties": {key: schema},
                                          "required": [key], "additionalProperties": False}})
        if chat and not worker:
            for name in ("skills", "resume", "checkpoint"):
                keys = list(FIELDS) if name == "checkpoint" else []
                tools.append({"name": name, "description": "Run Richy " + name + " for this chat. Exclude secrets.",
                              "inputSchema": {"type": "object", "additionalProperties": False, "required": keys,
                                              "properties": {key: {"type": "string"} for key in keys}}})
        return {"tools": tools}
    if method == "tools/call":
        try:
            name = params.get("name")
            if chat and not worker and name in ("skills", "resume", "checkpoint"):
                value = chat_call(name, params.get("arguments", {}), chat)
            else:
                value = invoke(name, params.get("arguments"), root, worker)
            return {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}]}
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
            return {"isError": True, "content": [{"type": "text", "text": "Rejected, unavailable or failed. No host fallback."}]}
    raise KeyError(method)


def serve(root, worker, chat):
    for line in sys.stdin.buffer:
        reply = {"jsonrpc": "2.0", "id": None}
        try:
            request = json.loads(line)
            if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
                raise ValueError
            if "id" not in request:
                continue
            reply["id"] = request["id"]
            reply["result"] = dispatch(request["method"], request.get("params") or {}, root, worker, chat)
        except KeyError:
            reply["error"] = {"code": -32601, "message": "Unknown method"}
        except (AttributeError, TypeError, ValueError):
            reply["error"] = {"code": -32600, "message": "Invalid request"}
        print(json.dumps(reply), flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["serve", "status", "check", "run"])
    p.add_argument("--chat", type=UUID)
    p.add_argument("--worker", action="store_true")
    p.add_argument("--root", type=Path, default=ROOT)
    p.add_argument("argv", nargs="*")
    args, rest = p.parse_known_args()
    if args.action == "serve":
        serve(args.root, args.worker, str(args.chat) if args.chat else None)
    elif args.action == "status":
        print(json.dumps({"tools": available(args.worker), "candidate": backend(), "verified": False}))
    elif args.action == "check":
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "test_boundary.py").write_text(
                "import os,socket,unittest\nfrom pathlib import Path\nclass Boundary(unittest.TestCase):\n"
                " def test_boundary(self):\n"
                "  self.assertEqual(os.getcwd(),'/work')\n"
                "  self.assertFalse(Path('/home').exists() or Path('/mnt').exists() or Path('/work/.git').exists())\n"
                "  self.assertFalse(os.getenv('RICHY_CANARY'))\n"
                "  self.assertTrue(all(name=='lo' for i,name in socket.if_nameindex()))\n"
                "  Path('marker').write_text('ok')\n")
            os.environ["RICHY_CANARY"] = "hidden"
            result = run(root, ["python3", "-m", "unittest", "discover"])
            if result["exit"] or "Ran 1 test" not in result["output"] or (root / "marker").exists():
                raise ValueError("Isolation check failed.")
            print("Verified one offline test with private writes, no host home and no inherited canary.")
    else:
        argv = sys.argv[2:]
        result = run(args.root, argv)
        print(json.dumps(result))
        return result["exit"]


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError) as e:
        sys.exit(str(e))
