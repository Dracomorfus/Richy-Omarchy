"""Use a fresh clone, private home and simulated external programs for setup."""
import json
import os
import pty
import select
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "_tools"))
from _tools import setup as onboarding


class Setup(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.repo = self.home / "Richy workspace"
        self.repo.mkdir()
        self.tools = self.repo / "_tools"
        self.tools.mkdir()
        self.settings = self.repo / ".git/richy-settings.json"
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.env = {"HOME": str(self.home), "PATH": f"{self.bin}:/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1"}
        self.shim("codex")
        shutil.copy2(ROOT / "richy", self.repo)
        for path in (ROOT / "_tools").iterdir():
            if path.is_file():
                shutil.copy2(path, self.tools)
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", "git@github.com:demo/Richy.git")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True, capture_output=True)

    def cli(self, *args, ok=True):
        p = subprocess.run(["./richy", "setup", *args], cwd=self.repo, env=self.env,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=10, check=False)
        self.assertEqual(p.returncode == 0, ok, p.stderr + p.stdout)
        return p.stdout if ok else p.stderr + p.stdout

    def shim(self, name, body="exit 0"):
        file = self.bin / name
        file.write_text("#!/bin/sh\n" + body + "\n")
        file.chmod(0o700)

    def test_default_and_check_stay_local(self):
        self.shim("gh", 'touch "$HOME/gh-called"')
        result = json.loads(self.cli("--check"))
        self.assertEqual(result["tracker"], "none")
        self.assertFalse(result["langfuse"])
        self.assertFalse(self.settings.exists())
        self.cli("--non-interactive")
        self.assertEqual(self.settings.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(self.cli("--verify"))["verified"], {})
        self.assertFalse((self.home / "gh-called").exists())
        self.assertEqual(self.cli("--first-run"), "")

    def test_first_run_prompts_once_and_reuses_github_choice(self):
        """Keep the historical comparison ID; first run now saves core-only settings."""
        self.shim("codex")
        with patch.object(onboarding, "ROOT", self.repo), \
                patch.object(onboarding.integrations, "offer_provider"), \
                patch.object(onboarding.development, "install") as install_extras, \
                patch.object(sys, "stdin"), patch.object(sys, "stdout"), \
                patch.dict("os.environ", self.env, clear=True), \
                patch.object(sys, "argv", ["setup", "--first-run"]), \
                patch.object(onboarding.os, "umask"), \
                patch("builtins.input", side_effect=["", ""]) as ask:
            self.assertEqual(onboarding.main(), 0)
            saved = json.loads(self.settings.read_text())
            self.assertEqual(saved, {"tracker": "none", "langfuse": False})
            install_extras.assert_not_called()
            self.assertEqual(ask.call_count, 2)
            self.assertIn("Provider", ask.call_args_list[0].args[0])
            self.assertIn("Model ID", ask.call_args_list[1].args[0])
            with patch.object(sys, "argv", ["setup", "--first-run"]):
                self.assertEqual(onboarding.main(), 0)
                self.assertEqual(ask.call_count, 2)

    def test_core_setup_stops_with_manual_steps_when_omarchy_is_unavailable(self):
        with patch.object(onboarding, "ROOT", self.repo), \
                patch.object(onboarding.development.shutil, "which", return_value=None), \
                patch.object(sys, "stdin"), patch.object(sys, "stdout"), \
                patch.dict("os.environ", self.env, clear=True), \
                patch.object(sys, "argv", ["setup", "--first-run"]), \
                patch.object(onboarding.os, "umask"), \
                patch("builtins.input", return_value=""), \
                patch("builtins.print") as output:
            self.assertEqual(onboarding.main(), 1)
        self.assertFalse(self.settings.exists())
        text = "\n".join(str(call.args[0]) for call in output.call_args_list)
        self.assertIn("nothing was installed", text)
        self.assertIn("openai-codex", text)

    def test_setup_check_fails_for_missing_core_client_but_config_only_does_not(self):
        self.shim("git", 'exec /usr/bin/git "$@"')
        (self.bin / "codex").unlink()
        self.env["PATH"] = str(self.bin)
        # Older updaters check a fresh candidate without --config-only.
        self.assertFalse(json.loads(self.cli("--check"))["core"]["ready"])
        self.settings.write_text('{"tracker":"none","langfuse":false}')
        report = self.cli("--check", ok=False)
        self.assertIn("Core chat is not ready", report)
        config_report = json.loads(self.cli("--check", "--config-only"))
        self.assertFalse(config_report["core"]["ready"])
        self.assertEqual(config_report["problems"], [])

    def test_core_setup_installs_only_the_selected_client_after_review(self):
        (self.bin / "codex").unlink()
        self.shim("omarchy", """echo "$*" >> "$HOME/commands"
case "$*" in
  "pkg add openai-codex")
    printf '#!/bin/sh\\nexit 0\\n' > "$HOME/bin/codex"
    chmod 700 "$HOME/bin/codex" ;;
esac""")
        with patch.object(onboarding, "ROOT", self.repo), \
                patch.object(onboarding.integrations, "offer_provider"), \
                patch.object(sys, "stdin"), patch.object(sys, "stdout"), \
                patch.dict("os.environ", self.env, clear=True), \
                patch.object(sys, "argv", ["setup", "--first-run"]), \
                patch.object(onboarding.os, "umask"), \
                patch("builtins.input", side_effect=["", "install", ""]), \
                patch("builtins.print") as output:
            self.assertEqual(onboarding.main(), 0)
        self.assertIn("pkg add openai-codex", (self.home / "commands").read_text())
        self.assertEqual(json.loads(self.settings.read_text()), {"tracker": "none", "langfuse": False})
        text = "\n".join(str(call.args[0]) for call in output.call_args_list)
        self.assertIn("Missing: openai-codex", text)
        self.assertIn("Install action: omarchy pkg add openai-codex", text)
        self.assertIn("Nothing is installed until you confirm", text)

    def test_setup_cli_shows_core_inventory_before_installing(self):
        (self.bin / "codex").unlink()
        self.shim("omarchy", """if test "$*" = "pkg add openai-codex"; then
  printf '#!/bin/sh\\nexit 0\\n' > "$HOME/bin/codex"
  chmod 700 "$HOME/bin/codex"
fi""")
        pid, terminal = pty.fork()
        if pid == 0:
            os.chdir(self.repo)
            os.execve(self.repo / "richy", [str(self.repo / "richy"), "setup", "--first-run"], self.env)
        os.write(terminal, b"codex\ninstall\n\n")
        chunks = []
        while True:
            ready, _, _ = select.select([terminal], [], [], 10)
            if not ready:
                os.kill(pid, 9)
                self.fail("first-run setup did not finish")
            try:
                data = os.read(terminal, 4096)
            except OSError:
                break
            if not data:
                break
            chunks.append(data)
        _, status = os.waitpid(pid, 0)
        os.close(terminal)
        output = b"".join(chunks).decode(errors="replace")
        self.assertEqual(os.waitstatus_to_exitcode(status), 0, output)
        self.assertIn("Missing: openai-codex", output)
        self.assertIn("Install action: omarchy pkg add openai-codex", output)
        self.assertIn("Nothing is installed until you confirm", output)
        self.assertEqual(json.loads(self.settings.read_text()), {"tracker": "none", "langfuse": False})

    def test_agent_stops_if_first_run_core_setup_fails(self):
        agent = self.repo / "_tools/agent"
        shutil.copy2(ROOT / "_tools/agent", agent)
        harness = self.repo / "_tools/harness.py"
        harness.write_text("from pathlib import Path\nPath.home().joinpath('harness-started').touch()\n")
        command = self.repo / "richy"
        command.write_text("""#!/bin/sh
case "$*" in
  "update activate") exit 0 ;;
  "setup --first-run") exit 1 ;;
esac
touch "$HOME/unexpected-richy-command"
exit 0
""")
        command.chmod(0o700)
        self.env.update(GIT_AUTHOR_NAME="Tester", GIT_AUTHOR_EMAIL="test@example.invalid",
                        GIT_COMMITTER_NAME="Tester", GIT_COMMITTER_EMAIL="test@example.invalid")
        self.git("add", ".")
        self.git("commit", "-qm", "agent fixture")

        pid, terminal = pty.fork()
        if pid == 0:
            os.chdir(self.repo)
            os.execve(agent, [str(agent)], self.env)
        _, status = os.waitpid(pid, 0)
        os.close(terminal)
        self.assertEqual(os.waitstatus_to_exitcode(status), 1)
        self.assertFalse((self.home / "harness-started").exists())

    def test_github_setup_is_repeatable_and_pins_origin(self):
        self.shim("gh", """case "$*" in
          *"GET repos/demo/Richy") echo '{"full_name":"demo/Richy","archived":false,"has_issues":true}' ;;
          *"GET user") echo '{"id":24}' ;;
          *) exit 1 ;;
        esac""")
        self.cli("--non-interactive", "--tracker", "github")
        first = self.settings.read_bytes()
        self.cli("--non-interactive", "--langfuse", "off")
        self.assertEqual(self.settings.read_bytes(), first)
        self.assertEqual(json.loads(self.cli("--verify"))["verified"], {"github": True})
        self.git("remote", "set-url", "origin", "https://github.com/different/project")
        self.assertIn("Origin changed", self.cli("--check", ok=False))
        self.assertIn("origin changed", self.cli("--non-interactive", ok=False))
        self.assertEqual(self.settings.read_bytes(), first)
        self.cli("--non-interactive", "--tracker", "none")
        self.assertNotIn("repository", json.loads(self.settings.read_text()))

    def test_distribution_is_for_installation_only(self):
        self.shim("gh", 'touch "$HOME/gh-called"')
        for remote in ("https://github.com/Dracomorfus/Richy-Omarchy.git",
                       "git@github.com:dracomorfus/richy-omarchy",
                       "ssh://git@github.com/Dracomorfus/Richy-Omarchy.git/"):
            self.git("remote", "set-url", "origin", remote)
            self.cli("--non-interactive", "--tracker", "none")
            before = self.settings.read_bytes()
            error = self.cli("--non-interactive", "--tracker", "github", ok=False)
            self.assertIn("your own", error)
            self.assertFalse((self.home / "gh-called").exists())
            self.assertEqual(self.settings.read_bytes(), before)
        self.git("remote", "set-url", "origin", "https://github.com/demo/Richy-Omarchy.git")
        self.cli("--non-interactive", "--tracker", "github")
        self.assertEqual(json.loads(self.settings.read_text())["repository"], "demo/Richy-Omarchy")

    def test_public_wizard_can_fall_back_to_local(self):
        self.git("remote", "set-url", "origin", "https://github.com/Dracomorfus/Richy-Omarchy.git")
        self.shim("codex")
        with patch.object(onboarding, "ROOT", self.repo), patch.object(onboarding, "offer_login") as login, \
                patch.object(sys, "stdin"), patch.object(sys, "stdout"), \
                patch.dict("os.environ", self.env, clear=True), \
                patch.object(sys, "argv", ["setup", "--tracker", "github"]), \
                patch.object(onboarding.os, "umask"), patch.object(onboarding, "doctor", return_value=0), \
                patch("builtins.input", side_effect=["", "", "", "n", "n", "n", "n", "n", "n"]):
            self.assertEqual(onboarding.main(), 0)
            self.assertEqual(json.loads(self.settings.read_text()), {"tracker": "none", "langfuse": False})
            self.assertEqual([call.args[0] for call in login.call_args_list], ["codex"])

    def test_doctor_reports_missing_search_tool(self):
        with patch.object(onboarding.shutil, "which", side_effect=lambda cmd: None if cmd == "fd" else cmd), \
                patch("builtins.print") as output:
            self.assertEqual(onboarding.doctor({"tracker": "none", "langfuse": False}, False), 0)
            report = json.loads(output.call_args.args[0])
            self.assertTrue(report["core"]["ready"])
            self.assertFalse(report["development"]["ready"])
            self.assertIn("fd", report["development"]["packages"])

    def test_rejects_untrusted_origin_without_printing_it(self):
        self.shim("gh")
        for remote in ("https://private-value@github.com/demo/Richy", "https://github.com.fake/demo/Richy",
                       "ssh://git@github.com/demo/..", "https://github.com/a/b/c"):
            self.git("remote", "set-url", "origin", remote)
            failure = self.cli("--non-interactive", "--tracker", "github", ok=False)
            self.assertNotIn("private-value", failure)
            self.assertFalse(self.settings.exists())

    def test_failed_sign_in_is_not_a_success(self):
        self.shim("gh", 'echo "private diagnostic" >&2; exit 1')
        self.cli("--non-interactive", "--tracker", "github")
        error = self.cli("--verify", ok=False)
        self.assertNotIn("private diagnostic", error)
        self.assertEqual(json.loads(error)["verified"], {"github": False})

    def test_explicit_board_capacity_and_auto_filing_persist_and_can_be_disabled(self):
        self.shim("gh", """case "$*" in
          *"GET repos/demo/Richy") echo '{"full_name":"demo/Richy","private":true,"archived":false,"has_issues":true}' ;;
          *"GET user") echo '{"id":24}' ;;
          *"POST graphql"*) echo '{"data":{"repository":{"nameWithOwner":"demo/Richy","isPrivate":true,
            "hasIssuesEnabled":true,"projectsV2":{"nodes":[{"url":"https://github.com/users/demo/projects/2",
            "number":2,"id":"P","closed":false,"public":false,"viewerCanUpdate":true,"field":{"id":"F",
            "options":[{"id":"1","name":"Todo"},{"id":"2","name":"In Progress"},{"id":"3","name":"Done"}]}}]}}}}' ;;
          *) exit 1 ;;
        esac""")
        self.cli("--non-interactive", "--tracker", "github", "--project", "2", "--slots", "4", "--auto-file", "on")
        self.cli("--non-interactive", "--langfuse", "off")
        data = json.loads(self.cli("--verify"))
        self.assertEqual(data["verified"], {"github": True, "project": True})
        self.assertEqual((data["project"], data["slots"], data["auto_file"]), (2, 4, True))
        self.cli("--non-interactive", "--project", "7", ok=False)
        self.assertEqual(json.loads(self.settings.read_text())["project"], 2)
        self.cli("--non-interactive", "--project", "0", "--slots", "0", "--auto-file", "off")
        self.assertEqual(json.loads(self.settings.read_text()),
                         {"tracker": "github", "repository": "demo/Richy", "langfuse": False})

    def test_invalid_or_missing_credentials_leave_preferences_intact(self):
        self.cli("--non-interactive")
        saved = self.settings.read_bytes()
        self.cli("--non-interactive", "--langfuse", "on", ok=False)
        env = self.home / ".local/share/richy/langfuse.env"
        env.parent.mkdir(parents=True)
        env.write_text("private-value")
        env.chmod(0o644)
        result = self.cli("--non-interactive", "--langfuse", "on", ok=False)
        self.assertNotIn("private-value", result)
        self.assertEqual(self.settings.read_bytes(), saved)
        self.assertEqual(env.read_text(), "private-value")

    def test_interactive_key_storage_is_private_and_exclusive(self):
        env = self.home / ".local/share/richy/langfuse.env"
        with patch.object(onboarding, "ENV", env), patch.object(sys, "stdin"), patch.object(sys, "stdout"), \
                patch("builtins.input", return_value="https://cloud.langfuse.com"), \
                patch.object(onboarding.getpass, "getpass", side_effect=["a", "b", "c", "d"]):
            onboarding.create_credentials()
            self.assertEqual(env.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                onboarding.create_credentials()
            self.assertIn("LANGFUSE_SECRET_KEY=b\n", env.read_text())

    def test_optional_installs_use_native_validator_and_protect_existing_files(self):
        for command in onboarding.install_desktop.REQUIRED:
            if command != "desktop-file-validate":
                self.shim(command, 'echo "$0 $*" >> "$HOME/commands"')
        self.shim("npm", 'echo "$0 $*" >> "$HOME/commands"')
        self.shim("node", 'echo v22.13.0')
        self.cli("--non-interactive", "--desktop", "--social")
        link = self.home / ".local/share/richy/checkout"
        self.assertEqual(link.resolve(), self.repo)
        self.assertTrue((link / "_tools/terminal").is_file())
        desktop = self.home / ".local/share/applications/richy-terminal.desktop"
        self.assertIn(str(link), desktop.read_text())
        log = (self.home / "commands").read_text()
        self.assertIn("npm ci --ignore-scripts", log)
        self.assertIn("systemctl --user enable --now richy-attention.path", log)
        self.cli("--non-interactive", "--desktop")
        desktop.write_text("unrelated launcher\n")
        self.assertIn("Keeping existing", self.cli("--non-interactive", "--desktop", ok=False))
        self.assertEqual(desktop.read_text(), "unrelated launcher\n")

    def isolated_desktop(self):
        for command in onboarding.install_desktop.REQUIRED:
            if command != "desktop-file-validate":
                self.shim(command, 'echo "$0 $*" >> "$HOME/commands"')
        config = self.home / ".config/hypr/hyprland.lua"
        config.parent.mkdir(parents=True)
        config.write_text("-- Personal configuration\n")
        self.shim("hyprctl", """case "$*" in
  "configerrors")
    if test -f "$HOME/fail" && grep -q 'BEGIN Richy' "$HOME/.config/hypr/hyprland.lua"; then echo broken; fi ;;
  "-j binds")
    if grep -q 'Toggle Richy drop-down' "$HOME/.config/hypr/hyprland.lua"; then
      echo '[{"description":"Toggle Richy drop-down","keycode":49,"modmask":64}]'
    else
      echo '[{"description":"Toggle Quake console","keycode":49,"modmask":64},{"description":"Set reminder","key":"R","modmask":68}]'
    fi ;;
  "reload") echo reload >> "$HOME/commands" ;;
  *) exit 1 ;;
esac""")
        self.env["PATH"] = str(self.home / ".local/bin") + ":" + self.env["PATH"]
        return config

    def test_command_forwards_outside_checkout_and_protects_other_launchers(self):
        link = self.home / ".local/bin/richy"
        self.cli("--non-interactive", "--global-command")
        self.assertEqual(link.resolve(), self.tools / "terminal")
        run = subprocess.run([link, "--help"], cwd=self.home, env=self.env,
                             capture_output=True, text=True, check=True)
        self.assertIn("test-use", run.stdout)
        self.cli("--non-interactive", "--global-command")
        self.cli("--non-interactive", "--no-global-command")
        self.assertFalse(link.is_symlink())
        link.write_text("personal command\n")
        for mode in ["--global-command", "--no-global-command"]:
            self.assertIn("Keeping existing", self.cli("--non-interactive", mode, ok=False))
        self.assertEqual(link.read_text(), "personal command\n")

    def test_preview_and_shortcut_conflicts_do_not_write(self):
        config = self.isolated_desktop()
        for args, marker in [
                (["--dropdown"], "Quake"),
                (["--shortcut", "CTRL+SUPER+R"], "Set reminder"),
                (["--shortcut", "super+y", "--terminal-shortcut", "SUPER+Y"], "different"),
                (["--shortcut", "shift+F4"], "Use SUPER"),
                (["--shortcut", 'SUPER+R");print(1)'], "Use SUPER"),
                (["--shortcut", "SUPER+Y", "--replace-quake"], "only")]:
            self.assertIn(marker, self.cli("--non-interactive", *args, ok=False))
        preview = json.loads(self.cli("--desktop-plan", "--dropdown", "--replace-quake",
                                      "--autostart", "--global-command", "--voice"))
        self.assertTrue(preview["voice_install"])
        self.assertTrue(preview["autostart"])
        self.assertEqual(preview["shortcut"], "SUPER+GRAVE")
        self.assertEqual(config.read_text(), "-- Personal configuration\n")
        for path in [self.settings, self.home / ".local", self.home / "commands"]:
            self.assertFalse(path.exists())

    def test_login_dropdown_repeat_and_restore_user_configuration(self):
        config = self.isolated_desktop()
        args = ["--non-interactive", "--dropdown", "--replace-quake", "--autostart"]
        self.cli(*args)
        once = config.read_text()
        self.assertIn('o.rebind("SUPER + code:49"', once)
        self.assertIn('workspace = "1 silent"', once)
        self.assertIn('mode = "maximized"', once)
        self.assertIn("start richy-terminal.service", once)
        self.assertIn('special:richy', once)
        self.cli(*args)
        self.assertEqual(once, config.read_text())
        self.assertEqual((self.home / "commands").read_text().splitlines().count("reload"), 1)
        self.cli("--non-interactive", "--no-autostart")
        self.assertNotIn("exec_on_start", config.read_text())
        self.assertEqual(json.loads(self.cli("--check"))["desktop_options"]["shortcut"], "SUPER+GRAVE")
        config.write_text(config.read_text() + "-- Added later\n")
        self.cli("--non-interactive", "--no-dropdown")
        self.assertEqual(config.read_text(), "-- Personal configuration\n-- Added later\n")

    def test_failed_reload_rolls_back_config_and_link(self):
        config = self.isolated_desktop()
        (self.home / "fail").touch()
        result = self.cli("--non-interactive", "--autostart", "--global-command", ok=False)
        self.assertIn("configuration errors", result)
        self.assertEqual(config.read_text(), "-- Personal configuration\n")
        self.assertFalse((self.home / ".local/bin/richy").is_symlink())
        self.assertFalse((self.home / ".local/share/richy/desktop-options.json").exists())

    def test_edited_block_preserved(self):
        config = self.isolated_desktop()
        self.cli("--non-interactive", "--autostart")
        changed = config.read_text().replace("1 silent", "7 silent")
        config.write_text(changed)
        self.assertIn("Keeping edited", self.cli("--non-interactive", "--no-autostart", ok=False))
        self.assertEqual(config.read_text(), changed)

    def test_guided_desktop_chooses_alternate_and_skips_optional_downloads(self):
        config = self.isolated_desktop()
        onboarding.connections.save(self.repo, {"tracker": "none", "langfuse": False})
        with patch.object(onboarding, "ROOT", self.repo), patch.object(onboarding, "offer_login"), \
                patch.object(sys, "stdin"), patch.object(sys, "stdout"), \
                patch.object(sys, "argv", ["setup"]), patch.object(onboarding.os, "umask"), \
                patch.object(onboarding, "doctor", return_value=0), patch.dict("os.environ", self.env, clear=True), \
                patch("builtins.input", side_effect=["", "", "none", "n", "y", "y", "y", "y", "", "n",
                                                    "super+alt+y", "super+alt+r", "n", "n", "n", "n", "n"]), \
                patch.object(onboarding.desktop_options, "reload_config"), \
                patch.object(onboarding.desktop_options.voice_setup, "install") as voice:
            self.assertEqual(onboarding.main(), 0)
        voice.assert_not_called()
        self.assertIn('o.bind("SUPER + ALT + Y"', config.read_text())
        self.assertIn('o.bind("SUPER + ALT + R"', config.read_text())
        self.assertNotIn("o.rebind", config.read_text())
        self.assertTrue((self.home / ".local/bin/richy").is_symlink())

    def test_voice_rejects_corrupt_model_before_unpack(self):
        voice = onboarding.desktop_options.voice_setup
        archive = self.home / "bad.zip"
        archive.write_bytes(b"bad archive")
        with self.assertRaisesRegex(ValueError, "checksum"):
            voice.extract(archive, self.home)
        self.assertFalse((self.home / voice.MODEL).exists())

    def test_voice_setup_installs_only_missing_packages_then_reuses_model(self):
        voice = onboarding.desktop_options.voice_setup
        voice_dir = self.home / ".local/share/richy-voice"
        (voice_dir / voice.MODEL).mkdir(parents=True)
        (voice_dir / "venv").mkdir()
        available = {"omarchy"}
        def package(cmd, **kwargs):
            self.assertEqual(cmd, ["omarchy", "pkg", "add", "libpulse"])
            available.add("parec")
        with patch.dict("os.environ", self.env, clear=True), \
                patch.object(voice.shutil, "which", side_effect=lambda c: c in available), \
                patch.object(voice.subprocess, "run", side_effect=package) as install, \
                patch.object(voice, "check") as probe, \
                patch.object(voice.sys, "stdin", SimpleNamespace(isatty=lambda: True)), \
                patch.object(voice.sys, "stdout", SimpleNamespace(isatty=lambda: True)), \
                patch("builtins.input", return_value="install"), patch("builtins.print"):
            voice.install()
            voice.install()
            install.assert_called_once()
            self.assertEqual(probe.call_count, 2)
        self.assertEqual(sorted(x.name for x in voice_dir.iterdir()), sorted(["venv", voice.MODEL]))

    def test_voice_missing_omarchy_shows_manual_steps(self):
        voice = onboarding.desktop_options.voice_setup
        with patch.object(voice.Path, "home", return_value=self.home), \
                patch.object(voice.shutil, "which", side_effect=lambda name: name == "pacman"), \
                patch.object(voice.subprocess, "run") as run, \
                patch("builtins.print") as output:
            with self.assertRaisesRegex(ValueError, "manually"):
                voice.install()
        run.assert_not_called()
        text = "\n".join(str(call.args[0]) for call in output.call_args_list)
        self.assertIn("sudo pacman -S --needed -- libpulse uv curl", text)

    def test_desktop_options_cannot_run_from_read_only_check(self):
        for args in (["--check", "--voice"], ["--verify", "--dropdown"],
                     ["--desktop-plan", "--tracker", "github"]):
            self.cli(*args, ok=False)
        self.assertFalse(self.settings.exists())

    def test_physical_codes_and_symbolic_conflicts(self):
        helper = onboarding.desktop_options
        self.assertEqual(helper.chord("shift+super+backtick"), "SUPER+SHIFT+GRAVE")
        self.assertTrue(helper.matches({"modmask": 65, "keycode": 49}, "SUPER+SHIFT+GRAVE"))
        self.assertTrue(helper.matches({"modmask": 64, "keycode": 27}, "SUPER+R"))
        self.assertFalse(helper.matches({"modmask": 64, "key": "R", "submap": "resize"}, "SUPER+R"))

    def test_model_survives_new_launchers_and_unrelated_setup(self):
        self.shim("codex", 'printf "%s\\n" "$@"')
        self.cli("--non-interactive", "--model", "demo-2.1")
        self.cli("--non-interactive", "--slots", "2")
        self.assertEqual(json.loads(self.cli("--check"))["model"], "demo-2.1")

        def launch():
            return subprocess.check_output([self.tools / "agent"], cwd=self.home, env=self.env,
                                           stdin=subprocess.DEVNULL, text=True).splitlines()

        for _ in range(2):
            self.assertEqual(launch()[:2], ["--model", "demo-2.1"])
        self.cli("--non-interactive", "--model", "default")
        self.assertNotIn("--model", launch())
        self.assertNotIn("model", json.loads(self.settings.read_text()))
        self.assertFalse((self.home / ".codex/config.toml").exists())

    def test_catalog_numbers_keep_reset_and_direct_model_entry(self):
        catalog = self.home / "models_cache.json"
        catalog.write_text(json.dumps({"models": [{"slug": "private", "visibility": "hide"},
                                                 {"slug": "example-1", "visibility": "list"}]}))
        with patch.dict("os.environ", CODEX_HOME=str(self.home)), patch("builtins.print"), \
                patch("builtins.input", side_effect=["2", "1", "", "default", "test-2"]):
            self.assertEqual(onboarding.choose_model(None), "example-1")
            self.assertEqual(onboarding.choose_model("example-1"), "example-1")
            self.assertIsNone(onboarding.choose_model("example-1"))
            catalog.unlink()
            self.assertEqual(onboarding.choose_model(None), "test-2")

    def test_invalid_model_and_read_only_options_keep_settings(self):
        self.cli("--non-interactive", "--model", "first")
        saved = self.settings.read_bytes()
        for args in (["--non-interactive", "--model=--bad"], ["--non-interactive", "--model", "with spaces"],
                     ["--check", "--model", "next"], ["--verify", "--auto-updates", "on"]):
            self.cli(*args, ok=False)
        self.assertEqual(self.settings.read_bytes(), saved)

    def test_update_schedule_is_separate_from_portable_settings(self):
        self.shim("systemctl")
        self.cli("--non-interactive", "--auto-updates", "on")
        self.assertTrue(json.loads(self.cli("--check"))["auto_updates"])
        self.assertNotIn("auto_updates", json.loads(self.settings.read_text()))
        self.cli("--non-interactive", "--auto-updates", "off")
        self.assertFalse(json.loads(self.cli("--check"))["auto_updates"])
