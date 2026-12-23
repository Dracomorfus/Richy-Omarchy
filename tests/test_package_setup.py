"""System-package installs stay explicit and have a manual fallback."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from _tools import package_setup


class PackageSetup(unittest.TestCase):
    def test_missing_omarchy_reports_detected_pacman_command_without_running_it(self):
        which = lambda name: "/usr/bin/pacman" if name == "pacman" else None
        with patch.object(package_setup.shutil, "which", side_effect=which), \
                patch.object(package_setup.subprocess, "run") as run, \
                patch("builtins.print") as output:
            self.assertFalse(package_setup.install_missing(
                ["tmux", "desktop-file-utils"], purpose="desktop", review=True
            ))
        run.assert_not_called()
        text = "\n".join(str(call.args[0]) for call in output.call_args_list)
        self.assertIn("nothing was installed", text)
        self.assertIn("sudo pacman -S --needed -- tmux desktop-file-utils", text)

    def test_review_can_choose_manual_steps_without_installing(self):
        which = lambda name: "/usr/bin/omarchy" if name == "omarchy" else (
            "/usr/bin/pacman" if name == "pacman" else None
        )
        with patch.object(package_setup.shutil, "which", side_effect=which), \
                patch.object(package_setup.subprocess, "run") as run, \
                patch.object(package_setup.sys, "stdin", SimpleNamespace(isatty=lambda: True)), \
                patch.object(package_setup.sys, "stdout", SimpleNamespace(isatty=lambda: True)), \
                patch("builtins.input", return_value="manual"), \
                patch("builtins.print") as output:
            self.assertFalse(package_setup.install_missing(
                ["openai-codex"], purpose="core chat", review=True
            ))
        run.assert_not_called()
        text = "\n".join(str(call.args[0]) for call in output.call_args_list)
        self.assertIn("omarchy pkg add openai-codex", text)
        self.assertIn("Manual steps: omarchy pkg add openai-codex", text)

    def test_accepted_review_runs_only_the_shown_omarchy_action(self):
        with patch.object(package_setup.shutil, "which", return_value="/usr/bin/omarchy"), \
                patch.object(package_setup.subprocess, "run") as run, \
                patch.object(package_setup.sys, "stdin", SimpleNamespace(isatty=lambda: True)), \
                patch.object(package_setup.sys, "stdout", SimpleNamespace(isatty=lambda: True)), \
                patch("builtins.input", return_value="install"), patch("builtins.print"):
            self.assertTrue(package_setup.install_missing(
                ["libpulse"], purpose="voice input", review=True
            ))
        run.assert_called_once_with(["omarchy", "pkg", "add", "libpulse"], check=True)


if __name__ == "__main__":
    unittest.main()
