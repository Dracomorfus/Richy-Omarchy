"""Package-scoped Android controls. Never save the raw UI hierarchy."""

import re
from xml.etree import ElementTree

import android
from core import ExpectationFailed, PhoneError


def window(package):
    displays = android.display_state()
    if not android.focused(displays, package):
        raise PhoneError("Expected app is not in focus. Inspect the device before acting.")
    return next(line.strip() for line in displays.splitlines() if "mCurrentFocus=" in line)


def parse(dump, package):
    xml, end, _ = dump.partition("</hierarchy>")
    try:
        root = ElementTree.fromstring(xml + end)
    except ElementTree.ParseError as exc:
        raise PhoneError("Incomplete Android control tree. Check the screen.") from exc
    if not end or root.tag != "hierarchy":
        raise PhoneError("Android returned no control tree.")
    found = []

    def visit(node, clickable=False, enabled=True):
        if (
            node.get("package") != package
            or node.get("password") == "true"
            or node.get("visible-to-user") == "false"
        ):
            return
        kind = node.get("class", "").rsplit(".", 1)[-1]
        editable = kind.endswith(("EditText", "AutoCompleteTextView")) or node.get("editable") == "true"
        enabled = enabled and node.get("enabled") == "true"
        own_click = node.get("clickable") == "true"
        clickable = enabled and (clickable or own_click)
        bounds = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
        # Editable content can include private input. Keep only control metadata.
        label = "" if editable else (node.get("text") or node.get("content-desc") or "").strip()
        resource = node.get("resource-id", "")
        scrollable = node.get("scrollable") == "true"
        if bounds and (label or resource or own_click or scrollable or editable):
            x, y, right, bottom = map(int, bounds.groups())
            if x < right <= 8192 and y < bottom <= 8192:
                found.append(
                    {
                        "label": label,
                        "id": resource,
                        "kind": kind,
                        "bounds": [x, y, right, bottom],
                        "actionable": clickable,
                        "enabled": enabled,
                        "focused": node.get("focused") == "true",
                        "editable": editable,
                        "scrollable": scrollable,
                    }
                )
        if not editable:
            for child in node:
                visit(child, clickable, enabled)

    for node in root:
        visit(node)
    if not found:
        raise PhoneError("No accessible controls for this package. Check a screenshot.")
    return found


def operate(action, package, label=None, resource=None, text=None):
    current = android.ready()
    before = window(package)
    # A transition can interrupt UI Automator. Retry only the read on the same window.
    for _ in range(2):
        dump = android.adb("exec-out", "uiautomator", "dump", "/dev/tty", timeout=25)
        if window(package) != before:
            raise PhoneError("Android window changed during inspection. Inspect again.")
        if "</hierarchy>" in dump:
            break
    controls = parse(dump, package)
    evidence = dict(current, foreground=package)
    if action == "inspect":
        return dict(evidence, controls=controls)
    if bool(label) == bool(resource):
        raise PhoneError("Choose one exact nonempty label or resource ID.")
    key, value = ("label", label) if label else ("id", resource)
    matches = [item for item in controls if item[key] == value]
    if len(matches) != 1:
        if action == "expect" and not matches:
            raise ExpectationFailed("Expected Android control was absent from the visible app.")
        raise PhoneError(f"Found {len(matches)} matching controls. Inspect and choose one unique target.")
    target = matches[0]
    if action == "expect":
        return dict(evidence, matched=True, enabled=target["enabled"])
    if action == "select":
        if not target["actionable"]:
            raise PhoneError("The matching control is disabled or has no click action.")
        x, y, right, bottom = target["bounds"]
        android.input_event("tap", [(x + right) // 2, (y + bottom) // 2])
    elif action == "type":
        if not (target["focused"] and target["editable"] and target["enabled"]):
            raise PhoneError("Select the intended editable control first and verify focus.")
        android.enter_text(text)
    else:
        raise PhoneError("Unsupported control action.")
    return dict(evidence, sent=action)
