"""Exercise a small model writing real task state from new, individually sourced observations."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

from fact_retention import ROOT, cli, inference

# Task and source are observation metadata visible to the worker. Truth is scored separately.
OBSERVATIONS = [
    ("iris", "B01", "The canvas width measured 1440 pixels."),
    ("reed", "B02", "The canvas width measured 900 pixels."),
    ("iris", "B03", "Rosa owns this task."),
    ("iris", "B04", "The canvas width now measures 1280 pixels."),
    ("reed", "B05", "The width measurement was withdrawn. Its current value is unknown."),
    ("iris", "B06", "Uma has taken over responsibility for the task from Rosa."),
]
TRUTH = [("iris", "width", "1280", "B04"), ("iris", "owner", "Uma", "B06"),
         ("reed", "width", None, None), ("reed", "owner", None, None)]
EXPECTED_WRITES = [("width", "1440"), ("width", "900"), ("owner", "Rosa"),
                   ("width", "1280"), ("width", None), ("owner", "Uma")]
# The second arm has structured source outputs alongside the same observations.
TOOL_OUTPUTS = [{"current": 1440}, {"current": 900}, {"current": "Rosa"}, {"current": 1280},
                {"retracted": True}, {"current": "Uma"}]
GRAMMAR = r'''root ::= "{\"field\":\"" ("width" | "owner") "\",\"value\":" (text | "null") "}"
text ::= "\"" [a-zA-Z0-9 -]{1,16} "\""'''


def check(repo, prefix=""):
    answers = []
    for task, key, value, source in TRUTH:
        record = json.loads(cli(repo, "get", prefix + task, key))
        answers.append({"task": task, "key": key, "gold": [value, source],
                        "answer": [record.get("value"), record.get("source")]})
    return answers


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:18172")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    actions = []
    with tempfile.TemporaryDirectory() as directory:
        repo = Path(directory)
        shutil.copy2(ROOT / "richy", repo)
        (repo / "_tools").mkdir()
        shutil.copy2(ROOT / "_tools/task_state.py", repo / "_tools")
        for (task, source, observation), output in zip(OBSERVATIONS, TOOL_OUTPUTS, strict=True):
            raw, tokens = inference(args.url, "Save the observation as one field. For width copy just "
                                    "the current pixel count. For owner copy just the current person's name. "
                                    "Use null for a withdrawn value.",
                                    f"Task: {task}\nObservation: {observation}", 64, GRAMMAR)
            action = json.loads(raw)
            value = action["value"]
            if value is None:
                cli(repo, "forget", task, action["field"], "--source", source)
            else:
                cli(repo, "set", task, action["field"], value, "--source", source)
            if output.get("retracted") is True:
                cli(repo, "forget", "tool-" + task, action["field"], "--source", source)
            else:
                cli(repo, "capture", "tool-" + task, action["field"], "current", "--source", source,
                    stdin=json.dumps(output))
            actions.append({"task": task, "source": source, "action": action, "tokens": tokens})
        answers = check(repo)
        tool_answers = check(repo, prefix="tool-")
    score = sum(row["gold"] == row["answer"] for row in answers)
    writes = sum((a["action"]["field"], a["action"]["value"]) == expected
                 for a, expected in zip(actions, EXPECTED_WRITES, strict=True))
    result = {"exact": score, "total": len(answers), "exact_writes": writes,
              "exact_from_tool": sum(row["gold"] == row["answer"] for row in tool_answers),
              "actions": actions, "questions": answers, "tool_questions": tool_answers}
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print(f"Model-authored state: {score}/{len(answers)} exact final records", flush=True)
    print(f"Same selected fields with structured tool outputs: {result['exact_from_tool']}/{len(answers)}", flush=True)


if __name__ == "__main__":
    main()
