"""Bounded public reads through Richy's local-only API Anything client."""
import argparse
from contextlib import nullcontext
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from urllib.parse import quote, urlsplit

if __package__:
    from . import browser
    from .search import grade as grade_market, FIELDS
else:
    import browser
    from search import grade as grade_market, FIELDS

HERE = Path(__file__).resolve().parent
CACHE = HERE.parents[1] / ".richy-runtime/marketplace"
OPS = {("reddit", "search"): "search", ("reddit", "feed"): "listPosts",
       ("instagram", "profile"): "getProfile", ("instagram", "posts"): "getPosts"}
SAMPLES = {
    "search": [{"query": q} for q in ("linux kernel", "rust async", "python programming")],
    "listPosts": [dict(sub="python", sort="hot", t="day"), dict(sub="rust", sort="top", t="week"),
                  dict(sub="linux", sort="new", t="month")],
    "getProfile": [{"username": u} for u in ("nasa", "natgeo", "instagram")],
    "getPosts": [{"username": u} for u in ("nasa", "natgeo", "instagram")],
}


def operation(site, action, args):
    if site == "marketplace":
        recipe = json.loads((HERE / "recipe.json").read_text())
        response = dict(format="embedded", embedded={"regex": recipe["embedded"]},
                        extract=recipe["extract"], pick=recipe["pick"])
    else:
        name = OPS[site, action]
        path = HERE / "node_modules/api-anything/sites" / (site + ".json")
        spec = next(s for s in json.loads(path.read_text())["operations"] if s["name"] == name)
        if spec["request"]["method"] != "GET" or not spec["readOnly"]:
            raise ValueError("Only public GET operations are permitted")
        examples = SAMPLES[name]
        recipe = dict(site=f"richy-{site}-{action}", op=name, trigger=spec["trigger"]["url"],
                      intent=spec["description"], args=examples[0], args2=examples[1], args3=examples[2], fresh=True)
        response = spec["response"]
        for key in ("html", "pick", "extract", "embedded"):
            if key in response:
                recipe[key] = response[key]["regex"] if key == "embedded" else response[key]
    url = recipe["trigger"].format(**{k: quote(v, safe="") for k, v in args.items()})
    return recipe, response, url


def records(data):
    if isinstance(data, dict) and isinstance(data.get("columns"), list) and isinstance(data.get("rows"), list):
        cols = data["columns"]
        if not all(isinstance(c, str) for c in cols) or len(set(cols)) != len(cols):
            return None
        if not all(isinstance(row, list) and len(row) == len(cols) for row in data["rows"]):
            return None
        return [dict(zip(cols, row)) for row in data["rows"]]
    if isinstance(data, list) and all(isinstance(x, dict) for x in data):
        return data
    return None


def grade(site, action, args, result):
    if not isinstance(result, dict) or result.get("ok") is not True or result.get("wall"):
        reason, _ = grade_market(result)
        if isinstance(result, dict) and result.get("class") in ("input", "auth", "rate_limited"):
            reason = result["class"]
        return reason, []
    data = result.get("data")
    if site == "instagram" and action == "profile":
        if not isinstance(data, dict) or str(data.get("username", "")).lower() != args["username"]:
            return "wrong_profile", []
        if data.get("is_private") is not False:
            return "private_or_unverified", []
        return "pass", [{k: data.get(k) for k in ("username", "full_name", "biography",
                                                    "follower_count", "following_count", "is_verified")} |
                        {"url": f"https://www.instagram.com/{args['username']}/"}]
    rows = records(data)
    if rows is None:
        return "schema_changed", []
    if not rows:
        return "unverified_empty", []
    if site == "marketplace":
        table = {"columns": FIELDS, "rows": [[r.get(c) for c in FIELDS] for r in rows]}
        return grade_market({"ok": True, "data": table})
    posts = []
    seen = set()
    for row in rows:
        if site == "reddit":
            link = row.get("permalink") or row.get("url")
            title = row.get("title")
            sub = row.get("subreddit")
            if not all(isinstance(s, str) and s.strip() for s in (link, title, sub)):
                return "incomplete", []
            if link.startswith("/r/"):
                link = "https://www.reddit.com" + link
            parsed = urlsplit(link)
            if (parsed.scheme != "https" or parsed.netloc not in ("www.reddit.com", "reddit.com")
                    or "/comments/" not in parsed.path):
                return "unexpected_link", []
            if action == "feed" and sub.lower().removeprefix("r/") != args["sub"].lower():
                return "wrong_subreddit", []
            path = re.fullmatch(r"/r/(\w+)/comments/\w+(?:/[^/]*)?/?", parsed.path, re.ASCII)
            if not path or path[1].lower() != sub.lower().removeprefix("r/"):
                return "unexpected_link", []
            link = "https://www.reddit.com" + parsed.path
            post = {"title": title, "subreddit": sub, "url": link, "posted": row.get("posted"),
                    "votes": row.get("votes", row.get("score")), "comments": row.get("comments")}
        else:
            code = row.get("node.code")
            if not isinstance(code, str) or not re.fullmatch(r"[\w-]{3,50}", code, re.ASCII):
                return "incomplete", []
            post = {"url": f"https://www.instagram.com/p/{code}/",
                    "caption": row.get("node.caption.text"), "alt": row.get("node.accessibility_caption"),
                    "type": row.get("node.product_type")}
        if post["url"] in seen:
            return "duplicate", []
        seen.add(post["url"])
        posts.append(post)
    return "pass", posts


def invoke(payload, tmp, use_browser):
    evidence = {}
    env = {"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8", "HOME": tmp,
           "API_ANYTHING_HOME": tmp, "API_ANYTHING_BROWSER": browser.CHROME,
           "API_ANYTHING_PLAINTEXT": "1"}
    try:
        dedicated = (payload["browse"] and not payload.get("learn") and urlsplit(payload["url"]).netloc == "www.reddit.com"
                     and browser.REDDIT.is_dir())
        if dedicated:
            session = browser.reddit_reader(env, evidence)
        else:
            session = browser.chrome(evidence) if use_browser else nullcontext()
        with session as endpoint:
            if endpoint:
                env["API_ANYTHING_CDP"] = endpoint
            proc = subprocess.run(["/usr/bin/node", HERE / "client.mjs"], input=json.dumps(payload),
                                  text=True, env=env, cwd=HERE, capture_output=True, timeout=130)
            result = json.loads(proc.stdout) if proc.returncode == 0 else None
            if dedicated and result:
                if result.get("workspace") == 3:
                    evidence.update(workspace=3, browser="Google Chrome", profile="reddit")
                elif result.get("ok"):
                    raise browser.Unavailable("missing_placement_evidence")
    except browser.Unavailable as error:
        return {"ok": False, "class": "unavailable", "reason": str(error)}, evidence
    except subprocess.TimeoutExpired:
        return {"ok": False, "class": "timeout"}, evidence
    except (OSError, ValueError):
        return {"ok": False, "class": "transport_error"}, evidence
    return result, evidence


def read(site, action, args, *, refresh=False, browse=False):
    if not (HERE / "node_modules/api-anything/dist/cli.js").is_file():
        return {"status": "unavailable", "hint": "Run npm ci --ignore-scripts --prefix _tools/marketplace"}
    recipe, response, url = operation(site, action, args)
    if site == "reddit" and not refresh and browser.REDDIT.is_dir():
        browse = True
    CACHE.mkdir(mode=0o700, parents=True, exist_ok=True)
    seed = (HERE / "recipe.json").read_bytes() if site == "marketplace" else json.dumps(recipe).encode()
    cached = CACHE / (sha256(seed + (HERE / "package-lock.json").read_bytes()).hexdigest() + ".json")
    learn = not browse and (refresh or (site == "marketplace" and not cached.is_file()))
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        spec = Path(tmp) / "sites" / (recipe["site"] + ".json")
        if cached.is_file() and not learn:
            spec.parent.mkdir()
            shutil.copyfile(cached, spec)
            if browse:
                response = next(o["response"] for o in json.loads(spec.read_text())["operations"]
                                if o["name"] == recipe["op"])
        name = recipe["site"] if learn or spec.exists() else site
        payload = dict(site=name, op=recipe["op"], recipe=recipe, learn=learn,
                       args=args, browse=browse, url=url, response=response)
        result, evidence = invoke(payload, tmp, learn or browse)
        attempts = (result or {}).get("attempts", [])
        status, items = grade(site, action, args, result)
        route = "browser" if browse else "learn" if learn else "api"
        if not browse and not learn and status in {"failed", "drift", "schema_changed", "incomplete"}:
            fallback, evidence = invoke(payload | {"browse": True}, tmp, True)
            status, items = grade(site, action, args, fallback)
            result = fallback
            attempts += (fallback or {}).get("attempts", [])
            route = "browser"
        if evidence.get("focus_unchanged") is False:
            status, items = "focus_changed", []
        if status == "pass" and learn:
            if not spec.is_file():
                return {"status": "missing_operation"}
            os.replace(spec, cached)
        output = dict(status=status, attempts=attempts, route=route, source=url)
        if evidence:
            output["desktop"] = evidence
        if (result or {}).get("reason"):
            output["reason"] = result["reason"]
        if site == "reddit" and status == "blocked":
            output["hint"] = "Use ./richy reddit verify on hidden workspace 3 and close that window after verification."
        if site == "marketplace":
            output.update(region="Chicago area", listings=items)
        elif action == "profile":
            output["profile"] = items[0] if items else None
        else:
            output["posts"] = items
        return output


def arguments(parser, site, argv):
    if site != "marketplace":
        parser.add_argument("action", choices=[a for s, a in OPS if s == site])
    parser.add_argument("value", help="search terms, subreddit, or Instagram handle")
    if site == "reddit":
        parser.add_argument("--sort", choices=("hot", "new", "top", "rising"))
        parser.add_argument("--time", choices=("hour", "day", "week", "month", "year", "all"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--refresh", action="store_true", help="learn and verify a local operation in Chrome")
    mode.add_argument("--browse", action="store_true", help="read the public page in background Chrome on workspace 3")
    a = parser.parse_args(argv)
    value = a.value.strip()
    if not value or len(value) > 180 or not value.isprintable():
        parser.error("Use 1 to 180 printable characters")
    action = getattr(a, "action", "search")
    if site == "instagram":
        handle = value.removeprefix("@").lower()
        if not re.fullmatch(r"[a-z0-9_][a-z0-9._]{0,29}", handle) or ".." in handle or handle.endswith("."):
            parser.error("Expected an Instagram handle")
        params = dict(username=handle)
    elif action == "feed":
        sub = value.removeprefix("r/").lower()
        if not re.fullmatch(r"[a-z0-9_]{2,21}", sub):
            parser.error("Expected a subreddit name")
        if a.time and a.sort != "top":
            parser.error("--time requires --sort top")
        params = dict(sub=sub, sort=a.sort or "hot", t=a.time or "day")
    else:
        if site == "reddit" and (a.sort or a.time):
            parser.error("Sort and time filters are for subreddit feeds")
        params = dict(query=value)
    return action, params, a.refresh, a.browse


def main(site, argv):
    os.umask(0o077)
    parser = argparse.ArgumentParser(prog="richy " + site, description=__doc__)
    if site == "reddit":
        parser.epilog = "Use richy reddit verify to open the dedicated human verification window on workspace 3."
        if argv == ["verify"]:
            try:
                answer = browser.verify_reddit()
            except browser.Unavailable as exc:
                answer = dict(status="unavailable", reason=str(exc))
            except (OSError, ValueError, subprocess.TimeoutExpired):
                answer = dict(status="unavailable", reason="desktop_or_profile_unavailable")
            print(json.dumps(answer))
            return 0 if answer["status"] == "awaiting_verification" else 1
    action, params, refresh, browse = arguments(parser, site, argv)
    answer = read(site, action, params, refresh=refresh, browse=browse)
    print(json.dumps(answer, ensure_ascii=False))
    return 0 if answer["status"] == "pass" else 1


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1], sys.argv[2:]))
