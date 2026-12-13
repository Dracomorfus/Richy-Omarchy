"""One private mobile Chromium instance per preview, without an exposed debugging port."""

import base64
import json
import os
import selectors
import subprocess

from core import (
    HERE,
    ExpectationFailed,
    PhoneError,
    chrome,
    dependencies,
    screenshot,
    web_url,
)


class Browser:
    def __init__(self):
        if not dependencies()["web"]:
            raise PhoneError("Run ./richy phone setup web after installing Chrome or Chromium and Node.js.")
        self.child = subprocess.Popen(
            ["node", HERE / "browser.mjs"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=dict(os.environ, RICHY_BROWSER=chrome()),
        )

    def request(self, action, **params):
        if action in ("new", "go"):
            params["url"] = web_url(params["url"])
        self.child.stdin.write(json.dumps(dict(action=action, **params)).encode() + b"\n")
        self.child.stdin.flush()
        with selectors.DefaultSelector() as selector:
            selector.register(self.child.stdout, selectors.EVENT_READ)
            if not selector.select(40):
                raise PhoneError("Mobile browser timed out.")
        line = self.child.stdout.readline(32 * 1024 * 1024)
        if not line:
            raise PhoneError(
                "Chromium did not start or closed unexpectedly. Check browser and sandbox access."
            )
        result = json.loads(line)
        if result.get("error"):
            if action == "expect-text" and result["error"].startswith("Expected "):
                raise ExpectationFailed(result["error"])
            raise PhoneError(result["error"])
        return base64.b64decode(result.pop("png"), validate=True), result

    def close(self):
        self.child.stdin.close()
        try:
            self.child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.child.kill()
            self.child.wait()
        self.child.stdout.close()


def capture(args):
    web_url(args.url)
    button = getattr(args, "tap_button", None)
    expected = getattr(args, "expect_text", None)
    if any(value is not None and not value.strip() for value in (button, expected)):
        raise PhoneError("Supply a nonempty button name or expected text.")
    browser = Browser()
    try:
        data, meta = browser.request("new", url=args.url, profile=args.profile, landscape=args.landscape)
        if button:
            data, meta = browser.request("tap-button", name=button)
        if expected:
            data, meta = browser.request("expect-text", text=expected)
        result = {
            "engine": "chromium",
            **meta,
            "horizontal_overflow": meta["layout"] > meta["width"] + 1,
            "screenshot": screenshot(data, args.output),
        }
        if button:
            result["tapped"] = True
        if expected:
            result["matched"] = True
        if getattr(args, "check_layout", False):
            result["passed"] = (
                meta["touch"] and meta["viewport"] == meta["width"] and not result["horizontal_overflow"]
            )
        return result
    finally:
        browser.close()
