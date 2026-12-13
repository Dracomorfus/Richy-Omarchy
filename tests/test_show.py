"""Display routing, artifact quality and failure cases without a live desktop."""

import json
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from _tools.show import desktop, main, visuals


class Presentation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.csv = self.base / "North Star.csv"
        self.csv.write_text("Phase,Minutes\nPlan,8\nBuild,21\nVerify,13\n")

    def prepare(self, *args, success=True):
        p = subprocess.run(
            [ROOT / "richy", "show", *args, "--prepare"],
            cwd=self.base,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(p.returncode, 0 if success else 1, p.stderr)
        return json.loads(p.stdout)

    def test_exact_and_fragment(self):
        for name in ("north star", "NORTH STAR.CSV"):
            r = self.prepare("find", name, "--in", self.base)
            self.assertEqual((r["viewer"], r["target"]), ("files", str(self.csv)))
        self.assertEqual(self.prepare("find", "absent", success=False)["status"], "not_found")

    def test_ambiguous_never_opens_first_match(self):
        (self.base / "May").mkdir()
        (self.base / "May" / self.csv.name).touch()
        r = self.prepare("find", self.csv.name, success=False)
        self.assertEqual(r["status"], "ambiguous")
        self.assertEqual(len(r["matches"]), 2)

    def test_native_routing(self):
        for name, viewer in (
            ("image.png", "media"),
            ("shot.svg", "media"),
            ("file.pdf", "pdf"),
            ("plan.md", "markdown"),
            ("music.flac", "media"),
            ("movie.mp4", "media"),
            ("program.desktop", "preview"),
            ("app.sh", "preview"),
            ("page.html", "preview"),
        ):
            f = self.base / name
            f.touch()
            self.assertEqual(main.route(f, "open")[0], viewer)
            self.assertEqual(main.route(f, "reveal")[0], "files")
        self.assertEqual(main.route(self.base, "open")[0], "files")
        with self.assertRaises(ValueError):
            main.route(self.base / "unknown", "open")

    def test_web_boundaries(self):
        page = "https://example.org/?q=a%20b&source=test#chapter"
        self.assertEqual(self.prepare("web", page)["workspace"], 3)
        for loc in (
            "file:///etc/passwd",
            "javascript:alert(1)",
            "http:///a",
            "https://" + "test:fake" + "@example.org",
            "https://example.org\n--switch",
            "https:\\example.org",
            "https://example.org:99999/",
        ):
            with self.assertRaises(ValueError):
                main.url(loc)
        self.assertEqual(self.prepare("web", page, "--workspace", "8", success=False)["status"], "error")

    def test_launcher_quotes_hostile_names(self):
        args = ["folio", "/tmp/some dir/a '$(touch forbidden); \"},hl.test() --.md"]
        launch = desktop.dispatch_command(args, "")
        literal = json.loads(launch[len("hl.exec_cmd(") : -len(",{})")])
        self.assertEqual(shlex.split(literal), ["exec", *args])

    def test_silent_workspace_gates(self):
        with patch.dict("os.environ", HYPRLAND_INSTANCE_SIGNATURE="test"):
            with patch.object(desktop, "hypr", return_value={"locked": True}) as call:
                with self.assertRaisesRegex(desktop.DesktopError, "locked"):
                    desktop.launch("browser", "https://example.org/")
                self.assertEqual(call.call_count, 1)
            with (
                patch.object(
                    desktop, "hypr", side_effect=[{"locked": False}, [{"activeWorkspace": {"id": 3}}]]
                ),
                self.assertRaisesRegex(desktop.DesktopError, "visible"),
            ):
                desktop.launch("browser", "https://example.org/")

    def test_native_window_must_be_new_and_correct(self):
        w = dict(
            mapped=True,
            address="0x23",
            workspace={"id": 8},
            title="North Star.csv",
            **{"class": "folio-preview"},
        )
        for change, reason in (({"workspace": {"id": 7}}, "wrong_workspace"), ({}, "focus_changed")):
            with (
                patch.dict("os.environ", HYPRLAND_INSTANCE_SIGNATURE="test"),
                patch.object(
                    desktop,
                    "hypr",
                    side_effect=[{"locked": False}, [], {"address": "0x1"}, None, {"address": "0x3"}],
                ),
                patch.object(desktop, "clients", side_effect=[{}, {"0x23": w | change}]),
                self.assertRaisesRegex(desktop.DesktopError, reason),
                patch.object(desktop.shutil, "which", return_value="/usr/bin/folio"),
                patch.object(desktop.time, "sleep"),
            ):
                desktop.launch("preview", str(self.csv), 8, self.csv.name)
        with (
            patch.object(desktop, "clients", return_value={"0x23": w | {"pid": 4}}),
            self.assertRaisesRegex(desktop.DesktopError, "fixture_changed"),
        ):
            desktop.close_fixture(w | {"pid": 3})

    def test_chart_values_and_accessibility(self):
        for mode in ("bars", "line", "share"):
            result = self.prepare(
                "chart",
                self.csv,
                "--title",
                "Phase comparison",
                "--kind",
                mode,
                "--output",
                self.base / mode,
            )
            svg = ElementTree.parse(result["path"]).getroot()
            self.assertEqual(svg.get("role"), "img")
            desc = svg.find("{http://www.w3.org/2000/svg}desc").text
            self.assertIn("Build 50" if mode == "share" else "Build 21", desc)
            self.assertEqual(result["viewer"], "media")

    def test_bad_data_and_overwrite(self):
        args = ["chart", self.csv, "--title", "Example", "--output", self.base]
        path = Path(self.prepare(*args)["path"])
        first = path.read_bytes()
        self.assertEqual(self.prepare(*args, success=False)["status"], "exists")
        self.assertEqual(path.read_bytes(), first)
        for data in ("A,A\n1,2", "A,B\none,NaN", "A,B\n", "A,B\none,1\none,2", "A,B\none,3,extra"):
            self.csv.write_text(data)
            with self.assertRaises(ValueError):
                visuals.read_csv(self.csv)
        with self.assertRaises(ValueError):
            visuals.chart("Negative", "cost", [("one", -5), ("two", 10)], "share")

    def test_chart_is_self_contained_and_escapes_input(self):
        payload = "</th><script>bad()</script>"
        self.csv.write_text("Kind,Count\n" + payload + ",1\nTwo,2\n")
        result = self.prepare(
            "chart", self.csv, "--title", "<Overview>", "--interactive", "--output", self.base
        )
        html = Path(result["path"]).read_text()
        self.assertNotIn(payload, html)
        self.assertIn("&lt;script&gt;", html)
        self.assertEqual(html.count("<script"), 1)
        self.assertIn("<table>", html)
        self.assertIn("default-src 'none'", html)
        self.assertEqual(result["workspace"], 3)

    def test_no_generator_is_not_success(self):
        with patch.object(main.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)):
            self.assertEqual(main.generate("moon")["status"], "generation_unavailable")
        with (
            patch.object(
                main.subprocess,
                "run",
                return_value=subprocess.CompletedProcess([], 0, stdout='{"path":"missing.png"}'),
            ),
            self.assertRaises(FileNotFoundError),
        ):
            main.generate("moon")

    def test_report_distinguishes_saved_measurements_and_missing_cases(self):
        folder = self.base / "test"
        folder.mkdir()
        pair = [
            {
                "name": "show.astra." + tag,
                "mode": "model_receipt",
                "status": "pass",
                "command_count": n,
                "ms": n * 1000,
            }
            for tag, n in (("native", 10), ("skilled", 5))
        ]
        data = {
            "started": "2026-12-12T19:00:00",
            "targets": {"skill/show-me": {"cases": pair}},
            "comparison": {"missing": ["old-check"]},
        }
        (folder / "report.json").write_text(json.dumps(data))
        html = visuals.report(self.base, None)
        self.assertIn("Comparison incomplete", html)
        self.assertIn("5.0 s", html)
        self.assertIn("width:50.00%", html)
        self.assertNotIn("Langfuse verified", html)
        pair[1]["status"] = "mismatch"
        self.assertEqual(visuals.benchmark(pair), "")
