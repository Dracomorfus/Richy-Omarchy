"""Send a bounded usability case to the Windows testing agent and collect its observation."""
import argparse
import json
import os
from pathlib import Path
import shutil
import time
import tempfile
from uuid import UUID, uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SHARE = Path.home() / "Windows/RichyUseTests"
RECEIPTS = ROOT / ".richy-runtime/by-use"


def send(args):
    case = str(uuid4())
    SHARE.mkdir(parents=True, exist_ok=True)
    RECEIPTS.mkdir(mode=0o700, parents=True, exist_ok=True)
    launcher = SHARE / "start.cmd"
    runner = (HERE / "start.cmd").read_bytes()
    if not launcher.exists() or launcher.read_bytes() != runner:
        with tempfile.NamedTemporaryFile(dir=SHARE, delete=False) as out:
            out.write(runner)
        try:
            os.replace(out.name, launcher)
        finally:
            Path(out.name).unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(dir=SHARE) as tmp:
        stage = Path(tmp) / case
        stage.mkdir()
        if args.fixture:
            shutil.copyfile(args.fixture, stage / "fixture.txt")
        for name in ("test.cmd", "AGENTS.md", "result-schema.json"):
            shutil.copyfile(HERE / name, stage / name)
        shutil.copyfile(ROOT / "_tools/windows/guest/Richy.cmd", stage / "Richy.cmd")
        (stage / "request.txt").write_text(
            f"Windows usability case {case} for {args.task}.\n{args.steps}\n"
            "Return the case ID, the status, the exact observation from the visible app and the actions used. "
            "For a blocked check give the specific blocker.\n", encoding="utf-8")
        (RECEIPTS / (case + ".json")).write_text(json.dumps({"task": args.task, "expected": args.expect}))
        os.rename(stage, SHARE / case)
    print(json.dumps({"case_id": case, "task": args.task, "guest_entry": rf"\\host.lan\Data\RichyUseTests\start.cmd {case}", "mapped_entry": rf"Z:\RichyUseTests\start.cmd {case}"}))


def collect(args):
    case = str(UUID(args.case))
    receipt = json.loads((RECEIPTS / (case + ".json")).read_text())
    folder = SHARE / case
    unavailable = SHARE / (case + ".unavailable")
    deadline = time.monotonic() + args.wait
    while not any(p.is_file() for p in (folder / "result.json", folder / "blocked.txt", unavailable)) and time.monotonic() < deadline:
        time.sleep(min(1, max(0, deadline - time.monotonic())))
    if (folder / "result.json").is_file():
        result = json.loads((folder / "result.json").read_text(encoding="utf-8-sig"))
        if (not isinstance(result, dict) or result.get("case_id") != case or result.get("status") not in ("pass", "fail", "blocked")
                or not isinstance(result.get("observation"), str)
                or (result["status"] != "blocked" and not result["observation"].strip())
                or not isinstance(result.get("actions"), list) or not result["actions"]
                or not all(isinstance(x, str) and x.strip() for x in result["actions"])):
            raise ValueError("Guest result has a mismatched ID or incomplete evidence.")
        if receipt["expected"] is not None and result["status"] == "pass" and result["observation"] != receipt["expected"]:
            result["status"] = "fail"
            result["reason"] = "Observed value differs from the host acceptance value."
    elif (folder / "blocked.txt").is_file():
        result = {"case_id": case, "status": "blocked", "reason": (folder / "blocked.txt").read_text().strip()}
    elif unavailable.is_file():
        result = {"case_id": case, "status": "blocked", "reason": unavailable.read_text().strip()}
    else:
        result = {"case_id": case, "status": "pending",
                  "phase": "running" if (folder / "started.txt").is_file() else (
                      "accepted" if (SHARE / (case + ".accepted")).is_file() else "awaiting guest launch")}
    print(json.dumps({"task": receipt["task"], **result}, ensure_ascii=False))
    return {"pass": 0, "fail": 1, "blocked": 2, "pending": 3}[result["status"]]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="richy test-use", description=__doc__)
    cmd = parser.add_subparsers(dest="action", required=True)
    new = cmd.add_parser("send")
    new.add_argument("--task", required=True)
    new.add_argument("--steps", required=True)
    new.add_argument("--fixture", type=Path)
    new.add_argument("--expect", help="optional exact host-only acceptance value")
    collect_cmd = cmd.add_parser("collect")
    collect_cmd.add_argument("case")
    collect_cmd.add_argument("--wait", type=int, default=0, help="wait up to this many seconds for a result")
    a = parser.parse_args()
    try:
        raise SystemExit(send(a) if a.action == "send" else collect(a))
    except (KeyError, ValueError, OSError) as exc:
        parser.exit(2, f"Windows usability case: {exc}\n")
