"""Benchmark analysis stages on reproducible workcell and chain families.

Families
--------
cells(n)  n placements of the ``arm`` assembly from examples/dual_arm.json
chain(n)  one assembly holding a serial chain of n revolute joints

Stages: load, compile, forward_kinematics, inspect_model, diff.compare,
lint.run_rules and impact.analyze (given a precomputed diff).

    python -m benchmarks.analysis --family cells --sizes 100,200,400,800
    python -m benchmarks.analysis --family chain --sizes 10,100,1000 --profile
"""

from __future__ import annotations

import argparse
import copy
import cProfile
import gc
import json
import pstats
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.lint import run_rules
from kinforge.parser.loader import load_document
from kinforge.review.diff import compare
from kinforge.review.impact import analyze
from kinforge.review.query import inspect_model

ROOT = Path(__file__).resolve().parents[1]
DUAL_ARM = ROOT / "examples" / "dual_arm.json"
FAMILIES = ("cells", "chain")
DEFAULT_SIZES = {
    "cells": (100, 200, 400, 800, 1600),
    "chain": (10, 20, 40, 80, 160, 320, 640, 1000),
}


def cells(n: int) -> dict[str, Any]:
    """n placements of the dual-arm ``arm`` assembly on a 1 m grid."""
    doc = json.loads(DUAL_ARM.read_text(encoding="utf-8"))
    doc["instances"] = [
        {
            "name": f"cell_{i}",
            "namespace": f"c{i}",
            "assembly": "arm",
            "pose": {"xyz": [float(i), 0.0, 0.0], "rpy": [0.0, 0.0, 0.1]},
            "initial_joints": {"shoulder": 0.5},
        }
        for i in range(n)
    ]
    return doc


def chain(n: int) -> dict[str, Any]:
    """A serial chain of n revolute joints, n + 1 bodies, one instance."""
    bodies = [
        {
            "name": f"b{i}",
            "mass": 1.0,
            "visual": {"type": "box", "size": [0.1, 0.1, 0.1]},
        }
        for i in range(n + 1)
    ]
    joints = [
        {
            "name": f"j{i}",
            "type": "revolute",
            "parent": f"b{i}",
            "child": f"b{i + 1}",
            "origin": {"xyz": [0, 0, 0.1]},
            "axis": [0, 1, 0],
            "limits": {"lower": -1.0, "upper": 1.0},
        }
        for i in range(n)
    ]
    return {
        "version": "1.0",
        "model": {"bodies": bodies, "joints": joints, "frames": []},
        "assemblies": [
            {
                "name": "chain",
                "root": "b0",
                "bodies": [b["name"] for b in bodies],
                "joints": [j["name"] for j in joints],
            }
        ],
        "instances": [{"name": "chain", "assembly": "chain"}],
    }


GENERATORS: dict[str, Callable[[int], dict[str, Any]]] = {
    "cells": cells,
    "chain": chain,
}


def edited(doc: dict[str, Any]) -> dict[str, Any]:
    """A head document that changes one body mass and one pose."""
    head = copy.deepcopy(doc)
    head["model"]["bodies"][0]["mass"] += 1.0
    if head["instances"] and "pose" in head["instances"][0]:
        head["instances"][0]["pose"]["xyz"][1] += 0.01
    return head


def moved(doc: dict[str, Any]) -> dict[str, Any]:
    """A head document that moves the root, so impact analysis follows every body."""
    head = copy.deepcopy(doc)
    if head["instances"] and "pose" in head["instances"][0]:
        head["instances"][0]["pose"]["xyz"][0] += 0.05
    else:
        head["model"]["joints"][0]["origin"]["xyz"][2] += 0.05
    return head


STAGES = ("load", "compile", "fk", "inspect", "compare", "lint", "impact")


def build_stages(
    family: str, size: int, workdir: Path
) -> tuple[Any, dict[str, Callable[[], Any]]]:
    """Write the documents and return the compiled model and one callable per stage."""
    doc = GENERATORS[family](size)
    base, head = workdir / "base.json", workdir / "head.json"
    base.write_text(json.dumps(doc), encoding="utf-8")
    head.write_text(json.dumps(edited(doc)), encoding="utf-8")
    shifted = workdir / "moved.json"
    shifted.write_text(json.dumps(moved(doc)), encoding="utf-8")
    parsed = load_document(base)
    model = compile_v1(parsed)  # type: ignore[arg-type]
    diff = compare(base, shifted)
    stages: dict[str, Callable[[], Any]] = {
        "load": lambda: load_document(base),
        "compile": lambda: compile_v1(parsed),  # type: ignore[arg-type]
        "fk": lambda: forward_kinematics(model),
        "inspect": lambda: inspect_model(model),
        "compare": lambda: compare(base, head),
        "lint": lambda: run_rules(model),
        "impact": lambda: analyze(diff),
    }
    return model, stages


@dataclass
class Row:
    size: int
    entities: int
    seconds: dict[str, float] = field(default_factory=dict)


def best_of(repeat: int, fn: Callable[[], Any]) -> float:
    best = float("inf")
    for _ in range(repeat):
        start = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - start)
    return best


def measure(family: str, size: int, repeat: int, workdir: Path) -> Row:
    model, stages = build_stages(family, size, workdir)
    entities = len(model.bodies) + len(model.joints) + len(model.frames)
    row = Row(size, entities)
    for name, fn in stages.items():
        row.seconds[name] = best_of(repeat, fn)
    return row


def format_table(family: str, rows: Sequence[Row], repeat: int) -> str:
    names = list(rows[0].seconds)
    head = f"{family} scaling (best of {repeat}; ms, then growth per doubling)\n"
    head += f"{'size':>6} {'entities':>8}" + "".join(f" {n:>16}" for n in names)
    lines = [head, "-" * len(head.splitlines()[-1])]
    prev: Row | None = None
    for row in rows:
        cells_ = []
        for n in names:
            ms = row.seconds[n] * 1e3
            ratio = ""
            if prev is not None and row.size == 2 * prev.size and prev.seconds[n] > 0:
                ratio = f" {row.seconds[n] / prev.seconds[n]:4.2f}x"
            cells_.append(f"{ms:10.2f}{ratio:>6}")
        lines.append(f"{row.size:6d} {row.entities:8d} " + " ".join(cells_))
        prev = row
    return "\n".join(lines)


def profile(family: str, size: int, stage: str, top: int = 12) -> None:
    """cProfile one stage at one size and print the top cumulative entries."""
    with tempfile.TemporaryDirectory() as tmp:
        _, stages = build_stages(family, size, Path(tmp))
        prof = cProfile.Profile()
        prof.runcall(stages[stage])
    pstats.Stats(prof, stream=sys.stdout).sort_stats("cumulative").print_stats(top)


def _sizes(raw: str) -> list[int]:
    sizes = [int(p) for p in raw.split(",") if p.strip()]
    if not sizes or any(n <= 0 for n in sizes):
        raise argparse.ArgumentTypeError("sizes must be positive integers")
    return sizes


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--family", choices=FAMILIES, required=True)
    parser.add_argument("--sizes", type=_sizes, default=None)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument(
        "--profile",
        metavar="STAGE",
        choices=STAGES,
        help="cProfile STAGE at the largest size instead of timing",
    )
    parser.add_argument(
        "--no-gc",
        action="store_true",
        help="disable the cyclic garbage collector while timing, to separate "
        "collector cost from algorithmic growth",
    )
    args = parser.parse_args(argv)
    sizes = args.sizes or list(DEFAULT_SIZES[args.family])
    if args.profile:
        profile(args.family, max(sizes), args.profile)
        return 0
    if args.no_gc:
        gc.disable()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            rows = [measure(args.family, n, args.repeat, Path(tmp)) for n in sizes]
    finally:
        gc.enable()
    label = f"{args.family}, gc {'off' if args.no_gc else 'on'}"
    print(format_table(label, rows, args.repeat))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
