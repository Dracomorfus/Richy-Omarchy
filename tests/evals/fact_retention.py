"""Replay synthetic task histories against a local llama.cpp chat endpoint."""
import argparse
import json
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import tempfile
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
# Columns: task, key, observed value (a dash withdraws it), evidence identifier.
DEV = """lake port 8123 R01
mesa port 9400 R02
lake region east R03
mesa owner Juno R04
lake owner Inez R05
lake limit 27 R06
lake port 8357 R07
mesa region west R08
lake queue Birch R09
mesa reviewer Ora R10
lake limit - R11
lake region north R12
mesa port 9422 R13
lake owner Noor R14"""
DEV_TRUTH = """lake port 8357 R07
mesa port 9422 R13
lake region north R12
lake limit UNKNOWN NONE
mesa owner Juno R04
lake owner Noor R14
lake queue Birch R09
lake reviewer UNKNOWN NONE
mesa region west R08
mesa limit UNKNOWN NONE"""

HELD = """paper width 1536 C01
glass width 720 C02
glass outlet elm C03
paper build copper C04
glass slots 4 C05
paper label swirl C06
glass width 900 C07
paper slots 3 C08
paper build tin C09
glass outlet - C10
glass owner Alix C11
paper width 1280 C12
paper label - C13
glass outlet fir C14
paper slots 5 C15
glass slots - C16"""
HELD_TRUTH = """paper slots 5 C15
glass outlet fir C14
paper width 1280 C12
glass width 900 C07
paper label UNKNOWN NONE
glass slots UNKNOWN NONE
glass owner Alix C11
paper owner UNKNOWN NONE
paper build tin C09
glass build UNKNOWN NONE"""

QUESTIONS = {
    "port": "Which network port should I connect to?",
    "region": "Where is this deployed?",
    "limit": "What is the maximum allowed?",
    "owner": "Who is responsible for this work?",
    "queue": "Which queue receives jobs?",
    "reviewer": "Who reviews this work?",
    "slots": "How many slots are available?",
    "outlet": "Which outlet should I use?",
    "width": "How wide should the canvas be?",
    "label": "What label goes on it?",
    "build": "Which build should I install?",
}

PAIR_GRAMMAR = (r'root ::= "{\"value\":\"" item "\",\"source\":\"" item "\"}"'
                + "\n" + r'item ::= [a-zA-Z0-9_. -]{1,30}')


def inference(url, system, user, limit, grammar=None):
    # Use the model's chat template directly so the grammar applies only to the answer.
    prompt = f"<|system|>\n{system}</s>\n<|user|>\n{user}</s>\n<|assistant|>\n"
    params = {"prompt": prompt, "temperature": 0, "seed": 19, "n_predict": limit,
              "stop": ["</s>", "<|user|>", "<|system|>"]}
    if grammar:
        params["grammar"] = grammar
    req = Request(url + "/completion", data=json.dumps(params).encode(),
                  headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=240) as reply:
        data = json.load(reply)
    return data["content"].strip(), data["tokens_evaluated"]


def rows(block):
    return [line.split() for line in block.splitlines()]


def notes(events):
    return "\n".join(f"{source}: {scope} {key} = {value}" if value != "-" else
                     f"{source}: {scope} {key} withdrawn." for scope, key, value, source in events)


def compact(url, events, repo):
    summary = "(empty)"
    for start in range(0, len(events), 5):
        summary, _ = inference(url, "Write a concise factual handoff for a fresh assistant. Keep current "
                               "values, task names, field names and evidence IDs exactly; replace revised values "
                               "and remove withdrawn ones. The next assistant needs these exact facts.",
                               f"Earlier handoff:\n{summary}\nNew observations:\n{notes(events[start:start+5])}", 150)
        subprocess.run([str(repo / "richy"), "checkpoint", "--goal", "Track the fixture tasks.",
                        "--done", summary or "(empty)", "--next", "Answer current fact questions.",
                        "--evidence", "Synthetic observations in this batch."], capture_output=True, check=True)
        summary = subprocess.check_output([str(repo / "richy"), "status"], text=True)
    return summary


def cli(repo, *args, stdin=None):
    p = subprocess.run([str(repo / "richy"), "state", *args], input=stdin, capture_output=True, text=True)
    if p.returncode and not (args[0] == "get" and p.returncode == 1):
        raise RuntimeError(p.stderr or p.stdout)
    return p.stdout.strip()


def route(url, repo, scope, question, match_names=False):
    if match_names:
        matches = json.loads(cli(repo, "find", scope, question))
        if len(matches) == 1:
            return json.loads(cli(repo, "get", scope, matches[0])), matches[0], 0
    keys = cli(repo, "keys", scope).splitlines()
    options = [*keys, "NO_MATCH"]
    grammar = "root ::= " + " | ".join(map(json.dumps, options))
    selected, tokens = inference(url, "Choose the saved field that answers the question. "
                                 "If none of the fields match, choose NO_MATCH.",
                                 f"Fields: {', '.join(options)}\nQuestion: {question}", 24, grammar)
    if selected not in options:
        raise RuntimeError(f"Unexpected selection: {selected!r}")
    if selected == "NO_MATCH":
        return {"value": "UNKNOWN", "source": "NONE"}, selected, tokens
    return json.loads(cli(repo, "get", scope, selected)), selected, tokens


def check_handoff(repo, scope, key):
    subprocess.run([str(repo / "richy"), "checkpoint", "--task", scope, "--field", key,
                    "--goal", "Resume lookup", "--done", "Recorded evidence", "--next", "Read field",
                    "--evidence", "Synthetic observation"], check=True, capture_output=True)
    handoff = subprocess.check_output([str(repo / "richy"), "status"], text=True)
    pointer = re.search(r"^`\./richy state get ([\w.-]+) ([\w.-]+)`$", handoff, re.MULTILINE)
    if pointer is None:
        raise RuntimeError("The checkpoint did not provide a field pointer.")
    return json.loads(cli(repo, "get", *pointer.groups()))


def evaluate(url, mode, events, truth, repo):
    if mode == "summary":
        context = compact(url, events, repo)
    elif mode == "notes":
        context = notes(events)
    questions = []
    for scope, key, value, source in truth:
        selected = None
        if mode in {"route", "find"}:
            answer, selected, tokens = route(url, repo, scope, QUESTIONS[key], match_names=(mode == "find"))
        else:
            if mode == "scope":
                context = cli(repo, "show", scope)
            elif mode == "key":
                context = cli(repo, "get", scope, key)
            raw, tokens = inference(url, "Use the supplied evidence. Return the current value and source ID "
                                    "exactly. Later revisions replace earlier values. If the requested field "
                                    "is absent or withdrawn, return value UNKNOWN and source NONE.",
                                    f"Evidence:\n{context}\n\nTask: {scope}\nField: {key}\nWhat is the current value and source ID?",
                                    96, PAIR_GRAMMAR)
            try:
                answer = json.loads(raw)
            except ValueError:
                answer = {}
        questions.append({"scope": scope, "key": key, "gold": [value, source],
                          "answer": [answer.get("value"), answer.get("source")], "tokens": tokens})
        if selected is not None:
            questions[-1]["selected"] = selected
    return {"mode": mode, "correct_values": sum(q["gold"][0] == q["answer"][0] for q in questions),
            "exact_with_source": sum(q["gold"] == q["answer"] for q in questions),
            "malformed": sum(q["answer"] == [None, None] for q in questions),
            "total": len(questions), "median_prompt_tokens": statistics.median(q["tokens"] for q in questions),
            "max_prompt_tokens": max(q["tokens"] for q in questions), "questions": questions}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:18172")
    parser.add_argument("--split", choices=["dev", "held"], required=True)
    parser.add_argument("--modes", nargs="+", choices=["summary", "notes", "scope", "key", "route", "find"], required=True)
    parser.add_argument("--stress", action="store_true", help="prepend 120 changes, for state-based modes only")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    events, truth = map(rows, (DEV, DEV_TRUTH) if args.split == "dev" else (HELD, HELD_TRUTH))
    if args.stress:
        if set(args.modes) & {"notes", "summary"}:
            parser.error("use --stress with scope, key, route or find")
        tasks = sorted({row[0] for row in events})
        events = [[tasks[i % len(tasks)], "calibration", f"sample-{i}", f"S{i:03}"] for i in range(120)] + events
        payload = json.dumps({"content": notes(events)}).encode()
        req = Request(args.url + "/tokenize", data=payload, headers={"Content-Type": "application/json"})
        with urlopen(req, timeout=30) as reply:
            print("Chronological evidence tokens:", len(json.load(reply)["tokens"]), flush=True)
    with tempfile.TemporaryDirectory() as directory:
        repo = Path(directory)
        subprocess.run(["git", "init", "-q", repo], check=True)
        shutil.copy2(ROOT / "richy", repo)
        (repo / "_tools").mkdir()
        shutil.copy2(ROOT / "_tools/task_state.py", repo / "_tools")
        if set(args.modes) & {"scope", "key", "route", "find"}:
            for scope, key, value, source in events:
                if value == "-":
                    cli(repo, "forget", scope, key, "--source", source)
                else:
                    cli(repo, "set", scope, key, value, "--source", source)
            for scope, key, value, source in truth:
                record = check_handoff(repo, scope, key)
                expected = (None, None) if value == "UNKNOWN" else (value, source)
                if (record.get("value"), record.get("source")) != expected:
                    raise RuntimeError(f"Stored fact differs from fixture truth for {scope}.{key}")
            print(f"Exact handoff lookups before model queries: {len(truth)}/{len(truth)}", flush=True)
        results = []
        for mode in args.modes:
            result = evaluate(args.url, mode, events, truth, repo)
            results.append(result)
            args.out.write_text(json.dumps(results, indent=2) + "\n")
            print({k: v for k, v in result.items() if k != "questions"}, flush=True)


if __name__ == "__main__":
    main()
