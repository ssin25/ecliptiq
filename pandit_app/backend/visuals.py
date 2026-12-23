"""Interactive chat visuals.

Charts are built from the engine's own report text, so the app never plots a number the
model typed. The model only places a marker such as `{{pulse}}` where a chart belongs.
"""

from __future__ import annotations

import re
from typing import Any

_PULSE_ROW = re.compile(
    r"^(\w{3} \d{2} \w{3}) \|\s*(\d+)/100 \(\s*(\d+)/\s*(\d+)/\s*(\d+)\)\s*\|\s*"
    r"(\w{3} \d+°\d+')\s+(\S+)\s*\|\s*([\d:]+-[\d:]+)\s*\|\s*H:(\w+)\s+F:(\w+)\s+W:(\w+)",
    re.M,
)
_FOCUS_ROW = re.compile(r"^(\d{4}-\d{2}-\d{2}) \|\s*([\d.]+)\s*\|\s*([\d.]+)\s*\|\s*[+-]?[\d.]+\s*\|\s*(.*)$", re.M)
_ALL_ROW = re.compile(r"^(\d{4}-\d{2}-\d{2}) \| \S+\s*\|((?:\s*[\d.]+/[\d.]+\s*\|){5})", re.M)
_AREAS = ("Career", "Wealth", "Marriage", "Children", "Travel")

_CHART_FENCE = re.compile(r"^```chart[ \t]*\n(.*?)^```[ \t]*$\n?", re.M | re.S)
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
MARKER = re.compile(r"^[ \t]*\{\{\s*(\w+)[^}\n]*\}\}[ \t]*$", re.M)


def visual_from_tool(name: str, output: str) -> tuple[str, dict[str, Any]] | None:
    """Return (marker, chart data) for a report the app can draw."""
    if name == "micro_pulse":
        days = [
            {
                "day": m[1], "score": int(m[2]), "slices": [int(m[3]), int(m[4]), int(m[5])],
                "moon": m[6], "tara": m[7].split("-", 1)[-1], "pause": m[8],
                "load": {"Health": m[9], "Family": m[10], "Work": m[11]},
            }
            for m in _PULSE_ROW.finditer(output)
        ]
        return ("pulse", {"days": days}) if days else None

    if name == "domain_scan":
        title = re.search(r"^Focused Domain: ([^(\n]+)", output, re.M)
        if title:
            rows = [
                {"start": m[1], "gain": float(m[2]), "risk": float(m[3]), "why": m[4].split("; ")[0]}
                for m in _FOCUS_ROW.finditer(output)
            ]
            return ("outlook", {"title": title[1].strip(), "rows": rows}) if rows else None
        rows = [
            {"start": m[1], "areas": [[float(n) for n in cell.split("/")] for cell in re.findall(r"[\d.]+/[\d.]+", m[2])]}
            for m in _ALL_ROW.finditer(output)
        ]
        return ("outlook", {"areas": list(_AREAS), "rows": rows}) if rows else None
    return None


def drop_unsourced_charts(reply: str, sources: str) -> str:
    """Remove model-written charts containing any value that was not supplied to the model."""
    known = {float(n) for n in _NUMBER.findall(sources)}

    def check(match: re.Match[str]) -> str:
        for line in match[1].splitlines():
            key, _, values = line.partition(":")
            if key.strip().lower() in ("type", "title", "unit", "x"):
                continue
            if any(float(n) not in known for n in _NUMBER.findall(values)):
                return ""
        return match[0]

    return _CHART_FENCE.sub(check, reply)


def plain_text(reply: str) -> str:
    """Remove chart markers before a reply is summarized into memory."""
    return MARKER.sub("", reply).strip()


def format_guide(visuals: dict[str, Any]) -> str:
    markers = []
    if "outlook" in visuals:
        markers.append("{{outlook}} : support and pressure over the coming weeks or months. Use it for this question")
    if "pulse" in visuals:
        markers.append("{{pulse}} : the day-by-day index with morning, midday and evening. Use it for questions about days")
    markers += ["{{chart}} : the user's own birth chart, only when they ask about their chart, houses or placements",
                "{{chart:Name}} : the same for a person saved in Orbit, using their exact saved name"]
    marker_lines = "\n".join(f"- {m}" for m in markers)
    return f"""
Formatting, for a phone screen:
Answer first in one or two plain sentences. A short question gets a short reply with no headings
or blocks. For fuller answers use the one or two formats that genuinely make it clearer, with `###`
headings only when there are several sections. Besides followups, a reply has at most three blocks in total,
counting markers, and never repeats the same content in two forms. The app renders these:
- ==key phrase== highlights the one thing to remember.
- A shaded callout is a quote whose first line is a type: `> [!TIP]`, `> [!NOTE]`, `> [!WATCH]` or
  `> [!KEY]`, with the text on the next `> ` line.
- Markdown tables compare three or more items, with at most four short columns.
- `- [ ] action` makes a tappable checklist.
- ```timeline has one item per line: When | What | Detail | good, care or neutral
- ```compare is for choices: `# Option`, then `+ advantage` and `- drawback` lines.
- ```mermaid draws a flowchart TD of a process or decision, with at most eight short nodes.
- ```chart plots other supplied numbers: `type: line` or `type: bar`, `title: ...`, `x: a, b, c`,
  then `Series name: 1, 2, 3`. Never invent or estimate a value.
- `<details><summary>The astrology behind this</summary>`, a blank line, the text, a blank line and
  `</details>` holds technical detail. The summary is its heading, so add no other heading for it.
- ```followups comes last in a fuller reply: two or three short questions the user might ask next,
  one per line, in the user's voice.
Put one of these markers alone on a line to show a calculated chart. The app fills in the values, so
do not repeat them in a table or chart block:
{marker_lines}
"""
