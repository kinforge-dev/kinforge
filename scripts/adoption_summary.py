"""Summarize an adoption-study results sheet (standard library only).

    python scripts/adoption_summary.py results.csv [--format text|json]

``results.csv`` has the columns of ``docs/studies/adoption-results-template.csv``, one row
per participant and workflow, as defined in ``docs/adoption-study.md`` section 4. The
summary follows the analysis rules in section 6 of that document:

* An empty sheet reports "no evidence collected" and names the next experiment. It never
  prints a rate or a median.
* Speed is never shown without accuracy: for each workflow, the completion rate of every
  task and of all three, the escaped errors and the count of censored rows come with the
  median, quartiles and range of each phase time. Censored and failed rows stay in the
  denominators.
* The pooled numbers are repeated for each workflow position (``workflow_order``), so that
  second-pass familiarity is visible.
* Repeat use counts independent participants whose follow-up is ``completed`` **and** whose
  second-revision artifact is ``verified``. A participant who finished only the guided
  session, or whose follow-up is ``not_completed`` or ``unknown``, is not in the numerator
  and is listed apart, with the follow-up state. ``unknown`` is never merged into
  ``completed`` and never dropped from the denominator.

The numbers are descriptive. With the sample sizes the protocol targets (10 to 15
participants) nothing here is a significance test, and the report says so.

Exit status: 0, or 2 when the file cannot be read or a row breaks the template (every
problem is listed, with its line).
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

COLUMNS = (
    "participant_id",
    "independent_user",
    "workflow",
    "workflow_order",
    "kinforge_version",
    "onboarding_s",
    "task1_build_s",
    "task1_completed",
    "task2_revision_s",
    "task2_completed",
    "task3_diagnosis_s",
    "task3_completed",
    "censored",
    "escaped_errors",
    "validation_attempts",
    "followup_status",
    "second_revision_artifact",
    "friction_tags",
)
WORKFLOWS = ("manual", "kinforge_json", "native_import")
FOLLOWUPS = ("completed", "not_completed", "unknown")
BOOLEANS = ("true", "false")
PHASES = ("onboarding_s", "task1_build_s", "task2_revision_s", "task3_diagnosis_s")
SMALL_SAMPLE = 15
NEXT_EXPERIMENT = (
    "Run the internal paired baseline (issue #30: the same dual-arm tasks, by hand and with "
    "Kinforge, with pinned tool versions) before enrolling any external participant, and "
    "obtain maintainer authorization for recruitment. Then run the guided session of "
    "docs/adoption-study.md and record one row per participant and workflow."
)
NOTE = (
    "Descriptive only: with 10 to 15 participants these are counts and medians, not a "
    "significance test, and a repeat-use ratio is not a forecast."
)


class SheetError(Exception):
    """The sheet cannot be summarized; ``problems`` lists every reason with its line."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


def _number(value: str, *, allow_na: bool) -> float | None:
    if allow_na and value == "NA":
        return None
    number = float(value)  # ValueError for a word
    if number != number or number in (float("inf"), float("-inf")) or number < 0:
        raise ValueError("must be a finite number >= 0")
    return number


def _whole(value: str) -> int:
    if not re.fullmatch(r"[0-9]+", value):
        raise ValueError("must be a whole number >= 0")
    return int(value)


def read_rows(path: Path) -> list[dict[str, Any]]:
    """Read and validate the sheet; raise ``SheetError`` listing every problem."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SheetError([f"{path}: cannot read the file: {exc}"]) from exc
    reader = csv.reader(text.splitlines())
    header = next(reader, None)
    if header is None:
        return []
    if tuple(header) != COLUMNS:
        missing = [c for c in COLUMNS if c not in header]
        extra = [c for c in header if c not in COLUMNS]
        raise SheetError(
            [
                "line 1: the header does not match docs/studies/adoption-results-template.csv"
                + (f"; missing: {', '.join(missing)}" if missing else "")
                + (f"; unexpected: {', '.join(extra)}" if extra else "")
                + ("" if missing or extra else "; the columns are in a different order")
            ]
        )
    rows: list[dict[str, Any]] = []
    problems: list[str] = []
    for number, cells in enumerate(reader, start=2):
        if not any(cell.strip() for cell in cells):
            continue
        if len(cells) != len(COLUMNS):
            problems.append(
                f"line {number}: expected {len(COLUMNS)} columns, found {len(cells)}"
            )
            continue
        raw = dict(zip(COLUMNS, (cell.strip() for cell in cells), strict=True))
        row: dict[str, Any] = {"line": number}
        for name, check in (
            (
                "participant_id",
                lambda v: v if re.fullmatch(r"P[0-9]{2}", v) else _bad("P01 to P99"),
            ),
            (
                "independent_user",
                lambda v: v == "true" if v in BOOLEANS else _bad("true or false"),
            ),
            (
                "workflow",
                lambda v: v if v in WORKFLOWS else _bad(" or ".join(WORKFLOWS)),
            ),
            (
                "workflow_order",
                lambda v: int(v) if v in ("1", "2", "3") else _bad("1, 2 or 3"),
            ),
            ("kinforge_version", lambda v: v if v else _bad("a version or a commit")),
            ("onboarding_s", lambda v: _number(v, allow_na=True)),
            ("task1_build_s", lambda v: _number(v, allow_na=False)),
            (
                "task1_completed",
                lambda v: v == "true" if v in BOOLEANS else _bad("true or false"),
            ),
            ("task2_revision_s", lambda v: _number(v, allow_na=False)),
            (
                "task2_completed",
                lambda v: v == "true" if v in BOOLEANS else _bad("true or false"),
            ),
            ("task3_diagnosis_s", lambda v: _number(v, allow_na=False)),
            (
                "task3_completed",
                lambda v: v == "true" if v in BOOLEANS else _bad("true or false"),
            ),
            (
                "censored",
                lambda v: v == "true" if v in BOOLEANS else _bad("true or false"),
            ),
            ("escaped_errors", _whole),
            ("validation_attempts", _whole),
            (
                "followup_status",
                lambda v: v if v in FOLLOWUPS else _bad(" or ".join(FOLLOWUPS)),
            ),
            (
                "second_revision_artifact",
                lambda v: v if v in ("verified", "none") else _bad("verified or none"),
            ),
            ("friction_tags", lambda v: [t.strip() for t in v.split(";") if t.strip()]),
        ):
            try:
                row[name] = check(raw[name])
            except ValueError as exc:
                problems.append(f"line {number}: {name}: {exc} (got {raw[name]!r})")
        if len(row) == len(COLUMNS) + 1:
            if (
                row["second_revision_artifact"] == "verified"
                and row["followup_status"] != "completed"
            ):
                problems.append(
                    f"line {number}: second_revision_artifact is verified but followup_status "
                    f"is {row['followup_status']}; a verified artifact needs a completed follow-up"
                )
            rows.append(row)
    problems += _consistency(rows)
    if problems:
        raise SheetError(problems)
    return rows


def _bad(expected: str) -> Any:
    raise ValueError(f"must be {expected}")


def _consistency(rows: list[dict[str, Any]]) -> list[str]:
    problems: list[str] = []
    seen: dict[tuple[str, str], int] = {}
    per_participant: dict[str, dict[str, tuple[Any, int]]] = defaultdict(dict)
    for row in rows:
        key = (row["participant_id"], row["workflow"])
        if key in seen:
            problems.append(
                f"line {row['line']}: {key[0]} already has a {key[1]} row on line {seen[key]}"
            )
        seen.setdefault(key, row["line"])
        for column in (
            "independent_user",
            "followup_status",
            "second_revision_artifact",
        ):
            first = per_participant[row["participant_id"]].setdefault(
                column, (row[column], row["line"])
            )
            if first[0] != row[column]:
                problems.append(
                    f"line {row['line']}: {column} of {row['participant_id']} is {row[column]!r} "
                    f"but line {first[1]} says {first[0]!r}; it is one value per participant"
                )
    return problems


def spread(values: list[float]) -> dict[str, Any]:
    """Count, median, quartiles and range of ``values``; None where undefined."""
    if not values:
        return {
            "n": 0,
            "median": None,
            "q1": None,
            "q3": None,
            "min": None,
            "max": None,
        }
    quartiles = (
        statistics.quantiles(values, n=4, method="inclusive")
        if len(values) >= 2
        else None
    )
    return {
        "n": len(values),
        "median": statistics.median(values),
        "q1": quartiles[0] if quartiles else None,
        "q3": quartiles[2] if quartiles else None,
        "min": min(values),
        "max": max(values),
    }


def workflow_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Completion, errors, censoring and times for one set of rows."""
    count = len(rows)
    completed = {
        "task1": sum(r["task1_completed"] for r in rows),
        "task2": sum(r["task2_completed"] for r in rows),
        "task3": sum(r["task3_completed"] for r in rows),
        "all_tasks": sum(
            r["task1_completed"] and r["task2_completed"] and r["task3_completed"]
            for r in rows
        ),
    }
    return {
        "rows": count,
        "completed": completed,
        "completion_rate": {k: v / count for k, v in completed.items()},
        "censored": sum(r["censored"] for r in rows),
        "escaped_errors": {
            "total": sum(r["escaped_errors"] for r in rows),
            "per_row": sum(r["escaped_errors"] for r in rows) / count,
        },
        "validation_attempts": spread([float(r["validation_attempts"]) for r in rows]),
        "times_s": {
            phase: spread([r[phase] for r in rows if r[phase] is not None])
            for phase in PHASES
        },
    }


def repeat_use(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The strict repeat-use ratio and the participants kept out of its numerator."""
    participants: dict[str, dict[str, Any]] = {}
    for row in rows:
        entry = participants.setdefault(
            row["participant_id"],
            {
                "independent": row["independent_user"],
                "followup": row["followup_status"],
                "artifact": row["second_revision_artifact"],
                "guided_all_tasks": False,
            },
        )
        entry["guided_all_tasks"] |= bool(
            row["task1_completed"] and row["task2_completed"] and row["task3_completed"]
        )
    independent = {p: e for p, e in participants.items() if e["independent"]}
    numerator = [
        p
        for p, e in independent.items()
        if e["followup"] == "completed" and e["artifact"] == "verified"
    ]
    states = {
        state: sum(e["followup"] == state for e in independent.values())
        for state in FOLLOWUPS
    }
    guided_only = sorted(
        p
        for p in independent
        if p not in numerator and independent[p]["guided_all_tasks"]
    )
    return {
        "enrolled_participants": len(participants),
        "independent_participants": len(independent),
        "non_independent_participants": len(participants) - len(independent),
        "verified_repeat_use": len(numerator),
        "ratio": len(numerator) / len(independent) if independent else None,
        "followup": states,
        "guided_session_only": {
            "count": len(guided_only),
            "followup": {
                s: sum(independent[p]["followup"] == s for p in guided_only)
                for s in FOLLOWUPS
            },
        },
        "completed_followup_without_verified_artifact": sorted(
            p
            for p, e in independent.items()
            if e["followup"] == "completed" and e["artifact"] != "verified"
        ),
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The whole summary as plain data."""
    if not rows:
        return {
            "evidence": "none",
            "message": "no evidence collected",
            "next_experiment": NEXT_EXPERIMENT,
        }
    by_workflow: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_workflow[row["workflow"]].append(row)
    workflows = {}
    for name in WORKFLOWS:
        if name not in by_workflow:
            continue
        group = by_workflow[name]
        orders = sorted({r["workflow_order"] for r in group})
        workflows[name] = {
            **workflow_summary(group),
            "by_order": {
                str(order): workflow_summary(
                    [r for r in group if r["workflow_order"] == order]
                )
                for order in orders
            },
        }
    return {
        "evidence": "collected",
        "rows": len(rows),
        "small_sample": len({r["participant_id"] for r in rows}) < SMALL_SAMPLE,
        "workflows": workflows,
        "repeat_use": repeat_use(rows),
        "note": NOTE,
    }


def _seconds(item: dict[str, Any], small: bool) -> str:
    if item["n"] == 0:
        return "no data"
    text = f"median {item['median']:g}"
    if item["q1"] is not None:
        text += f", IQR {item['q1']:g} to {item['q3']:g}"
    if small or item["q1"] is None:
        text += f", range {item['min']:g} to {item['max']:g}"
    return f"{text} (n={item['n']})"


def _block(summary: dict[str, Any], small: bool, indent: str) -> list[str]:
    done, rate = summary["completed"], summary["completion_rate"]
    lines = [
        f"{indent}rows {summary['rows']}; all three tasks completed {done['all_tasks']}/{summary['rows']} "
        f"({rate['all_tasks']:.0%}); task 1 {done['task1']}, task 2 {done['task2']}, task 3 {done['task3']}",
        f"{indent}escaped errors {summary['escaped_errors']['total']} "
        f"({summary['escaped_errors']['per_row']:.2f} per row); censored rows {summary['censored']}",
    ]
    for phase in PHASES:
        lines.append(f"{indent}{phase}: {_seconds(summary['times_s'][phase], small)}")
    return lines


def render_text(summary: dict[str, Any]) -> str:
    """The summary as text."""
    if summary["evidence"] == "none":
        return (
            f"{summary['message']}\n\nNext experiment: {summary['next_experiment']}\n"
        )
    small = summary["small_sample"]
    lines = ["Adoption study summary", "", f"rows: {summary['rows']}", ""]
    for name, data in summary["workflows"].items():
        lines += [f"Workflow {name}", *_block(data, small, "  ")]
        for order, part in data["by_order"].items():
            lines += [f"  in position {order}:", *_block(part, small, "    ")]
        lines.append("")
    repeat = summary["repeat_use"]
    ratio = (
        "n/a (no independent participants)"
        if repeat["ratio"] is None
        else f"{repeat['ratio']:.0%}"
    )
    follow = repeat["followup"]
    guided = repeat["guided_session_only"]
    lines += [
        "Repeat use (independent participants; a second revision confirmed by an artifact)",
        f"  verified repeat use: {repeat['verified_repeat_use']}/"
        f"{repeat['independent_participants']} ({ratio})",
        f"  30-day follow-up: completed {follow['completed']}, not_completed {follow['not_completed']}, "
        f"unknown {follow['unknown']}",
        f"  finished the guided session only, not counted: {guided['count']} "
        f"(follow-up: completed {guided['followup']['completed']}, not_completed "
        f"{guided['followup']['not_completed']}, unknown {guided['followup']['unknown']})",
    ]
    if repeat["completed_followup_without_verified_artifact"]:
        lines.append(
            "  follow-up completed without a verified artifact, not counted: "
            + ", ".join(repeat["completed_followup_without_verified_artifact"])
        )
    if repeat["non_independent_participants"]:
        lines.append(
            f"  not independent, excluded from repeat use: {repeat['non_independent_participants']}"
        )
    lines += ["", summary["note"], ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Print the summary of a results sheet."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("csv", type=Path)
    parser.add_argument("--format", choices=("text", "json"), default="text")
    args = parser.parse_args(argv)
    try:
        summary = summarize(read_rows(args.csv))
    except SheetError as exc:
        for problem in exc.problems:
            print(problem, file=sys.stderr)
        return 2
    if args.format == "json":
        print(json.dumps(summary, indent=2, sort_keys=True))
    else:
        sys.stdout.write(render_text(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
