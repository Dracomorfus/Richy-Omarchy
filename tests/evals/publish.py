"""Isolated Langfuse exporter. Send only test labels, checksums, outcomes and metrics."""
import json
import os
from pathlib import Path
import sys
import time


def connect():
    from langfuse import Langfuse
    env = Path.home() / ".local/share/richy/langfuse.env"
    if not env.is_file() or env.is_symlink() or env.stat().st_uid != os.getuid() or env.stat().st_mode & 0o077:
        raise ValueError("Expected a private Langfuse file owned by this user.")
    config = {}
    for line in env.read_text().splitlines():
        key, _, value = line.removeprefix("export ").partition("=")
        if key in {"LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL"}:
            config[key] = value.strip().strip("'\"")
    if not config["LANGFUSE_BASE_URL"].startswith("https://"):
        raise ValueError("Use HTTPS")
    return Langfuse(public_key=config["LANGFUSE_PUBLIC_KEY"], secret_key=config["LANGFUSE_SECRET_KEY"],
                    base_url=config["LANGFUSE_BASE_URL"], environment="richy-regression", timeout=12)


def pages(endpoint, trace, **fields):
    cursor = None
    while True:
        response = endpoint.get_many(trace_id=trace, limit=100, cursor=cursor, **fields)
        yield from response.data
        if not response.meta.cursor:
            break
        cursor = response.meta.cursor


def observe(client, report):
    spans, scores = {}, {}

    def record(span, parent, name, output):
        spans[span.id] = (parent.id if parent else None, name, output)
        span.update(output=output)

    def score(span, name, passed):
        value = int(passed)
        span.score(name=name, value=value)
        scores[(span.id, name)] = value

    with client.start_as_current_observation(name="richy.regression", as_type="chain",
            input={"run": report["run"], "revision": report["revision"], "baseline": report.get("baseline")}) as root:
        trace = root.trace_id
        for target, group in report["targets"].items():
            cases = group["cases"]
            with client.start_as_current_observation(name=target, as_type="chain",
                    version=group["revision"]) as parent:
                for index, case in enumerate(cases):
                    name = case["name"]
                    with client.start_as_current_observation(name=name, as_type="evaluator",
                            input={"order": index, "mode": case["mode"]}) as child:
                        for order, generation in enumerate(case.get("generations", [])):
                            with client.start_as_current_observation(name="model", as_type="generation",
                                    input={"order": order}, **generation) as model:
                                record(model, child, "model", generation["usage_details"])
                        for order, call in enumerate(case.get("calls", [])):
                            with client.start_as_current_observation(name=call["name"], as_type="tool",
                                    input={"order": order}) as operation:
                                record(operation, child, call["name"], {"status": call["status"], "ms": call["ms"]})
                        output = {k: case[k] for k in ("status", "ms", "listing_count", "related",
                                                       "source", "model_usage", "workspace", "focus_unchanged",
                                                       "command_count") if k in case}
                        record(child, parent, name, output)
                        score(child, "case_pass", case["status"] == "pass")
                        for metric in ("tool_choice", "arguments"):
                            if metric in case:
                                score(child, metric, case[metric])
                passed = sum(case["status"] == "pass" for case in cases)
                record(parent, root, target, {"passed": passed, "total": len(cases)})
                score(parent, "target_pass", passed == len(cases))
        record(root, None, "richy.regression", {"passed": report["passed"], "targets": len(report["targets"])})
        score(root, "regression_pass", report["passed"])
    client.flush()
    return trace, spans, scores


def readback(client, trace):
    spans = {}
    for s in pages(client.api.observations, trace, fields="core,basic,io"):
        output = json.loads(s.output) if isinstance(s.output, str) else s.output
        spans[s.id] = (s.parent_observation_id, s.name, output)
    scores = {(s.subject.id, s.name): s.value for s in pages(client.api.scores, trace, fields="subject")
              if s.subject and s.subject.kind == "observation"}
    return spans, scores


def deliver(client, report):
    trace, spans, scores = observe(client, report)
    result = {"verified": False, "id": trace, "url": client.get_trace_url(trace_id=trace)}
    for delay in (1, 2, 4, 8, 12, 18):
        time.sleep(delay)
        try:
            remote, actual = readback(client, trace)
        except Exception as exc:
            result["error"] = type(exc).__name__
            if getattr(exc, "status_code", None) in {400, 401, 403}:
                return result
            continue
        result.pop("error", None)
        result.update(observations=len(remote), scores=len(actual))
        if spans == remote and scores == actual:
            result["verified"] = True
            return result
        result.update(expected_observations=len(spans), expected_scores=len(scores))
    result.setdefault("error", "Langfuse did not confirm all observation parents, names, outputs and scores.")
    return result


if __name__ == "__main__":
    try:
        probe = sys.argv[1:] == ["--check"]
        data = None if probe else json.load(sys.stdin)
        client = connect()
        try:
            receipt = {"verified": client.auth_check()} if probe else deliver(client, data)
        finally:
            client.shutdown()
    except Exception as error:
        receipt = {"verified": False, "error": type(error).__name__}
    print(json.dumps(receipt))
