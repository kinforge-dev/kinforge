"""Time and measure the pipeline on reproducible workcell families.

    python -m benchmarks.run --family chain --sizes 1000,2000,4000 --repeat 5 --out results.jsonl
    python -m benchmarks.run --family all --repeat 3 --out results.jsonl

Each size runs in a fresh subprocess, so its first pass gives cold numbers (no
warm caches, nothing imported lazily yet); the same process then repeats every
stage ``--repeat`` times for warm numbers and runs each stage once more under
``tracemalloc`` for its peak allocation. One JSON line per (family, size) is
appended to ``--out``. A run that hits ``--timeout`` or ``--max-rss-mib`` is
recorded with ``"censored": true`` and the limit, and carries no timings, so a
missing measurement is never read as a zero. Format: docs/performance.md.
"""

from __future__ import annotations

import argparse
import gc
import json
import logging
import os
import platform
import resource
import statistics
import subprocess  # nosec B404
import sys
import tempfile
import threading
import time
import tracemalloc
from collections.abc import Callable, Sequence
from importlib import metadata
from pathlib import Path
from typing import Any

from benchmarks import families

ROOT = Path(__file__).resolve().parents[1]
FORMAT = "kinforge.bench/1"
STAGES = (
    "read_object",
    "load_document",
    "compile",
    "validate",
    "forward_kinematics",
    "render_sdf",
    "render_urdf",
    "broad_phase",
)
MEMORY_LIMIT_EXIT = 97  # the child's exit status when it passed --max-rss-mib


def _rss_mib() -> float:
    """Peak resident set size of this process in MiB."""
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / (1024 * 1024 if sys.platform == "darwin" else 1024)


def _watch_memory(limit_mib: float) -> None:
    """Stop the process, without a result, once its peak RSS passes the limit."""

    def poll() -> None:
        while True:
            if _rss_mib() > limit_mib:
                os._exit(MEMORY_LIMIT_EXIT)
            time.sleep(0.02)

    threading.Thread(target=poll, daemon=True).start()


def _timed(fn: Callable[[], Any]) -> tuple[float, Any]:
    start = time.perf_counter()
    result = fn()
    return time.perf_counter() - start, result


def _cold_pass(
    path: Path,
) -> tuple[Any, dict[str, float], dict[str, Callable[[], Any]]]:
    """Run every stage once in pipeline order, timing each, on a fresh process.

    Each stage's input is the output of the one before it. Returns the compiled
    model, the cold seconds and one callable per stage with its input held, for
    the warm and memory passes.
    """
    from kinforge.analysis import world_bounds
    from kinforge.compiler.compiler_v1 import compile_v1
    from kinforge.compiler.kinematics import forward_kinematics
    from kinforge.exporters.sdf import render_sdf
    from kinforge.exporters.urdf import render_urdf
    from kinforge.parser.loader import load_document, read_object

    cold: dict[str, float] = {}
    cold["read_object"], _ = _timed(lambda: read_object(path))
    cold["load_document"], parsed = _timed(lambda: load_document(path))
    cold["compile"], model = _timed(lambda: compile_v1(parsed))  # type: ignore[arg-type]
    cold["validate"], _ = _timed(model.validate)
    cold["forward_kinematics"], _ = _timed(lambda: forward_kinematics(model))
    cold["render_sdf"], _ = _timed(lambda: render_sdf(model))
    first = next(iter(model.instances))
    cold["render_urdf"], _ = _timed(lambda: render_urdf(model, instance=first))
    cold["broad_phase"], _ = _timed(lambda: world_bounds(model))
    stages: dict[str, Callable[[], Any]] = {
        "read_object": lambda: read_object(path),
        "load_document": lambda: load_document(path),
        "compile": lambda: compile_v1(parsed),  # type: ignore[arg-type]
        "validate": model.validate,
        "forward_kinematics": lambda: forward_kinematics(model),
        "render_sdf": lambda: render_sdf(model),
        "render_urdf": lambda: render_urdf(model, instance=first),
        "broad_phase": lambda: world_bounds(model),
    }
    return model, cold, stages


def _count_work(stages: dict[str, Callable[[], Any]]) -> dict[str, dict[str, int]]:
    """What each stage does to the model and its kinematic graph, by counting calls.

    ``validate_calls``: calls of ``CompiledModel.validate``. ``graph_validations`` and
    ``edges_checked``: calls of ``KinematicGraph.validate`` and the joints (edges) each
    one checks. ``descendant_walks`` and ``bodies_walked``: calls of
    ``KinematicGraph.descendants`` and the bodies they return. Doubling a sparse family
    should double the edge and body counts and leave the call counts alone.
    """
    from kinforge.compiler.compiled import CompiledModel
    from kinforge.model.graph import KinematicGraph

    total = dict.fromkeys(
        (
            "validate_calls",
            "graph_validations",
            "edges_checked",
            "descendant_walks",
            "bodies_walked",
        ),
        0,
    )
    validate, graph_validate = CompiledModel.validate, KinematicGraph.validate
    descendants = KinematicGraph.descendants

    def counting_validate(self: Any) -> None:
        total["validate_calls"] += 1
        validate(self)

    def counting_graph_validate(self: Any) -> None:
        total["graph_validations"] += 1
        total["edges_checked"] += len(self.joints)
        graph_validate(self)

    def counting_descendants(self: Any, body: str) -> list[str]:
        found = descendants(self, body)
        total["descendant_walks"] += 1
        total["bodies_walked"] += len(found)
        return found

    found: dict[str, dict[str, int]] = {}
    CompiledModel.validate = counting_validate  # type: ignore[method-assign]
    KinematicGraph.validate = counting_graph_validate  # type: ignore[method-assign]
    KinematicGraph.descendants = counting_descendants  # type: ignore[method-assign]
    try:
        for name, fn in stages.items():
            for key in total:
                total[key] = 0
            fn()
            found[name] = dict(total)
    finally:
        CompiledModel.validate = validate  # type: ignore[method-assign]
        KinematicGraph.validate = graph_validate  # type: ignore[method-assign]
        KinematicGraph.descendants = descendants  # type: ignore[method-assign]
    return found


def measure(
    family: str, size: int, seed: int, repeat: int, workdir: Path
) -> dict[str, Any]:
    """Cold, warm and memory numbers of one (family, size), in this process."""
    path = families.write(families.generate(family, size, seed), workdir)
    model, cold, stages = _cold_pass(path)
    warm: dict[str, list[float]] = {name: [] for name in stages}
    for _ in range(repeat):
        for name, fn in stages.items():
            warm[name].append(_timed(fn)[0])
    peaks: dict[str, float] = {}
    for name, fn in stages.items():
        tracemalloc.start()
        fn()
        peaks[name] = tracemalloc.get_traced_memory()[1] / (1024 * 1024)
        tracemalloc.stop()
    work = _count_work(stages)
    sdf = stages["render_sdf"]()
    urdf = stages["render_urdf"]()
    bounds = stages["broad_phase"]()
    counts = {
        "bodies": len(model.bodies),
        "joints": len(model.joints),
        "frames": len(model.frames),
        "instances": len(model.instances),
        "emitted_links": sdf.count(b"<link "),
        "urdf_links": urdf.count(b"<link "),
        "sdf_bytes": len(sdf),
        "candidate_pairs": len(bounds.candidates),
        # over one pass through the pipeline (every stage once, `validate` included)
        "edges_checked": sum(w["edges_checked"] for w in work.values()),
        "bodies_walked": sum(w["bodies_walked"] for w in work.values()),
    }
    return {
        "counts": counts,
        "entities": counts["bodies"] + counts["joints"] + counts["frames"],
        "stages": {
            name: {
                "cold_s": cold[name],
                "median_s": statistics.median(warm[name]),
                "min_s": min(warm[name]),
                "max_s": max(warm[name]),
                "runs": len(warm[name]),
                "peak_mib": peaks[name],
                "validate_calls": (
                    None if name == "validate" else work[name]["validate_calls"]
                ),
                "traversal": {
                    k: v for k, v in work[name].items() if k != "validate_calls"
                },
            }
            for name in stages
        },
        "max_rss_mib": _rss_mib(),
    }


def _versions() -> dict[str, str]:
    found = {}
    for package in ("kinforge", "pydantic", "defusedxml"):
        try:
            found[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            found[package] = "unknown"
    return found


def _commit() -> str | None:
    try:
        out = subprocess.run(  # nosec B603 B607
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def environment() -> dict[str, Any]:
    """Where a result was measured."""
    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "versions": _versions(),
        "commit": _commit(),
    }


def run_one(
    family: str,
    size: int,
    *,
    seed: int = 0,
    repeat: int = 3,
    timeout: float | None = None,
    max_rss_mib: float | None = None,
    no_gc: bool = False,
    env: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Measure one (family, size) in a fresh subprocess and return its record."""
    record: dict[str, Any] = {
        "format": FORMAT,
        "family": family,
        "size": size,
        "seed": seed,
        "repeat": repeat,
        "gc": not no_gc,
        "sparse": families.FAMILIES[family].sparse,
        "env": env if env is not None else environment(),
        "censored": False,
        "limit": None,
    }
    command = [
        sys.executable,
        "-m",
        "benchmarks.run",
        "--child",
        family,
        str(size),
        "--seed",
        str(seed),
        "--repeat",
        str(repeat),
    ]
    if no_gc:
        command.append("--no-gc")
    if max_rss_mib is not None:
        command += ["--max-rss-mib", str(max_rss_mib)]

    def censor(kind: str, limit: float | None) -> dict[str, Any]:
        record.update(
            censored=True,
            limit={
                "kind": kind,
                "value": limit,
                "unit": "s" if kind == "timeout" else "MiB",
            },
            entities=None,
            counts=None,
            stages=None,
            max_rss_mib=None,
        )
        return record

    try:
        done = subprocess.run(  # nosec B603
            command,
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return censor("timeout", timeout)
    if done.returncode == MEMORY_LIMIT_EXIT:
        return censor("memory", max_rss_mib)
    if done.returncode != 0:
        raise RuntimeError(
            f"{family} at {size} failed (exit {done.returncode}):\n{done.stderr[-2000:]}"
        )
    record.update(json.loads(done.stdout.strip().splitlines()[-1]))
    return record


def _ratio(after: float, before: float) -> str:
    return f"{after / before:5.2f}x" if before > 0 else "    -"


def summarize(records: Sequence[dict[str, Any]]) -> str:
    """Median time, growth per doubling and the work counts, per family."""
    lines: list[str] = []
    for family, collector in dict.fromkeys((r["family"], r["gc"]) for r in records):
        rows = sorted(
            (r for r in records if (r["family"], r["gc"]) == (family, collector)),
            key=lambda r: r["size"],
        )
        lines += [
            f"{family}, gc {'on' if collector else 'off'} (median of "
            f"{rows[0]['repeat']} warm runs; ms and growth when the size doubles; "
            "a censored run has no numbers)",
            f"{'size':>6} {'entities':>8} {'links':>8} {'edges':>8} {'walked':>8} {'pairs':>8}"
            + "".join(f" {s:>20}" for s in STAGES),
        ]
        prev: dict[str, Any] | None = None
        for r in rows:
            if r["censored"]:
                limit = r["limit"]
                lines.append(
                    f"{r['size']:6d} censored: {limit['kind']} limit {limit['value']} {limit['unit']}"
                )
                prev = None
                continue
            counts = r["counts"]
            cells = []
            for stage in STAGES:
                ms = r["stages"][stage]["median_s"] * 1e3
                grow = ""
                if prev is not None and r["size"] == 2 * prev["size"]:
                    grow = " " + _ratio(ms, prev["stages"][stage]["median_s"] * 1e3)
                cells.append(f"{ms:10.2f}{grow:>9}")
            lines.append(
                f"{r['size']:6d} {r['entities']:8d} {counts['emitted_links']:8d} "
                f"{counts['edges_checked']:8d} {counts['bodies_walked']:8d} "
                f"{counts['candidate_pairs']:8d} " + " ".join(cells)
            )
            prev = r
        lines.append("")
    return "\n".join(lines).rstrip()


def _sizes(raw: str) -> list[int]:
    sizes = [int(p) for p in raw.split(",") if p.strip()]
    if not sizes or any(n <= 0 for n in sizes):
        raise argparse.ArgumentTypeError("sizes must be positive integers")
    return sizes


def _child(args: argparse.Namespace) -> int:
    family, size = args.child
    if args.max_rss_mib is not None:
        _watch_memory(args.max_rss_mib)
    logging.disable(logging.CRITICAL)  # the exporters warn once per body; not timed
    if args.no_gc:
        gc.disable()
    with tempfile.TemporaryDirectory() as tmp:
        result = measure(family, int(size), args.seed, args.repeat, Path(tmp))
    print(json.dumps(result, sort_keys=True))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--family", choices=(*families.FAMILIES, "all"), default="chain"
    )
    parser.add_argument("--sizes", type=_sizes, default=None)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--out", metavar="PATH", help="append one JSON line per run")
    parser.add_argument("--timeout", type=float, default=None, metavar="SECONDS")
    parser.add_argument("--max-rss-mib", type=float, default=None, metavar="MIB")
    parser.add_argument("--no-gc", action="store_true", help="disable the cyclic GC")
    parser.add_argument(
        "--child", nargs=2, metavar=("FAMILY", "SIZE"), help=argparse.SUPPRESS
    )
    args = parser.parse_args(argv)
    if args.repeat < 1:
        parser.error("--repeat must be at least 1")
    if args.child:
        return _child(args)
    names = list(families.FAMILIES) if args.family == "all" else [args.family]
    env = environment()
    out = Path(args.out) if args.out else None
    records = []
    for name in names:
        for size in args.sizes or families.FAMILIES[name].sizes:
            record = run_one(
                name,
                size,
                seed=args.seed,
                repeat=args.repeat,
                timeout=args.timeout,
                max_rss_mib=args.max_rss_mib,
                no_gc=args.no_gc,
                env=env,
            )
            records.append(record)
            if out is not None:
                with out.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(record, sort_keys=True) + "\n")
    print(summarize(records))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
