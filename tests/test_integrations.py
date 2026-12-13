"""Exercise native CLI boundaries with isolated homes and no account access."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "_tools"))
import development
import integrations
import setup as app


class Integrations(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(StringIO()))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "fresh clone"
        tools = self.root / "_tools"
        tools.mkdir(parents=True)
        for source in (ROOT / "_tools").iterdir():
            if source.is_file():
                shutil.copy2(source, tools)
        shutil.copy2(ROOT / "richy", self.root)
        self.env = {"HOME": str(self.base), "PATH": f"{self.base}:/usr/bin:/bin",
                    "CODEX_THREAD_ID": str(uuid4()), "GIT_CONFIG_NOSYSTEM": "1"}
        subprocess.run(["git", "init", "-q"], cwd=self.root, env=self.env, check=True)
        self.settings = self.root / ".git/richy-settings.json"

    def shim(self, name, body):
        p = self.base / name
        p.write_text("#!/bin/sh\nset -eu\n" + body)
        p.chmod(0o700)

    def cli(self, *args, code=0):
        p = subprocess.run(args, cwd=self.root, env=self.env, stdin=subprocess.DEVNULL,
                           text=True, capture_output=True, timeout=12)
        self.assertEqual(p.returncode, code, p.stderr + p.stdout)
        return p.stdout + p.stderr

    def test_inventory_is_local_and_connect_requires_terminal(self):
        for name in ("gh", "xdg-open", "opencode", "claude", "codex"):
            self.shim(name, 'touch "$HOME/contacted"')
        data = json.loads(self.cli("./richy", "integrations"))
        self.assertTrue(data["clients"]["claude"]["installed"])
        self.assertIn("instagram", data["browser_sign_in"])
        self.cli("./richy", "integrations", "connect", "instagram", code=2)
        self.cli("./richy", "integrations", "verify", "instagram", code=2)
        self.assertFalse((self.base / "contacted").exists())
        self.assertFalse(self.settings.exists())

    def test_native_launches_are_isolated_and_switch_clears_model(self):
        body = 'test -z "${CODEX_THREAD_ID:-}"\necho "$RICHY_CHAT_ID"\nprintf "%s\\n" "$@"'
        self.shim("claude", body)
        self.shim("opencode", 'if [ "$1" = --version ]; then echo "opencode v2.5.1"; exit; fi\n' + body)
        self.cli("./richy", "setup", "--non-interactive", "--provider", "claude", "--model", "sonnet", "--slots", "3")
        first = self.cli("./_tools/agent").splitlines()
        self.assertEqual(first[1:7], ["--session-id", first[0], "--model", "sonnet", "--permission-mode", "default"])
        self.assertNotEqual(UUID(first[0]), UUID(self.env["CODEX_THREAD_ID"]))
        self.assertNotEqual(first[0], self.cli("./_tools/agent").splitlines()[0])
        self.cli("./richy", "integrations", "use", "opencode")
        self.assertNotIn("--model", self.cli("./_tools/agent"))
        for name, model in (("opencode", "google/gemini-demo"), ("grok", "xai/grok-test")):
            self.cli("./richy", "integrations", "use", name, model)
            self.cli("./richy", "setup", "--non-interactive", "--langfuse", "off")
            args = self.cli("./_tools/agent").splitlines()
            self.assertEqual(args[1:6], ["mini", "--standalone", "--model", model, "--prompt"])
            self.assertIn("./richy resume", args[-1])
        self.assertEqual(json.loads(self.settings.read_text())["slots"], 3)

    def test_invalid_model_or_old_client_fails_closed(self):
        self.shim("opencode", 'echo 1.19.6')
        self.cli("./richy", "integrations", "use", "opencode", "example/model")
        before = self.settings.read_bytes()
        self.assertIn("OpenCode 2.5", self.cli("./_tools/agent", code=1))
        for provider, model in (("opencode", "missing-prefix"), ("grok", "other/grok-test"),
                                ("grok", "default"), ("claude", "one two"), ("other", "model")):
            self.cli("./richy", "setup", "--non-interactive", "--provider", provider, "--model", model,
                     code=2 if provider == "other" or " " in model else 1)
        self.assertEqual(before, self.settings.read_bytes())

    def test_verify_hides_account_output_and_checks_catalog(self):
        self.shim("gh", """echo '{"id": 42, "login": "private-example"}'""")
        self.shim("claude", """test "$*" = 'auth status'; echo private-example""")
        for name in ("github", "claude"):
            self.assertNotIn("private-example", self.cli("./richy", "integrations", "verify", name))
        self.shim("opencode", """case "$*" in
          --version) echo 'opencode v2.5.1';;
          'models --standalone') echo xai/grok-demo;;
          'auth list --format json --standalone') cat "$HOME/auth";;
          *) exit 1;;
        esac""")
        self.cli("./richy", "integrations", "use", "grok", "xai/grok-wrong")
        self.cli("./richy", "integrations", "verify", "grok", code=1)
        self.cli("./richy", "integrations", "use", "grok", "xai/grok-demo")
        (self.base / "auth").write_text('[{"id":"other","connections":[{}]}]')
        self.cli("./richy", "integrations", "verify", "grok", code=2)
        (self.base / "auth").write_text('[{"id":"xai","connections":[{"type":"env"}]}]')
        self.assertIn("catalog", self.cli("./richy", "integrations", "verify", "grok"))

    def test_connect_langfuse_requires_verification_before_opt_in(self):
        settings = dict(tracker="none", langfuse=False, provider="claude", model="sonnet")
        with patch.object(app, "ROOT", self.root), patch.object(app, "ensure_langfuse"), \
                patch.object(app, "verified_langfuse", return_value=False) as verify, patch.object(app, "yes", return_value=True):
            with self.assertRaises(ValueError):
                integrations.connect(app, "langfuse", settings)
            self.assertFalse(self.settings.exists())
            verify.return_value = True
            integrations.connect(app, "langfuse", settings)
            self.assertEqual(json.loads(self.settings.read_text()), dict(settings, langfuse=True))

    def test_browser_and_login_routes(self):
        with patch.object(integrations.subprocess, "run") as run:
            integrations.connect(app, "instagram", {})
            run.assert_called_once_with(["xdg-open", "https://www.instagram.com/accounts/login/"], check=True)
        with patch.object(integrations.harness, "require_opencode"):
            self.assertEqual(integrations.login("grok"), ["opencode", "auth", "login", "--standalone", "xai"])
        self.assertEqual(integrations.login("claude"), ["claude", "auth", "login"])

    def test_dev_check_and_install_recheck_do_not_save(self):
        self.shim("npm", 'echo "$*" >> "$HOME/installed"')
        self.shim("omarchy", "exit 0")
        self.shim("uv", "exit 0")
        report = json.loads(self.cli("./richy", "setup", "--dev", "--check", "--provider", "grok", code=1))
        self.assertEqual(report["client"], "opencode")
        self.assertIn("phone", report["libraries"])
        self.assertFalse((self.base / "installed").exists())
        self.cli("./richy", "setup", "--non-interactive", "--dev", "--tracker", "none", code=2)
        self.assertIn("Still missing", self.cli("./richy", "setup", "--non-interactive", "--dev", code=1))
        self.assertEqual((self.base / "installed").read_text().count("ci --ignore-scripts"), 2)
        self.assertFalse(self.settings.exists())

    def test_dev_installs_only_missing_and_is_idempotent(self):
        ready = {"ready": True}
        before = {"ready": False, "manual": [], "packages": ["claude-code"], "libraries": [app.SDK]}
        with patch.object(development, "plan", side_effect=[before, ready, ready]), \
                patch.object(development.subprocess, "run") as run, patch.object(app, "ensure_sdk") as sdk:
            for _ in range(2):
                self.assertTrue(development.install(app, "claude", review=False))
            run.assert_called_once_with(["omarchy", "pkg", "add", "claude-code"], check=True)
            sdk.assert_called_once()

    def test_native_session_ids_prevent_cross_chat_recovery(self):
        self.env.pop("CODEX_THREAD_ID")
        self.env["RICHY_CHAT_ID"] = str(uuid4())
        for key, value in (("OPENCODE_SESSION_ID", "ses_example"), ("CLAUDE_CODE_SESSION_ID", str(uuid4()))):
            self.env[key] = value
            self.assertEqual(json.loads(self.cli("./richy", "resume"))["status"], "unbound")
            self.cli("./richy", "checkpoint", "--goal", "one", "--done", "two", "--next", "three",
                     "--evidence", "fixture", "--task", "example")
            self.env["RICHY_CHAT_ID"] = str(uuid4())
            self.assertEqual(json.loads(self.cli("./richy", "resume"))["task"], "example")
            self.env.pop(key)
            self.assertEqual(json.loads(self.cli("./richy", "resume"))["status"], "unbound")
