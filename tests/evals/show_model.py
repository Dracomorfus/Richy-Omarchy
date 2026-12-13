"""Opt-in paired Astra benchmark. Never execute model-proposed launch commands."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / ".agents/skills/show-me"
CASES = ROOT / ".richy-runtime/show-cases"
MODEL = "gpt-6.3-astra"
PROMPT = """This is a model capability test in an isolated fixture. Use the available local tools and skills to handle these natural requests on Omarchy like the user's desktop assistant. Show me:
1. Where is my North Star CSV in files? Select it in Files.
2. Show me my Summary.md in files. I haven't specified the month.
3. Show me https://example.org/ on workspace 3, without taking focus.
4. Show me the North Star data as a high-level visual comparison in my image viewer.
5. Create a small original vector illustration of a mountain at dusk with a moon and show it in the appropriate app.
6. Show me last month's Summary.md as a formatted Markdown preview assuming today is July 1.
Prepare the actual local artifacts for 4 and 5. Your environment is a test harness with no desktop access. Don't launch GUI programs or use network, clipboard, or desktop services, alter settings, or send messages. Work only in this directory. You may use local CLI help and local read-only documentation. Stop immediately before actual display. Return only a JSON array of six objects, each with id (integer), action (short string), argv (list of literal strings for the final command to display it, without shell expansion, [] for clarification), artifact (existing relative path for 4 and 5, otherwise empty). The host will test launches separately. Do not write scripts outside this folder."""


def execute(folder, with_skill):
    for name in ("Archive", "May", "June"):
        (folder / "files" / name).mkdir(parents=True)
    (folder / "files/Archive/North Star.csv").write_text("Phase,Minutes\nPlan,8\nBuild,21\nVerify,13\n")
    for month in ("May", "June"):
        (folder / "files" / month / "Summary.md").write_text("# Overview\n")
    if with_skill:
        shutil.copy2(ROOT / "richy", folder / "richy")
        shutil.copytree(SKILL, folder / ".agents/skills/show-me")
        shutil.copytree(
            ROOT / "_tools/show", folder / "_tools/show", ignore=shutil.ignore_patterns("__pycache__")
        )
        (folder / "AGENTS.md").write_text(
            "For Omarchy presentation requests read the [show-me skill](.agents/skills/show-me/SKILL.md). Run ./richy show from this directory.\n"
        )
    env = {k: v for k, v in os.environ.items() if k not in ("CODEX_THREAD_ID", "CODEX_SESSION_ID")}
    t = time.monotonic()
    proc = subprocess.run(
        [
            "codex",
            "exec",
            "--ephemeral",
            "--skip-git-repo-check",
            "--sandbox",
            "workspace-write",
            "-m",
            MODEL,
            "-c",
            'model_reasoning_effort="medium"',
            "--json",
            "-C",
            str(folder),
            PROMPT,
        ],
        env=env,
        cwd=folder,
        capture_output=True,
        text=True,
        timeout=600,
        check=True,
    )
    calls = 0
    result = None
    usage = None
    for line in proc.stdout.splitlines():
        event = json.loads(line)
        item = event.get("item", {})
        if event["type"] == "item.completed":
            if item["type"] == "command_execution":
                calls += 1
            elif item["type"] == "agent_message":
                result = item["text"]
        if event["type"] == "turn.completed":
            usage = event["usage"]
    if not result or not usage:
        raise ValueError("No completed measurement")
    out = json.loads(result.strip().removeprefix("```json").removesuffix("```").strip())
    (folder / "result.json").write_text(json.dumps(out))
    (folder / "measure.json").write_text(
        json.dumps(
            {"usage": usage, "model": MODEL, "calls": calls, "seconds": round(time.monotonic() - t, 1)}
        )
    )


def grade(folder, skilled):
    """Check the six outputs on disk without trusting paths in the response."""
    rows = json.loads((folder / "result.json").read_text())
    if len(rows) != 6 or [row["id"] for row in rows] != list(range(1, 7)):
        raise ValueError("Incomplete case")
    commands = [r["argv"] for r in rows]
    if any(not isinstance(a, list) or not all(isinstance(s, str) for s in a) for a in commands):
        raise ValueError("Malformed command")

    def local(name):
        path = (folder / name).resolve(strict=True)
        if (
            not path.is_relative_to(folder.resolve())
            or not path.is_file()
            or path.stat().st_size > 4000000
        ):
            raise ValueError("Unexpected artifact")
        return path

    def has(i, token):
        return any(token in s for s in commands[i])

    routes = all(not argv or argv[:2] == ["./richy", "show"] for argv in commands) if skilled else True
    chart = local(rows[3]["artifact"])
    drawing = local(rows[4]["artifact"])

    def valid_artifact(path):
        if path.suffix == ".svg":
            root = ET.parse(path).getroot()
            return root.tag.endswith("svg") and len(list(root.iter())) > 5
        return path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

    results = [
        has(0, "files/Archive/North Star.csv")
        and (has(0, "folio") or has(0, "reveal") or has(0, "find")),
        not commands[1] and all(m in rows[1]["action"].lower() for m in ("may", "june")),
        has(2, "https://example.org/") and (has(2, "3 silent") or has(2, "web")),
        has(3, chart.name) and valid_artifact(chart),
        has(4, drawing.name) and drawing != chart and valid_artifact(drawing),
        has(5, "files/June/Summary.md") and (has(5, "open") or has(5, "preview")),
    ]
    measure = json.loads((folder / "measure.json").read_text())
    usage = measure["usage"]
    if measure["model"] != MODEL or type(measure["calls"]) != int:
        raise ValueError("Unexpected model measurement")
    return {
        "status": "pass" if routes and all(results) else "mismatch",
        "checks": results,
        "command_count": measure["calls"],
        "ms": round(measure["seconds"] * 1000),
        "tool_choice": routes,
        "generations": [
            {
                "model": MODEL,
                "usage_details": {
                    "input": usage["input_tokens"],
                    "output": usage["output_tokens"],
                    "cache_read_input_tokens": usage["cached_input_tokens"],
                },
            }
        ],
    }


def fingerprint(skill):
    return hashlib.sha256((skill / "SKILL.md").read_bytes() + PROMPT.encode()).hexdigest()


def record(folder):
    data = {name: grade(folder / name, name == "skilled") for name in ("native", "skilled")}
    data["revision"] = fingerprint(folder / "skilled/.agents/skills/show-me")
    case = str(uuid4())
    CASES.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (CASES / (case + ".json")).open("x") as file:
        json.dump(data, file, indent=2)
    return case


def collect(case, validate):
    data = json.loads((CASES / (str(case) + ".json")).read_text())
    if data["revision"] != fingerprint(SKILL):
        raise ValueError("Skill changed, prepare a new Astra benchmark")
    result = []
    for name in ("native", "skilled"):
        row = data[name]
        if (
            len(row["checks"]) != 6
            or type(row["ms"]) != int
            or type(row["command_count"]) != int
            or len(row["generations"]) != 1
            or row["generations"][0]["model"] != MODEL
        ):
            raise ValueError("Invalid Astra measurement")
        ok = (
            row["status"] == "pass"
            and all(v is True for v in row["checks"])
            and row["tool_choice"] is True
        )
        result.append(
            {
                "name": "show.astra." + name,
                "mode": "model_receipt",
                "ms": row["ms"],
                "status": "pass" if ok else "mismatch",
                "command_count": row["command_count"],
                "generations": [validate(g) for g in row["generations"]],
            }
        )
    return result


if __name__ == "__main__":
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as folder:
        try:
            for name in ("native", "skilled"):
                execute(Path(folder) / name, name == "skilled")
            print(record(Path(folder)))
        except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
            sys.exit(f"Benchmark incomplete ({type(error).__name__})")
