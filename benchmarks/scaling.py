"""Benchmark compile, SDF render, and URDF render scaling across N placements."""

from __future__ import annotations

import argparse
import functools
import json
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.exporters.sdf import render_sdf
from kinforge.exporters.urdf import render_urdf
from kinforge.parser.models_v0 import DocumentV0

ROOT = Path(__file__).resolve().parents[1]
SIMPLE_ARM = ROOT / "examples" / "simple_arm.json"
DEFAULT_SIZES = (100, 200, 400, 800, 1600, 3200)

T = TypeVar("T")


@dataclass(frozen=True)
class Row:
    """Best-of-N timings (in seconds) for a single placement count."""

    placements: int
    compile_s: float
    render_sdf_s: float
    render_urdf_s: float


def _render_first_urdf(compiled: CompiledModel) -> bytes:
    """URDF holds one robot per file, so render the first instance."""
    return render_urdf(compiled, instance=next(iter(compiled.instances)))


def build_simple_arm_document(
    placements: int, template: dict[str, Any] | None = None
) -> DocumentV0:
    """Create a v0 document with `placements` copies of the simple_arm assembly."""
    base = (
        json.loads(SIMPLE_ARM.read_text(encoding="utf-8"))
        if template is None
        else dict(template)
    )
    assembly_name = base["assemblies"][0]["name"]
    data = {
        "version": base["version"],
        "model": base["model"],
        "assemblies": base["assemblies"],
        "instances": [
            {
                "name": f"arm_{i}",
                "assembly": assembly_name,
                "namespace": f"arm_{i}",
                "pose": {"xyz": [float(i), 0.0, 0.0], "rpy": [0.0, 0.0, 0.0]},
            }
            for i in range(placements)
        ],
    }
    return DocumentV0.model_validate(data)


def best_of(repeat: int, fn: Callable[[], T]) -> tuple[float, T]:
    """Run `fn` `repeat` times with `time.perf_counter` and return `(best_seconds, result)`."""
    best = float("inf")
    last_result: T | None = None
    for _ in range(repeat):
        start = time.perf_counter()
        last_result = fn()
        elapsed = time.perf_counter() - start
        if elapsed < best:
            best = elapsed
    if last_result is None:
        raise ValueError("repeat must be at least 1")
    return best, last_result


def run_benchmark(sizes: Sequence[int] = DEFAULT_SIZES, repeat: int = 3) -> list[Row]:
    """Measure compile, render_sdf, and render_urdf across `sizes`."""
    template = json.loads(SIMPLE_ARM.read_text(encoding="utf-8"))
    rows: list[Row] = []
    for n in sizes:
        doc = build_simple_arm_document(n, template=template)
        compile_s, compiled = best_of(repeat, functools.partial(compile_v0, doc))
        sdf_s, _ = best_of(repeat, functools.partial(render_sdf, compiled))
        urdf_s, _ = best_of(repeat, functools.partial(_render_first_urdf, compiled))
        rows.append(
            Row(
                placements=n,
                compile_s=compile_s,
                render_sdf_s=sdf_s,
                render_urdf_s=urdf_s,
            )
        )
    return rows


def _ratio_str(prev: float | None, curr: float) -> str:
    if prev is None or prev <= 0.0:
        return "    -"
    return f"{curr / prev:4.2f}x"


def format_table(rows: Sequence[Row], repeat: int) -> str:
    """Format timing rows and per-doubling growth factors as a plain-text table."""
    header = (
        f"simple_arm scaling (best of {repeat}, time.perf_counter)\n"
        f"{'N':>6}  {'compile (ms)':>12}  {'x2':>5}  "
        f"{'render_sdf (ms)':>15}  {'x2':>5}  "
        f"{'render_urdf (ms)':>16}  {'x2':>5}"
    )
    rule = "-" * (len(header.splitlines()[-1]))
    lines = [header, rule]
    prev: Row | None = None
    for row in rows:
        doubled = prev is not None and row.placements == 2 * prev.placements
        c_ratio = _ratio_str(
            prev.compile_s if doubled and prev else None, row.compile_s
        )
        s_ratio = _ratio_str(
            prev.render_sdf_s if doubled and prev else None, row.render_sdf_s
        )
        u_ratio = _ratio_str(
            prev.render_urdf_s if doubled and prev else None, row.render_urdf_s
        )
        lines.append(
            f"{row.placements:6d}  "
            f"{row.compile_s * 1e3:12.2f}  {c_ratio:>5}  "
            f"{row.render_sdf_s * 1e3:15.2f}  {s_ratio:>5}  "
            f"{row.render_urdf_s * 1e3:16.2f}  {u_ratio:>5}"
        )
        prev = row
    return "\n".join(lines)


def _parse_sizes(raw: str) -> list[int]:
    sizes = [int(part.strip()) for part in raw.split(",") if part.strip()]
    if not sizes or any(n <= 0 for n in sizes):
        raise argparse.ArgumentTypeError("sizes must be positive integers")
    return sizes


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for the scaling benchmark."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sizes",
        type=_parse_sizes,
        default=list(DEFAULT_SIZES),
        help="Comma-separated placement counts (default: 100,200,400,800,1600,3200)",
    )
    parser.add_argument(
        "--repeat",
        type=int,
        default=3,
        help="Number of repetitions per stage; best time is reported (default: 3)",
    )
    args = parser.parse_args(argv)
    rows = run_benchmark(sizes=args.sizes, repeat=args.repeat)
    print(format_table(rows, repeat=args.repeat))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
