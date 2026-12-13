"""Offline figures and self-contained interactive views. No remote scripts or fonts."""

import csv
import json
import math
import re
import textwrap
from html import escape as esc
from pathlib import Path
from uuid import UUID, uuid4

RUNTIME = Path(__file__).resolve().parents[2] / ".richy-runtime"
INK, MUTED, CYAN, CORAL = "#112d3a", "#48606a", "#007a73", "#bc4729"
PAPER, RULE = "#faf8f2", "#d8e1dd"


def clean(value, n=100):
    label = str(value).strip()
    if not label or not label.isprintable() or len(label) > n:
        raise ValueError(f"Use printable labels of 1 to {n} characters")
    return label


def number(x):
    return (
        f"{x:,.6g}" if abs(x) >= 1e10 or (x and abs(x) < 0.001) else f"{x:,.6f}".rstrip("0").rstrip(".")
    )


def read_csv(path, label=None, value=None):
    if not path.is_file() or path.stat().st_size > 2_000_000:
        raise ValueError("Use a CSV under 2 MB")
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        cols = reader.fieldnames or []
        if len(cols) < 2 or len(set(cols)) != len(cols) or any(not col.strip() for col in cols):
            raise ValueError("Expected unique CSV column names")
        if len(cols) > 2 and (not label or not value):
            raise ValueError("Choose --label and --value for files with more than two columns")
        label, value = label or cols[0], value or cols[1]
        if value == label or {label, value} - set(cols):
            raise ValueError("Choose two different existing columns")
        rows = []
        for record in reader:
            if None in record or None in record.values():
                raise ValueError("Inconsistent CSV row")
            try:
                amount = float(record[value])
            except ValueError:
                raise ValueError("Expected a numeric value in every row") from None
            if not math.isfinite(amount) or abs(amount) > 1e100:
                raise ValueError("Use finite numbers up to 1e100")
            rows.append((clean(record[label], 42), amount))
            if len(rows) > 60:
                raise ValueError("Summarize to at most 60 rows first")
    if not rows or len({r[0] for r in rows}) != len(rows):
        raise ValueError("Use distinct labels and at least one data row")
    return clean(label, 48), clean(value, 32), rows


def text(x, y, s, size=25, color=INK, weight=500, anchor="start", maxwidth=None):
    # Conservative estimate keeps long labels inside their column.
    width = sum(1 if ord(c) > 255 or c in "MW@" else 0.6 for c in str(s)) * size
    fit = (
        f' textLength="{maxwidth}" lengthAdjust="spacingAndGlyphs"'
        if maxwidth and width > maxwidth
        else ""
    )
    return (
        f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" '
        f'fill="{color}" text-anchor="{anchor}"{fit}>{esc(str(s))}</text>'
    )


def rect(x, y, w, h, color, r=0):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{color}"/>'


def figure(title, kicker, desc, items, height, footer):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1440" height="{height}" '
        f'viewBox="0 0 1440 {height}" role="img" font-family="Adwaita Sans, sans-serif">'
        f"<title>{esc(title)}</title><desc>{esc(desc)}</desc>"
        + rect(0, 0, 1440, height, PAPER)
        + rect(0, 0, 1440, 10, CYAN)
        + rect(72, 61, 14, 14, CORAL, 7)
        + text(101, 77, kicker.upper(), 21, CYAN, 750, maxwidth=950)
        + text(1365, 77, "RICHY    /    VIEW", 20, MUTED, 650, "end")
        + text(70, 159, title, 53, INK, 730, maxwidth=1290)
        + rect(72, 198, 1295, 2, RULE)
        + "".join(items)
        + rect(72, height - 85, 1295, 2, RULE)
        + text(72, height - 37, footer, 22, MUTED, 500, maxwidth=1295)
        + "</svg>"
    )


def chart(title, unit, rows, kind="bars", note=""):
    values = [v for _, v in rows]
    n = len(values)
    high, low = max(values), min(values)
    peak = values.index(high)
    if kind == "share":
        total = math.fsum(values)
        if low < 0 or total <= 0:
            raise ValueError("Shares require nonnegative values with a positive total")
        rows = [(name, value / total * 100) for name, value in rows]
        values = [v for _, v in rows]
        low, high = 0, 100
    desc = ", ".join(f"{k} {number(v)}" for k, v in rows)
    art = []
    if kind == "line":
        if n < 2:
            raise ValueError("Line charts need at least two observations")
        height = 900
        spread = high - low or (abs(high) or 1)
        floor, ceiling = low - spread * 0.1, high + spread * 0.1
        points = [
            (210 + 1080 * i / (n - 1), 685 - (v - floor) / (ceiling - floor) * 414)
            for i, v in enumerate(values)
        ]
        for i in range(5):
            y = 685 - i * 103.5
            art += [
                rect(208, y, 1087, 2, RULE),
                text(184, y + 8, number(floor + (ceiling - floor) * i / 4), 22, MUTED, 500, "end", 135),
            ]
        path = " ".join(f"{x},{y}" for x, y in points)
        art.append(
            f'<polyline points="{path}" fill="none" stroke="{CYAN}" stroke-width="6" stroke-linejoin="round"/>'
        )
        for i, (x, y) in enumerate(points):
            featured = i == peak or i == n - 1
            art.append(
                f'<circle cx="{x}" cy="{y}" r="{9 if featured else 5}" fill="{CORAL if featured else CYAN}"/>'
            )
            if i == peak or (i == n - 1 and n - 1 - peak > (n - 1) / 6):
                art.append(text(x, y - 22, number(values[i]), 25, CORAL, 700, "middle", 150))
            if i in {round(j * (n - 1) / min(n - 1, 5)) for j in range(min(n, 6))}:
                art.append(text(x, 751, rows[i][0], 22, MUTED, 500, "middle", 194))
        caption = f"First {number(values[0])}     /     Last {number(values[-1])}     /     Change {number(values[-1] - values[0])}"
    else:
        stride = max(50, min(98, 450 // n))
        height = 350 + n * stride
        left, right = min(0, low), max(0, high)
        scale = 718 / (right - left or 1)
        zero = 422 - left * scale
        for i, (label, value) in enumerate(rows):
            y = 235 + stride * (i + 0.5)
            end = zero + value * scale
            color = CORAL if value < 0 else CYAN
            shown = f"{value:.1f}%" if kind == "share" else number(value)
            art += [
                text(72, y + 8, label, 26, INK, 650 if i == peak else 500, maxwidth=325),
                rect(422, y - 13, 718, 26, "#e5eae5", 5),
                rect(min(zero, end), y - 13, abs(end - zero), 26, color, 4),
                text(1364, y + 9, shown, 27, color, 720, "end", 202),
            ]
        art.append(rect(zero - 1, 240, 2, n * stride - 10, MUTED))
        caption = (
            f"Total   {number(total)} {unit}"
            if kind == "share"
            else f"Highest   {rows[peak][0]}   ·   {number(high)} {unit}     /     {n} observations"
        )
    return figure(
        title,
        f"{unit}    /    " + {"line": "Trend", "share": "Share of total", "bars": "Comparison"}[kind],
        desc,
        art,
        height,
        note or caption,
    )


def flow(title, steps, note=""):
    if not 2 <= len(steps) <= 12:
        raise ValueError("Use 2 to 12 steps")
    items = []
    y = 251
    for i, step in enumerate(steps, 1):
        lines = textwrap.wrap(clean(step, 145), width=68)
        h = 93 + (len(lines) - 1) * 39
        if i < len(steps):
            items.append(rect(107, y, 4, h, RULE))
        color = CYAN if i < len(steps) else CORAL
        items += [
            rect(76, y - 26, 66, 54, color, 16),
            text(109, y + 8, f"{i:02d}", 24, "white", 720, "middle"),
        ]
        items += [
            text(185, y + 10 + 39 * j, line, 30, INK, 580, maxwidth=1165) for j, line in enumerate(lines)
        ]
        y += h
    return figure(
        title,
        f"Process    /    {len(steps)} steps",
        " → ".join(steps),
        items,
        y + 63,
        note or "  →  ".join(["Start", f"{len(steps)} steps", "Finish"]),
    )


def interactive(title, label, unit, rows, note=""):
    kinds = ["bars"]
    if len(rows) > 1:
        kinds.append("line")
    if min(v for _, v in rows) >= 0 and any(v for _, v in rows):
        kinds.append("share")
    controls = "".join(
        f'<button type="button" aria-pressed="{str(i == 0).lower()}" aria-controls="{k}">{k.title()}</button>'
        for i, k in enumerate(kinds)
    )
    figures = "".join(
        f'<section id="{k}" {"" if i == 0 else "hidden"}>{chart(title, unit, rows, k, note)}</section>'
        for i, k in enumerate(kinds)
    )
    body = "".join(f'<tr><th scope="row">{esc(k)}</th><td>{number(v)}</td></tr>' for k, v in rows)
    return page(
        title,
        f'<nav aria-label="Chart type">{controls}</nav>{figures}'
        f"<details open><summary>Data · {len(rows)} rows</summary><table><thead><tr><th>{esc(label)}</th>"
        f"<th>{esc(unit)}</th></tr></thead><tbody>{body}</tbody></table></details>",
    )


def benchmark(checks):
    pair = {case["name"]: case for case in checks if case.get("mode") == "model_receipt"}
    keys = ("show.astra.native", "show.astra.skilled")
    if not all(k in pair and pair[k]["status"] == "pass" for k in keys):
        return ""
    metrics = []
    for label, field in (("Preparation time", "ms"), ("Command calls", "command_count")):
        values = [int(pair[k][field]) for k in keys]
        bars = []
        for name, value in zip(("Native", "Show Me"), values, strict=True):
            display = f"{value / 1000:.1f} s" if field == "ms" else str(value)
            bars.append(
                f'<div class="meter">{name}<i aria-hidden="true" style="width:{100 * value / max(1, *values):.2f}%">'
                f"</i><b>{display}</b></div>"
            )
        metrics.append(f"<div><h3>{label}</h3>{''.join(bars)}</div>")
    return (
        "<aside><h2>Astra 6.3 · Show Me</h2><p>Six requests per run · Medium reasoning · "
        'One recorded trial per setup</p><div class="metrics">' + "".join(metrics) + "</div></aside>"
    )


def report(folder, run):
    if run:
        folder = folder / str(UUID(run))
    else:
        folder = max((p.parent for p in folder.glob("*/report.json")), key=lambda p: p.stat().st_mtime)
    data = json.loads((folder / "report.json").read_text())
    groups = data["targets"]
    checks = [case for group in groups.values() for case in group["cases"]]
    passed = sum(c["status"] == "pass" for c in checks)
    title = "Regression results"
    parts = [
        f"<h1>{passed} of {len(checks)} checks passed</h1>",
        f"<p>{len(groups)} targets · {esc(data['started'][:19])} UTC · "
        + ("Langfuse verified" if data.get("trace", {}).get("verified") else "Local results")
        + "</p>",
        benchmark(checks),
        "<h2>Results by skill and tool</h2>",
    ]
    missing = data.get("comparison", {}).get("missing", [])
    if missing:
        parts.append(
            f'<p role="alert">{len(missing)} baseline checks missing. Comparison incomplete.</p>'
        )
    for name, group in sorted(groups.items()):
        cases = group["cases"]
        n = sum(c["status"] == "pass" for c in cases)
        lines = "".join(
            f'<tr><th scope="row">{esc(c["name"])}</th><td>{esc(c["status"])}</td>'
            f"<td>{int(c['ms'])} ms</td></tr>"
            for c in cases
        )
        parts.append(
            f"<details {'' if n == len(cases) else 'open'}><summary>{esc(name)}"
            f"<span>{n} / {len(cases)}</span></summary><table><tbody>{lines}</tbody></table></details>"
        )
    return page(title, "".join(parts))


def page(title, body):
    return (
        Path(__file__)
        .with_name("view.html")
        .read_text()
        .replace("{{title}}", esc(title).replace("{", "&#123;"))
        .replace("{{body}}", body)
    )


def save(title, contents, html=False, output=None):
    folder = Path(output).expanduser().absolute() if output else RUNTIME / "show" / uuid4().hex
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", title).strip("-").lower()[:54] or "view"
    file = folder / (slug + (".html" if html else ".svg"))
    with file.open("x", encoding="utf-8") as stream:
        stream.write(contents)
    return file
