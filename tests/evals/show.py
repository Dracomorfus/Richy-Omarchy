"""Live desktop trials. Only fixture windows created by these calls can be closed."""

import json
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

from _tools.show import desktop

ROOT = Path(__file__).resolve().parents[2]
CASES = (
    "find",
    "preview",
    "markdown",
    "pdf",
    "image",
    "frame",
    "chart",
    "flow",
    "interactive",
    "web",
    "keyboard",
)


def run(case):
    with tempfile.TemporaryDirectory(prefix="richy-view-") as base:
        folder = Path(base)
        slug = "North Star " + uuid4().hex[:8]
        data = folder / f"{slug}.csv"
        data.write_text("Phase,Minutes\nPlan,8\nBuild,21\nVerify,13\n")
        if case == "keyboard":
            result = subprocess.run(
                [
                    ROOT / "richy",
                    "show",
                    "chart",
                    data,
                    "--title",
                    slug,
                    "--output",
                    base,
                    "--interactive",
                    "--prepare",
                ],
                text=True,
                capture_output=True,
                timeout=15,
                check=True,
            )
            path = Path(json.loads(result.stdout)["path"])
            if path.parent != folder:
                return {"status": "mismatch"}
            controls = subprocess.run(
                ["/usr/bin/node", Path(__file__).with_name("show_controls.mjs"), path],
                capture_output=True,
                timeout=45,
                check=False,
            )
            return {"status": "pass" if controls.returncode == 0 else "keyboard_failed"}
        note = folder / f"{slug}.md"
        note.write_text("# Observations\n\nThe build took **21 minutes**.\n")
        icon = folder / f"{slug}.png"
        pdf = folder / f"{slug}.pdf"
        video = folder / f"{slug}.mp4"
        if case == "pdf":
            subprocess.run(
                ["rsvg-convert", "-f", "pdf", "-o", pdf],
                input=b'<svg xmlns="http://www.w3.org/2000/svg" width="600" height="450"><text x="20" y="40">North Star</text></svg>',
                capture_output=True,
                timeout=10,
                check=True,
            )
        if case == "frame":
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=640x360:rate=10",
                    "-t",
                    "1",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:v",
                    "libx264",
                    video,
                ],
                capture_output=True,
                timeout=15,
                check=True,
            )
        if case == "image":
            subprocess.run(
                ["magick", "-size", "500x300", "gradient:#fba66d-#143640", icon],
                capture_output=True,
                timeout=10,
                check=True,
            )
        page = case in ("web", "interactive")
        workspace = 3 if page else 8
        args, app, title = {
            "find": (["find", slug + ".csv", "--in", base], "folio", folder.name),
            "preview": (["preview", str(note)], "folio-preview", note.name),
            "markdown": (["open", str(note)], "omawrite", note.name),
            "pdf": (["open", str(pdf)], "org.gnome.Papers", pdf.name),
            "frame": (["frame", str(video), "--at", "00:00.4", "--output", base], "omaview", "frame.png"),
            "image": (["open", str(icon)], "omaview", icon.name),
            "chart": (
                ["chart", str(data), "--title", slug, "--output", base],
                "omaview",
                slug.lower().replace(" ", "-") + ".svg",
            ),
            "flow": (
                ["flow", "Choose", "Measure", "Verify", "--title", slug, "--output", base],
                "omaview",
                slug.lower().replace(" ", "-") + ".svg",
            ),
            "interactive": (
                ["chart", str(data), "--interactive", "--title", slug, "--output", base],
                desktop.WEB_CLASS,
                slug,
            ),
            "web": (
                ["web", "https://example.org/", "--expect-title", "Example Domain"],
                desktop.WEB_CLASS,
                "Example Domain",
            ),
        }[case]
        before = desktop.clients()
        if page and any(w["class"] == desktop.WEB_CLASS and title in w["title"] for w in before.values()):
            return {"status": "fixture_in_use"}
        focus = desktop.hypr("-j", "activewindow").get("address")
        proc = subprocess.run(
            [ROOT / "richy", "show", *args, "--workspace", str(workspace)],
            text=True,
            capture_output=True,
            timeout=50,
            check=False,
        )
        reply = json.loads(proc.stdout)
        if proc.returncode or reply.get("status") != "opened":
            return {
                "status": reply.get("reason", "unverified")
                if reply.get("status") == "unavailable"
                else "unverified"
            }
        address = reply["window"]
        current = desktop.clients()
        window = current.get(address)
        if (
            address in before
            or not window
            or window["class"] != app
            or title not in window["title"]
            or window["workspace"]["id"] != workspace
        ):
            return {"status": "mismatch"}
        try:
            ok = (
                reply["focus_unchanged"]
                and reply["title_matched"]
                and desktop.hypr("-j", "activewindow").get("address") == focus
            )
            if case == "find":
                ok = ok and reply["path"] == str(data)
            if case in ("chart", "flow", "interactive"):
                path = Path(reply["path"])
                ok = ok and path.parent == folder and slug in path.read_text()
            return {
                "status": "pass" if ok else "mismatch",
                "workspace": workspace,
                "focus_unchanged": reply["focus_unchanged"],
                "tool_choice": reply["application"] == app,
            }
        finally:
            desktop.close_fixture(window)


def check(case):
    try:
        return run(case)
    except desktop.DesktopError:
        return {"status": "desktop_unverified"}
