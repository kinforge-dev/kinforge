"""Render a diff and its impact as text, Markdown or JSON.

This module only formats. It takes the result objects of ``diff.compare`` and
``impact.analyze`` and contains no comparison logic. See
docs/review-package.md.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Literal, Optional

from kinforge.review.diff import Change, DiffResult
from kinforge.review.impact import Delta, Impact, ImpactResult

FORMAT = "kinforge.report/1"
DEFAULT_LIMIT = 50
Units = Literal["m", "mm"]

_MARKDOWN_SPECIAL = "\\|`*_[]<>"
_COLORS = {"bold": "1", "add": "32", "remove": "31", "change": "33"}
_SIGNS = {"add": "+", "remove": "-", "change": "~"}


def _paint(text: str, style: str, color: bool) -> str:
    return f"\033[{_COLORS[style]}m{text}\033[0m" if color else text


def _number(value: float, scale: float = 1.0) -> str:
    text = f"{value * scale:.6g}"
    return "0" if text in ("-0", "0") else text


def _scale(unit: Optional[str], units: Units) -> tuple[float, str]:
    if unit == "m" and units == "mm":
        return 1000.0, "mm"
    return 1.0, unit or ""


_SHA256 = re.compile(r"[0-9a-f]{64}")


def _value(value: object, scale: float) -> str:
    if value is None:
        return "-"
    if isinstance(value, (tuple, list)):
        return "(" + ", ".join(_value(v, scale) for v in value) + ")"
    if isinstance(value, float):
        return _number(value, scale)
    if isinstance(value, str) and _SHA256.fullmatch(value):
        return value[:12]  # a digest: the JSON report keeps all 64 characters
    return str(value)


def _change_cells(change: Change, units: Units) -> tuple[str, str, str]:
    """Return the field, the before to after text, and the pointer."""
    scale, unit = _scale(change.unit, units)
    pointer = change.head_pointer or change.base_pointer or ""
    if change.op != "change":
        return "", "", pointer
    text = f"{_value(change.before, scale)} -> {_value(change.after, scale)}"
    return change.field, f"{text} {unit}".rstrip(), pointer


def _delta_text(delta: Optional[Delta], units: Units) -> str:
    if delta is None:
        return "-"
    scale, unit = _scale("m", units)
    move = _value(delta.translation, scale)
    return f"{move} {unit}, {_number(delta.angle)} rad"


def _state_text(impact: Impact, result: ImpactResult, units: Units) -> str:
    if impact.state is None or not impact.state.exceeds(result.tolerance):
        return "-"
    return _delta_text(impact.state, units)


def _groups(result: ImpactResult) -> list[tuple[str, list[Impact]]]:
    grouped: dict[str, list[Impact]] = {}
    for impact in result.impacts:
        grouped.setdefault(impact.instance or "(model)", []).append(impact)
    return sorted(grouped.items())


def _counts(diff: DiffResult, impact: ImpactResult) -> str:
    return f"{len(diff.changes)} direct change(s), {len(impact.impacts)} derived"


def _trim(
    diff: DiffResult, impact: ImpactResult, limit: Optional[int]
) -> tuple[list[Change], list[tuple[str, list[Impact]]], int]:
    """Keep the first ``limit`` rows (direct first); count what is left out."""
    total = len(diff.changes) + len(impact.impacts)
    room = total if limit is None else max(limit, 0)
    changes = list(diff.changes[:room])
    room -= len(changes)
    groups = []
    for name, rows in _groups(impact):
        kept = rows[:room]
        room -= len(kept)
        if kept:
            groups.append((name, kept))
    shown = len(changes) + sum(len(rows) for _, rows in groups)
    return changes, groups, total - shown


def _omitted(count: int) -> str:
    return (
        f"... {count} more row(s) omitted (raise --limit, or use --format json "
        "for every record)"
    )


def is_partial(diff: DiffResult) -> bool:
    """Whether either input was read only in part (native comparisons)."""
    coverage = getattr(diff, "coverage", None)
    return coverage is not None and "partial" in (
        coverage.base.status,
        coverage.head.status,
    )


def _none_text(diff: DiffResult) -> str:
    return "No visible changes." if is_partial(diff) else "No changes."


def _coverage_lines(diff: DiffResult) -> list[str]:
    """One line per input side when the comparison read a file only partially."""
    coverage = getattr(diff, "coverage", None)
    if coverage is None:
        return []
    lines = []
    for side in ("base", "head"):
        part = getattr(coverage, side)
        if part.status == "partial":
            lines.append(
                f"coverage: {side} partial, {len(part.diagnostics)} item(s) outside "
                "the compared subset were not read"
            )
    if lines and not diff.changes:
        lines.append("no visible changes, but equivalence is unproven")
    return lines


def render_text(
    diff: DiffResult,
    impact: ImpactResult,
    *,
    units: Units = "m",
    limit: Optional[int] = DEFAULT_LIMIT,
    color: bool = False,
) -> str:
    """Terminal report; lengths in ``units``, angles in rad."""
    unit = "mm" if units == "mm" else "m"
    lines = [
        _paint(
            f"Kinforge diff: {_counts(diff, impact)} (lengths in {unit})", "bold", color
        )
    ]
    if not diff.changes and not impact.impacts:
        lines.append(_none_text(diff))
    changes, groups, omitted = _trim(diff, impact, limit)
    if changes:
        lines.append(_paint("Direct changes:", "bold", color))
    for change in changes:
        field, text, pointer = _change_cells(change, units)
        sign = _paint(_SIGNS[change.op], change.op, color)
        what = f"{change.kind} {change.identity}"
        detail = f"  {field}: {text}" if field else ""
        lines.append(f"  {sign} {what}{detail}" + (f"  [{pointer}]" if pointer else ""))
    if groups:
        lines.append(_paint("Derived motion:", "bold", color))
    for name, rows in groups:
        lines.append(f"  {name}:")
        for row in rows:
            lines.append(_derived_line(row, impact, units))
    if omitted:
        lines.append(_omitted(omitted))
    for note in impact.notes:
        lines.append(f"note: {note}")
    lines.extend(_coverage_lines(diff))
    return "\n".join(lines)


def _derived_line(row: Impact, result: ImpactResult, units: Units) -> str:
    parts = [f"    {row.entity} {row.status}"]
    if row.status == "moved":
        parts.append(f"geometry {_delta_text(row.geometry, units)}")
        state = _state_text(row, result, units)
        if state != "-":
            parts.append(f"state {state}")
    parts.append("<- " + (", ".join(row.causes) or "no cause"))
    return "  ".join(parts)


def escape_markdown(text: str) -> str:
    """Escape a name, path or message for a Markdown table cell or heading."""
    text = text.replace("\n", " ").replace("\r", " ")
    return "".join("\\" + c if c in _MARKDOWN_SPECIAL else c for c in text)


def _table(header: tuple[str, ...], rows: Sequence[tuple[str, ...]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    lines += [
        "| " + " | ".join(escape_markdown(cell) for cell in row) + " |" for row in rows
    ]
    return lines


def render_markdown(
    diff: DiffResult,
    impact: ImpactResult,
    *,
    units: Units = "m",
    limit: Optional[int] = DEFAULT_LIMIT,
    heading: int = 2,
) -> str:
    """Markdown report for pull request comments.

    ``heading`` is the level of the title; sections are one level deeper, so a
    caller can nest several reports under its own heading.
    """
    top, sub = "#" * heading, "#" * (heading + 1)
    lines = [
        f"{top} Kinforge diff",
        "",
        f"{_counts(diff, impact)} (lengths in {units}).",
        "",
    ]
    if not diff.changes and not impact.impacts:
        lines += [_none_text(diff), ""]
    changes, groups, omitted = _trim(diff, impact, limit)
    if changes:
        rows: list[tuple[str, ...]] = []
        for change in changes:
            field, text, pointer = _change_cells(change, units)
            rows.append((change.kind, change.identity, change.op, field, text, pointer))
        direct = ("Kind", "Identity", "Op", "Field", "Before -> after", "Pointer")
        lines += [f"{sub} Direct changes", ""] + _table(direct, rows) + [""]
    for name, impacts in groups:
        derived: list[tuple[str, ...]] = [
            (
                i.entity,
                i.status,
                _delta_text(i.geometry, units) if i.status == "moved" else "-",
                _state_text(i, impact, units),
                ", ".join(i.causes) or "no cause",
            )
            for i in impacts
        ]
        header = ("Entity", "Status", "Geometry", "State", "Causes")
        lines += [f"{sub} Derived motion: {escape_markdown(name)}", ""] + _table(
            header, derived
        )
        lines.append("")
    if omitted:
        lines += [_omitted(omitted), ""]
    lines += [f"Note: {escape_markdown(note)}" for note in impact.notes]
    lines += [f"Coverage: {escape_markdown(line)}" for line in _coverage_lines(diff)]
    return "\n".join(lines).rstrip() + "\n"


def render_json(diff: DiffResult, impact: ImpactResult) -> str:
    """Every record, in metres and radians, whatever ``--units`` says."""
    data = {
        "format": FORMAT,
        "diff": json.loads(diff.to_json()),
        "impact": json.loads(impact.to_json()),
    }
    return json.dumps(data, indent=2, sort_keys=True) + "\n"


__all__ = [
    "DEFAULT_LIMIT",
    "escape_markdown",
    "is_partial",
    "render_json",
    "render_markdown",
    "render_text",
]
