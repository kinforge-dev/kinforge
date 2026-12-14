"""Chart time and memory against entity count from a ``results.jsonl``.

    python -m benchmarks.plot results.jsonl --out-dir charts

Writes ``scaling-time.png`` (median warm time per stage, log-log) and
``scaling-memory.png`` (peak allocation per stage and peak process RSS). Needs
matplotlib: ``pip install 'kinforge[bench]'``. Runs with the collector off are not
drawn. Only measured values are drawn: a censored run has none, so it is counted in
the footnote and left off the axes.
Families that are dense by design get their own panels, marked as such.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

Point = tuple[int, float]


def load(path: Path) -> list[dict[str, Any]]:
    """Every record of a JSONL file; a line that is not a benchmark record is an error."""
    records = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        record = json.loads(line)
        if record.get("format") != "kinforge.bench/1":
            raise ValueError(f"{path}:{number}: not a kinforge.bench/1 record")
        records.append(record)
    return records


def _measured(records: Sequence[dict[str, Any]], family: str) -> list[dict[str, Any]]:
    return sorted(
        (r for r in records if r["family"] == family and not r["censored"] and r["gc"]),
        key=lambda r: r["entities"],
    )


def time_series(
    records: Sequence[dict[str, Any]], family: str
) -> dict[str, list[Point]]:
    """Stage -> (entities, median milliseconds) of the family's measured runs."""
    rows = _measured(records, family)
    stages = rows[0]["stages"] if rows else {}
    return {
        stage: [(r["entities"], r["stages"][stage]["median_s"] * 1e3) for r in rows]
        for stage in stages
    }


def memory_series(
    records: Sequence[dict[str, Any]], family: str
) -> dict[str, list[Point]]:
    """Stage -> (entities, peak MiB), plus ``process`` for the peak RSS."""
    rows = _measured(records, family)
    found: dict[str, list[Point]] = {}
    for stage in rows[0]["stages"] if rows else {}:
        found[stage] = [(r["entities"], r["stages"][stage]["peak_mib"]) for r in rows]
    if rows:
        found["process (peak RSS)"] = [(r["entities"], r["max_rss_mib"]) for r in rows]
    return found


def _figure(
    records: Sequence[dict[str, Any]],
    series: Any,
    title: str,
    ylabel: str,
    path: Path,
) -> None:
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError as exc:  # pragma: no cover - needs the optional extra
        raise SystemExit(
            "matplotlib is not installed: pip install 'kinforge[bench]'"
        ) from exc
    names = list(dict.fromkeys(r["family"] for r in records))
    cols = min(2, len(names))
    rows = -(-len(names) // cols)
    fig, grid = plt.subplots(
        rows, cols, figsize=(6.4 * cols, 4.4 * rows), squeeze=False
    )
    axes = [ax for row in grid for ax in row]
    for ax in axes[len(names) :]:
        ax.axis("off")
    for ax, family in zip(axes, names, strict=False):
        for label, points in series(records, family).items():
            ax.plot(
                [x for x, _ in points],
                [y for _, y in points],
                marker="o",
                ms=3,
                lw=1.2,
                label=label,
            )
        dense = not any(r["sparse"] for r in records if r["family"] == family)
        repeat = next(r["repeat"] for r in records if r["family"] == family)
        ax.set(
            xscale="log",
            yscale="log",
            xlabel="entities (bodies + joints + frames)",
            ylabel=ylabel,
            title=f"{family}{' (dense by design)' if dense else ''}\nrepeat {repeat}",
        )
        ax.grid(True, which="both", alpha=0.25)
    axes[0].legend(fontsize=7)
    censored = sum(1 for r in records if r["censored"])
    env = records[0]["env"]
    fig.suptitle(title)
    fig.text(
        0.01,
        0.005,
        f"{env['platform']}, Python {env['python']}, commit {str(env['commit'])[:8]}; "
        f"{censored} censored run(s) not drawn",
        fontsize=7,
    )
    fig.tight_layout(rect=(0, 0.03, 1, 0.95))
    fig.savefig(path, dpi=130)
    plt.close(fig)


def draw(records: Sequence[dict[str, Any]], out_dir: Path) -> list[Path]:
    """Write the two charts to ``out_dir`` and return their paths."""
    if not records:
        raise ValueError("no records to plot")
    out_dir.mkdir(parents=True, exist_ok=True)
    time_png, memory_png = out_dir / "scaling-time.png", out_dir / "scaling-memory.png"
    _figure(
        records, time_series, "Median warm time per stage", "milliseconds", time_png
    )
    _figure(
        records,
        memory_series,
        "Peak memory per stage (tracemalloc) and per process",
        "MiB",
        memory_png,
    )
    return [time_png, memory_png]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("results", type=Path)
    parser.add_argument("--out-dir", type=Path, default=Path("charts"))
    args = parser.parse_args(argv)
    for path in draw(load(args.results), args.out_dir):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
