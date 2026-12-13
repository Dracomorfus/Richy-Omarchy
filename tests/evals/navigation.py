"""A real, host-checked Richy Navigation case for the dedicated Windows tester."""
import hashlib
import json
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
from uuid import UUID

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / ".agents/skills/richy-navigation/SKILL.md"


def task():
    return "navigation-" + hashlib.sha256(SKILL.read_bytes()).hexdigest()[:16]


def prepare():
    marker = "Richy-" + secrets.token_hex(6)
    with tempfile.TemporaryDirectory() as folder:
        fixture = Path(folder) / "fixture.txt"
        fixture.write_text(marker, encoding="utf-8")
        steps = (
            "Exercise only this synthetic UI case in the signed-in Windows guest. "
            "This case includes Richy.cmd. Use the local helper on your own new Explorer window. "
            "Request normal automatic review for the desktop operation including both local helper "
            "calls. Run them on the same interactive desktop as the new Explorer window. Identify "
            "the new HWND by matching its exact folder in Shell.Application.Windows(). Wait for "
            "the new window to be visible and focused. Poll .\\Richy.cmd windows for that numeric "
            "WindowId for up to 15 seconds. Match the handle, never the process ID or guessed title. "
            "Read the JSON in PowerShell without emitting unrelated titles. If that WindowId is "
            "missing, report the helper exit code and whether it returned any rows, without private "
            "data. If present, run .\\Richy.cmd controls -WindowId NUMBER against the same HWND "
            "under the same reviewed desktop access. Confirm the exact "
            "directory and record whether the helper returned controls in actions. Never report "
            "other window titles. Use native Windows accessibility "
            "for the case windows. Request approval through the normal sandbox reviewer "
            "for the bounded desktop check. If denied, report blocked and stop. "
            "Do not change permissions or use existing user windows. "
            "Open a new File Explorer window at this case's directory, identify it by that "
            "exact directory and verify focus. Use Alt+D and the absolute path to this "
            "case's fixture.txt, and open it "
            "in Notepad. Verify focus and read the displayed line via the visible editor or "
            "its accessibility control for that document only. Report just that line as observation. Use the phrase Richy.cmd controls passed in actions only if the helper returned visible "
            "controls for the new Explorer window. If the helper failed, report the error and fail. Describe the "
            "Explorer route, Notepad and how you verified the displayed text in actions. "
            "Do not read fixture contents from disk. Close only your test document and your "
            "new Explorer window. Do not change default apps. The general guide below "
            "applies within that scope.\n\n" + SKILL.read_text()
        )
        return subprocess.call([ROOT / "richy", "test-use", "send", "--task", task(),
                                "--steps", steps, "--fixture", fixture, "--expect", marker])


def classify(case, receipt, result):
    if (receipt.get("task") != task() or result.get("task") != task()
            or result.get("case_id") != case
            or not re.fullmatch(r"Richy-[0-9a-f]{12}", receipt.get("expected") or "")):
        return "unverified"
    if result.get("status") in {"pending", "blocked", "fail"}:
        return result["status"]
    if result.get("status") != "pass" or result.get("observation") != receipt["expected"]:
        return "fail"
    actions = " ".join(result.get("actions", [])).lower()
    if not all(x in actions for x in ("explorer", "notepad", "richy.cmd controls passed")):
        return "unverified"
    return "pass"


def collect(case):
    case = str(UUID(str(case)))
    receipt = json.loads((ROOT / ".richy-runtime/by-use" / (case + ".json")).read_text())
    proc = subprocess.run([ROOT / "richy", "test-use", "collect", case],
                          capture_output=True, timeout=10)
    if not proc.stdout:
        return "unverified"
    result = classify(case, receipt, json.loads(proc.stdout))
    return "unverified" if proc.returncode and result == "pass" else result
