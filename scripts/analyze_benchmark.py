#!/usr/bin/env python3
"""Analyze the paired workcell benchmark of benchmarks/workcell/PROTOCOL.md (#30).

    python scripts/analyze_benchmark.py benchmarks/workcell/results.csv [--json]

Standard library only. The input has one row per (participant, tool, task) with the
protocol's eight columns, plus optional ``reported`` (a JSON object of the answers the
participant gave) and ``synthetic`` (``true`` on rows made up to test this script).

- Rows are paired by (participant, task): the baseline run (``sdf`` or ``xacro``)
  against the ``kinforge`` run. A pair is **incomplete**, never zero, when either side
  is missing, failed or has no time.
- A median percentage reduction uses only complete pairs with a positive baseline time.
- ``reported`` is re-scored against the reference table (``score_answer``). A run
  counts as a success only when it is recorded as one **and** its answers match; any
  disagreement is listed.
- Synthetic rows print a banner, may not be mixed with real rows, and must use
  participant IDs that start with ``SYN`` (and only they may), so a row that loses its
  ``synthetic`` column is still visibly fake and is refused rather than read as data.
- A success with no ``reported`` answers cannot be re-scored: it is counted but listed
  as unverified.

Exit status: 0 analysed, 2 the file is not valid input.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

COLUMNS = (
    "participant_id",
    "tool",
    "task",
    "order",
    "setup_seconds",
    "task_seconds",
    "success",
    "error_kind",
)
OPTIONAL = ("reported", "synthetic")
BASELINES = ("sdf", "xacro")
TOOLS = ("kinforge", *BASELINES)
TASKS = (
    "add_second_arm",
    "rotate_base",
    "locate_broken_endpoint",
    "report_relative_pose",
)
ORDERS = ("AB", "BA")
ERROR_KINDS = (
    "none",
    "pose_mismatch",
    "frame_confusion",
    "syntax_or_schema",
    "namespace_collision",
    "tooling_setup",
    "abandoned",
)
TOLERANCE = 1e-6  # metres and radians, as in PROTOCOL.md
BANNER = "SYNTHETIC DATA, NOT USER RESULTS"
SYNTHETIC_PREFIX = "SYN"  # participant IDs of made-up rows; real ones are P01, P02, ...

PI = math.pi
Number = tuple[float, ...] | float | str

# The reference answers of PROTOCOL.md. Pass 1 is the canonical task; pass 2 is its
# isomorphic variant. The tool a participant used first (``order`` AB: the baseline,
# BA: kinforge) is pass 1. tests/test_benchmark_reference.py recomputes every number
# below from examples/dual_arm.json, so none of them is typed in by hand.
REFERENCE: dict[tuple[str, int], dict[str, Number]] = {
    ("add_second_arm", 1): {
        "right/marker@world": (2.0, 0.4, 0.0),
        "right/tool0@world": (2.0, 0.0, 0.25),
        "right/tool0.x_axis@world": (1.0, 0.0, 0.0),
    },
    ("add_second_arm", 2): {
        "right/marker@world": (0.0, 1.6, 0.0),
        "right/tool0@world": (0.0, 2.0, 0.25),
        "right/tool0.x_axis@world": (1.0, 0.0, 0.0),
    },
    ("rotate_base", 1): {
        "right/marker@world": (1.6, 0.0, 0.0),
        "right/marker@left/marker": (1.2, 0.0, 0.0),
        "right/marker@left/marker.yaw": PI,
    },
    ("rotate_base", 2): {
        "right/marker@world": (2.0, -0.4, 0.0),
        "right/marker@left/marker": (1.6, -0.4, 0.0),
    },
    ("locate_broken_endpoint", 1): {"element": "marker", "target": "missing_base"},
    ("locate_broken_endpoint", 2): {
        "element": "shoulder",
        "target": "missing_arm_link",
    },
    ("report_relative_pose", 1): {
        "right/marker@right/base": (0.4, 0.0, 0.0),
        "right/marker@right/base.yaw": 0.0,
        "right/marker@left/marker": (1.6, 0.4, 0.0),
        "right/marker@left/marker.yaw": PI / 2,
    },
    ("report_relative_pose", 2): {
        "left/tool0@left/base": (0.0, 0.0, 0.25),
        "left/tool0@left/base.yaw": PI / 2,
        "right/base@left/marker": (1.6, 0.0, 0.0),
        "right/base@left/marker.yaw": PI / 2,
    },
}


class InputError(ValueError):
    """The file cannot be analysed; the message lists every problem found."""


def pass_of(tool: str, order: str) -> int:
    """1 for the first workflow of the session (A, the baseline, in AB), else 2."""
    baseline_first = order == "AB"
    return 1 if (tool in BASELINES) == baseline_first else 2


def _angle_close(a: float, b: float, tol: float) -> bool:
    delta = (a - b + PI) % (2 * PI) - PI
    return abs(delta) <= tol


def score_answer(
    task: str, variant: int, reported: Mapping[str, Any], tol: float = TOLERANCE
) -> tuple[bool, list[str]]:
    """Whether the reported answers match the reference, and what does not.

    Every reference quantity must be reported: a number within ``tol`` (angles modulo
    2 pi, a ``.yaw`` key being an angle), or for the broken endpoint the exact names.
    Extra keys are ignored. Speed never enters.
    """
    expected = REFERENCE.get((task, variant))
    if expected is None:
        return False, [f"no reference for {task!r} pass {variant}"]
    problems: list[str] = []
    for key, want in expected.items():
        if key not in reported:
            problems.append(f"{key}: not reported")
            continue
        got = reported[key]
        if isinstance(want, str):
            if got != want:
                problems.append(f"{key}: {got!r}, expected {want!r}")
        elif isinstance(want, float):
            if not _number(got) or not _angle_close(float(got), want, tol):
                problems.append(f"{key}: {got!r}, expected {want:g}")
        else:
            if (
                not isinstance(got, (list, tuple))
                or len(got) != len(want)
                or not all(_number(v) for v in got)
                or any(abs(float(g) - w) > tol for g, w in zip(got, want, strict=True))
            ):
                problems.append(f"{key}: {got!r}, expected {list(want)}")
    return not problems, problems


def _number(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


@dataclass(frozen=True)
class Run:
    participant: str
    tool: str
    task: str
    order: str
    setup: float | None
    seconds: float | None
    recorded: bool
    error_kind: str
    rescored: bool | None
    synthetic: bool
    line: int

    @property
    def success(self) -> bool:
        """Recorded as a success and, where answers were reported, answered correctly."""
        return self.recorded and self.rescored is not False

    @property
    def kind(self) -> str:
        """The error kind, or ``rescored_wrong_answer`` when the answers fail a success."""
        if self.recorded and self.rescored is False:
            return "rescored_wrong_answer"
        return self.error_kind


def _float(text: str, column: str, line: int, problems: list[str]) -> float | None:
    if text == "":
        return None
    try:
        value = float(text)
    except ValueError:
        problems.append(f"line {line}: {column} {text!r} is not a number")
        return None
    if not math.isfinite(value):
        problems.append(f"line {line}: {column} {text!r} is not finite")
        return None
    return value


def read_runs(path: Path) -> list[Run]:
    """Read and validate the CSV, raising ``InputError`` with every problem."""
    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        header = tuple(reader.fieldnames or ())
        problems: list[str] = []
        missing = [c for c in COLUMNS if c not in header]
        extra = [c for c in header if c not in COLUMNS + OPTIONAL]
        if missing or extra:
            raise InputError(
                f"{path}: columns must be {', '.join(COLUMNS)} "
                f"(optionally {', '.join(OPTIONAL)}); "
                f"missing {missing or 'none'}, unknown {extra or 'none'}"
            )
        if path.name.lower().startswith("synthetic") and "synthetic" not in header:
            raise InputError(
                f"{path}: a file named synthetic*.csv needs the synthetic column "
                "(every row synthetic=true)"
            )
        rows = list(enumerate(reader, start=2))
    runs: list[Run] = []
    seen: dict[tuple[str, str, str], int] = {}
    for line, row in rows:
        run = _run(row, line, problems)
        if run is None:
            continue
        key = (run.participant, run.tool, run.task)
        if key in seen:
            problems.append(f"line {line}: duplicate of line {seen[key]} {key}")
        seen[key] = line
        runs.append(run)
    problems.extend(_consistency(runs))
    if problems:
        raise InputError("\n".join(problems))
    return runs


def _run(row: dict[str, str], line: int, problems: list[str]) -> Run | None:
    before = len(problems)
    get = lambda name: (row.get(name) or "").strip()  # noqa: E731
    participant, tool, task, order = (get(c) for c in COLUMNS[:4])
    for name, value, allowed in (
        ("tool", tool, TOOLS),
        ("task", task, TASKS),
        ("order", order, ORDERS),
        ("error_kind", get("error_kind"), ERROR_KINDS),
    ):
        if value not in allowed:
            problems.append(f"line {line}: {name} {value!r} is not one of {allowed}")
    if not participant:
        problems.append(f"line {line}: participant_id is empty")
    success = get("success").lower()
    if success not in ("true", "false"):
        problems.append(f"line {line}: success {get('success')!r} is not true or false")
    setup = _float(get("setup_seconds"), "setup_seconds", line, problems)
    seconds = _float(get("task_seconds"), "task_seconds", line, problems)
    for name, value in (("setup_seconds", setup), ("task_seconds", seconds)):
        if value is not None and value < 0:
            problems.append(f"line {line}: {name} is negative")
    if seconds is not None and seconds == 0:
        problems.append(
            f"line {line}: task_seconds is 0; leave it empty if not measured"
        )
    kind = get("error_kind")
    if success in ("true", "false") and (kind == "none") != (success == "true"):
        problems.append(
            f"line {line}: error_kind must be none exactly when success is true"
        )
    synthetic = get("synthetic").lower()
    if synthetic not in ("", "true", "false"):
        problems.append(
            f"line {line}: synthetic {get('synthetic')!r} is not true or false"
        )
    fake_id = participant.upper().startswith(SYNTHETIC_PREFIX)
    if synthetic == "true" and not participant.startswith(SYNTHETIC_PREFIX):
        problems.append(
            f"line {line}: a synthetic row needs a participant_id starting "
            f"{SYNTHETIC_PREFIX} (not {participant!r}), so it cannot pass for a real one"
        )
    elif synthetic != "true" and fake_id:
        problems.append(
            f"line {line}: participant_id {participant!r} is reserved for synthetic "
            "rows; mark them synthetic=true or use a real participant ID"
        )
    rescored = _rescore(get("reported"), task, tool, order, line, problems)
    if len(problems) > before:
        return None
    return Run(
        participant,
        tool,
        task,
        order,
        setup,
        seconds,
        success == "true",
        kind,
        rescored,
        synthetic == "true",
        line,
    )


def _rescore(
    text: str, task: str, tool: str, order: str, line: int, problems: list[str]
) -> bool | None:
    if not text:
        return None
    try:
        reported = json.loads(text)
    except json.JSONDecodeError as exc:
        problems.append(f"line {line}: reported is not JSON ({exc.msg})")
        return None
    if not isinstance(reported, dict):
        problems.append(f"line {line}: reported must be a JSON object")
        return None
    if task not in TASKS or tool not in TOOLS or order not in ORDERS:
        return None
    return score_answer(task, pass_of(tool, order), reported)[0]


def _consistency(runs: Sequence[Run]) -> list[str]:
    problems: list[str] = []
    synthetic = {run.synthetic for run in runs}
    if len(synthetic) > 1:
        problems.append(
            "the file mixes synthetic and real rows; keep synthetic rows in their own file"
        )
    baselines: dict[str, set[str]] = defaultdict(set)
    orders: dict[str, set[str]] = defaultdict(set)
    setups: dict[tuple[str, str], set[float]] = defaultdict(set)
    for run in runs:
        orders[run.participant].add(run.order)
        if run.tool in BASELINES:
            baselines[run.participant].add(run.tool)
        if run.setup is not None:
            setups[(run.participant, run.tool)].add(run.setup)
    for who, tools in sorted(baselines.items()):
        if len(tools) > 1:
            problems.append(f"{who}: more than one baseline tool {sorted(tools)}")
    for who, found in sorted(orders.items()):
        if len(found) > 1:
            problems.append(f"{who}: more than one order {sorted(found)}")
    for (who, tool), values in sorted(setups.items()):
        if len(values) > 1:
            problems.append(f"{who}/{tool}: setup_seconds differs between rows")
    return problems


def _median(values: Sequence[float]) -> float | None:
    return statistics.median(values) if values else None


def analyze(runs: Sequence[Run]) -> dict[str, Any]:
    """Pair the runs and summarise them; the result is plain data (JSON-ready)."""
    synthetic = any(run.synthetic for run in runs)
    by_key = {(r.participant, r.tool, r.task): r for r in runs}
    baseline_of = {r.participant: r.tool for r in runs if r.tool in BASELINES}
    pairs = []
    for who in sorted({r.participant for r in runs}):
        for task in TASKS:
            base = by_key.get((who, baseline_of.get(who, ""), task))
            ours = by_key.get((who, "kinforge", task))
            if base is None and ours is None:
                continue
            pairs.append(_pair(who, task, base, ours))
    complete = [p for p in pairs if p["status"] == "complete"]
    reductions = [
        p["reduction_percent"] for p in complete if p["reduction_percent"] is not None
    ]
    setup: dict[str, dict[str, Any]] = {}
    for tool in TOOLS:
        per_person = {
            r.participant: r.setup
            for r in runs
            if r.tool == tool and r.setup is not None
        }
        setup[tool] = {
            "n": len(per_person),
            "median_seconds": _median(list(per_person.values())),
        }
    tasks: dict[str, dict[str, Any]] = {}
    for task in TASKS:
        row: dict[str, Any] = {}
        for tool in TOOLS:
            mine = [r for r in runs if r.tool == tool and r.task == task]
            good = [r.seconds for r in mine if r.success and r.seconds is not None]
            row[tool] = {
                "runs": len(mine),
                "successes": sum(r.success for r in mine),
                "median_seconds": _median([s for s in good if s is not None]),
            }
        tasks[task] = row
    errors = Counter(r.kind for r in runs if not r.success)
    unverified = [
        {"line": r.line, "participant": r.participant, "tool": r.tool, "task": r.task}
        for r in runs
        if r.recorded and r.rescored is None
    ]
    with_unverified = {(u["participant"], u["task"]) for u in unverified}
    disagreements = [
        {
            "line": r.line,
            "participant": r.participant,
            "tool": r.tool,
            "task": r.task,
            "recorded_success": r.recorded,
            "rescored_success": r.rescored,
        }
        for r in runs
        if r.rescored is not None and r.rescored != r.recorded
    ]
    return {
        "synthetic": synthetic,
        "banner": BANNER if synthetic else None,
        "participants": len({r.participant for r in runs}),
        "runs": len(runs),
        "pairs": {
            "total": len(pairs),
            "complete": len(complete),
            "incomplete": len(pairs) - len(complete),
            "details": pairs,
        },
        "setup_seconds": setup,
        "task_seconds": tasks,
        "median_paired_difference_seconds": _median(
            [p["difference_seconds"] for p in complete]
        ),
        "median_reduction_percent": _median(reductions),
        "reduction_pairs": len(reductions),
        "errors": dict(sorted(errors.items())),
        "disagreements": disagreements,
        "unverified_successes": unverified,
        "complete_pairs_with_unverified": sum(
            (p["participant"], p["task"]) in with_unverified for p in complete
        ),
        "participants_with_complete_pair": len({p["participant"] for p in complete}),
    }


def _pair(who: str, task: str, base: Run | None, ours: Run | None) -> dict[str, Any]:
    reasons = []
    for label, run in (("baseline", base), ("kinforge", ours)):
        if run is None:
            reasons.append(f"{label} run missing")
        elif not run.success:
            reasons.append(f"{label} run failed ({run.kind})")
        elif run.seconds is None:
            reasons.append(f"{label} run has no time")
    out: dict[str, Any] = {
        "participant": who,
        "task": task,
        "baseline_tool": base.tool if base else None,
        "status": "incomplete" if reasons else "complete",
        "reasons": reasons,
        "difference_seconds": None,
        "reduction_percent": None,
    }
    if not reasons and base is not None and ours is not None:
        assert base.seconds is not None and ours.seconds is not None
        out["difference_seconds"] = base.seconds - ours.seconds
        if base.seconds > 0:
            out["reduction_percent"] = (
                100.0 * (base.seconds - ours.seconds) / base.seconds
            )
    return out


def _fmt(value: float | None, unit: str = "") -> str:
    return "-" if value is None else f"{value:.4g}{unit}"


def render_text(result: Mapping[str, Any]) -> str:
    lines = []
    if result["banner"]:
        lines += [f"*** {result['banner']} ***", ""]
    pairs = result["pairs"]
    lines += [
        f"Participants: {result['participants']}   runs: {result['runs']}",
        f"Pairs: {pairs['total']} total, {pairs['complete']} complete, "
        f"{pairs['incomplete']} incomplete",
        "",
        "Setup (median seconds per tool, over each tool's own participants; not paired):",
    ]
    for tool, row in result["setup_seconds"].items():
        lines.append(f"  {tool:9} n={row['n']:<3} median={_fmt(row['median_seconds'])}")
    lines += ["", "Task seconds (median over successful runs):"]
    for task, row in result["task_seconds"].items():
        cells = "  ".join(
            f"{tool}={_fmt(cell['median_seconds'])} ({cell['successes']}/{cell['runs']} ok)"
            for tool, cell in row.items()
        )
        lines.append(f"  {task:23} {cells}")
    lines += [
        "",
        "Median paired difference (baseline - kinforge), complete pairs: "
        + _fmt(result["median_paired_difference_seconds"], " s"),
        f"Median reduction in task time: {_fmt(result['median_reduction_percent'], '%')}"
        f"  (over {result['reduction_pairs']} complete pair(s) with a positive baseline, "
        f"from {result['participants_with_complete_pair']} participant(s))",
        "Errors by kind (failed runs): "
        + (", ".join(f"{k}={v}" for k, v in result["errors"].items()) or "none"),
    ]
    incomplete = [p for p in pairs["details"] if p["status"] == "incomplete"]
    if incomplete:
        lines += ["", "Incomplete pairs (never counted as zero):"]
        lines += [
            f"  {p['participant']} {p['task']}: {'; '.join(p['reasons'])}"
            for p in incomplete
        ]
    if result["unverified_successes"]:
        shown = result["unverified_successes"][:10]
        lines += [
            "",
            f"{len(result['unverified_successes'])} success(es) have no reported answers "
            f"(unverified; {result['complete_pairs_with_unverified']} complete pair(s) "
            "rest on one):",
        ]
        lines += [
            f"  line {u['line']} {u['participant']} {u['tool']} {u['task']}"
            for u in shown
        ]
        if len(result["unverified_successes"]) > len(shown):
            lines.append(
                f"  ... and {len(result['unverified_successes']) - len(shown)} more"
            )
    if result["disagreements"]:
        lines += ["", "Recorded success disagrees with the re-scored answers:"]
        lines += [
            f"  line {d['line']} {d['participant']} {d['tool']} {d['task']}: "
            f"recorded {d['recorded_success']}, re-scored {d['rescored_success']}"
            for d in result["disagreements"]
        ]
    if result["banner"]:
        lines += ["", f"*** {result['banner']} ***"]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("csv", type=Path, help="results.csv or synthetic.csv")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)
    try:
        runs = read_runs(args.csv)
    except (InputError, OSError) as exc:
        print(f"analyze_benchmark: {exc}", file=sys.stderr)
        return 2
    result = analyze(runs)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        sys.stdout.write(render_text(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
