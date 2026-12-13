"""Show a file, webpage, visual or media frame on the Omarchy desktop."""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

if __package__:
    from . import desktop, visuals
else:
    import desktop
    import visuals


def find(query, root, latest=False):
    """Filenames only. Never silently choose the first duplicate."""
    root = Path(root).expanduser().resolve(strict=True)
    query = visuals.clean(query, 220)
    if not root.is_dir() or "/" in query:
        raise ValueError("Use a filename or fragment and an existing --in directory")
    p = subprocess.run(
        [
            "fd",
            "--type",
            "file",
            "--type",
            "directory",
            "-i",
            "-F",
            "-0",
            "--max-results",
            "101",
            "--",
            query,
            str(root),
        ],
        capture_output=True,
        timeout=15,
        check=True,
    )
    hits = sorted(Path(os.fsdecode(x)) for x in p.stdout.split(b"\0") if x)
    if len(hits) > 100:
        return {"status": "narrow_search", "matches": [str(p) for p in hits[:10]]}
    exact = [p for p in hits if p.name.casefold() == query.casefold()]
    hits = exact or hits
    if latest and hits:
        dated = [(p.stat().st_mtime_ns, p) for p in hits if p.is_file()]
        hits = [p for stamp, p in dated if stamp == max(dated)[0]]
    if not hits:
        return {"status": "not_found"}
    if len(hits) > 1:
        return {"status": "ambiguous", "matches": [str(p) for p in hits]}
    return hits[0]


def url(value):
    parts = urlsplit(value)
    if (
        len(value) > 4096
        or parts.scheme not in ("https", "http")
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or "\\" in value
        or not value.isprintable()
        or any(c.isspace() for c in value)
        or "%" in parts.netloc
        or parts.port == 0
    ):
        raise ValueError("Use an HTTP(S) address without embedded credentials or spaces")
    return value


def route(path, mode):
    path = Path(path).expanduser().absolute()
    if not str(path).isprintable() or not (path.is_file() or path.is_dir()):
        raise ValueError("Expected an existing file or directory")
    if mode == "reveal" or path.is_dir():
        return "files", str(path), path.name if path.is_dir() else path.parent.name
    suffix = path.suffix.lower()
    if mode == "preview":
        viewer = "preview"
    elif suffix in {
        ".png",
        ".jpg",
        ".jpeg",
        ".svg",
        ".webp",
        ".avif",
        ".heic",
        ".bmp",
        ".gif",
        ".tiff",
        ".mp4",
        ".mov",
        ".webm",
        ".mkv",
        ".mp3",
        ".wav",
        ".ogg",
        ".flac",
        ".m4a",
        ".opus",
    }:
        viewer = "media"
    elif suffix == ".pdf":
        viewer = "pdf"
    elif suffix in {".md", ".markdown"}:
        viewer = "markdown"
    else:
        # Passive preview even for launchers, scripts and HTML from untrusted locations.
        viewer = "preview"
    return viewer, str(path), path.name


def present(app, target, expect, args):
    if app == "browser" and args.workspace not in (None, 3):
        raise ValueError("Web views use workspace 3")
    if args.prepare:
        return {
            "status": "prepared",
            "viewer": app,
            "target": target,
            "workspace": 3 if app == "browser" else args.workspace,
        }
    result = desktop.launch(app, target, args.workspace, expect)
    if app != "browser":
        result["path"] = target
    return result


def generate(prompt):
    prompt = visuals.clean(prompt, 3000)
    p = subprocess.run(
        ["fantasi", "generate", prompt, "--json"],
        capture_output=True,
        text=True,
        timeout=240,
        check=False,
    )
    if p.returncode:
        return {
            "status": "generation_unavailable",
            "hint": "Use the imagegen skill and show open on the returned picture.",
        }
    path = Path(json.loads(p.stdout)["path"]).resolve(strict=True)
    if not path.is_file() or path.suffix.lower() != ".png":
        raise ValueError("Fantasi did not return a PNG file")
    return path


def run(args):
    mode = args.mode
    if mode == "find":
        path = find(args.query, args.root, args.latest)
        if isinstance(path, dict):
            return path
        return present(*route(path, "open" if args.open else "reveal"), args)
    if mode in ("open", "preview", "reveal"):
        return present(*route(args.path, mode), args)
    if mode == "web":
        return present("browser", url(args.url), args.expect_title, args)
    if mode == "generate":
        path = generate(args.prompt)
        if isinstance(path, dict):
            return path
    elif mode == "frame":
        video = Path(args.video).expanduser().resolve(strict=True)
        if not video.is_file() or not re.fullmatch(r"(?:\d+:){0,2}\d+(?:\.\d+)?", args.at):
            raise ValueError("Use an existing video and a time such as 00:15")
        folder = Path(args.output).expanduser().absolute() if args.output else visuals.RUNTIME / "show"
        path = folder / uuid4().hex / "frame.png"
        path.parent.mkdir(mode=0o700, parents=True)
        subprocess.run(
            ["omaview", "frame", str(video), "--at", args.at, "-o", str(path), "--json"],
            capture_output=True,
            timeout=45,
            check=True,
        )
    else:
        html = mode == "report" or (mode == "chart" and args.interactive)
        if mode == "report":
            title = "Regression results"
            content = visuals.report(visuals.RUNTIME / "regression", args.run)
        else:
            title = visuals.clean(args.title, 80)
            note = visuals.clean(args.note, 150) if args.note else ""
            if mode == "flow":
                content = visuals.flow(title, args.steps, note)
            else:
                label, unit, rows = visuals.read_csv(Path(args.csv).expanduser(), args.label, args.value)
                content = (
                    visuals.interactive(title, label, unit, rows, note)
                    if html
                    else visuals.chart(title, unit, rows, args.kind or "bars", note)
                )
        path = visuals.save(title, content, html, args.output)
        if html:
            result = present("browser", path.as_uri(), title, args)
            return result | {"path": str(path)}
    return present(*route(path, "open"), args) | {"path": str(path)}


def parser():
    p = argparse.ArgumentParser(prog="richy show", description=__doc__)
    sub = p.add_subparsers(dest="mode", required=True)

    def command(name, help):
        leaf = sub.add_parser(name, help=help)
        leaf.add_argument(
            "--workspace",
            type=int,
            choices=range(1, 11),
            metavar="N",
            help="open silently on a hidden workspace (web always uses 3)",
        )
        leaf.add_argument(
            "--prepare",
            action="store_true",
            help="prepare assets and report the viewer without opening it",
        )
        return leaf

    for mode, help in [
        ("open", "use the native viewer for a file or folder"),
        ("reveal", "select the item in Folio"),
        ("preview", "use Folio's read-only preview"),
    ]:
        command(mode, help).add_argument("path")
    f = command("find", "find a name under a folder and reveal the unique match")
    f.add_argument("query")
    f.add_argument("--in", dest="root", default=".", help="search root, default current directory")
    f.add_argument(
        "--latest", action="store_true", help="choose the most recently modified matching file"
    )
    f.add_argument("--open", action="store_true", help="open instead of selecting in Files")
    web = command("web", "open an HTTP(S) page in a separate background Chrome profile on workspace 3")
    web.add_argument("url")
    web.add_argument("--expect-title", help="require visible window title text")
    command("generate", "generate a picture with a configured Fantasi image model").add_argument("prompt")
    frame = command("frame", "extract a frame from a video with Omaview")
    frame.add_argument("video")
    frame.add_argument("--at", required=True)
    frame.add_argument("--output", help="parent directory for the frame")
    chart = command("chart", "chart numeric CSV data offline")
    chart.add_argument("csv")
    chart.add_argument("--label")
    chart.add_argument("--value")
    view = chart.add_mutually_exclusive_group()
    view.add_argument("--kind", choices=["bars", "line", "share"])
    view.add_argument(
        "--interactive", action="store_true", help="switch chart types and inspect a table on workspace 3"
    )
    flow = command("flow", "draw a sequence or timeline")
    flow.add_argument("steps", nargs="+")
    report = command("report", "explore a saved Richy regression run by target")
    report.add_argument("run", nargs="?", help="run UUID, default most recently saved report")
    for leaf in (chart, flow):
        leaf.add_argument("--title", required=True)
        leaf.add_argument("--note", default="", help="caption or source")
    for leaf in (chart, flow, report):
        leaf.add_argument("--output", help="destination directory for a new file, never overwrite")
    return p


def main():
    os.umask(0o077)
    start = time.monotonic()
    args = parser().parse_args()
    try:
        result = run(args)
    except desktop.DesktopError as exc:
        result = {"status": "unavailable", "reason": str(exc)}
    except FileExistsError:
        result = {"status": "exists", "reason": "Choose a different output directory or title"}
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        result = {
            "status": "error",
            "reason": str(exc) if type(exc) == ValueError else type(exc).__name__,
        }
    result["ms"] = round((time.monotonic() - start) * 1000)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] in ("opened", "prepared") else 1


if __name__ == "__main__":
    sys.exit(main())
