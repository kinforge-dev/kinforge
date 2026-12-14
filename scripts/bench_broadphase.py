#!/usr/bin/env python3
"""Count broad-phase candidates against all body pairs on grids of warehouse carts.

    python scripts/bench_broadphase.py [--grid N] [--spacing M ...] [--margin M]

Each cart is the ``warehouse_cart`` assembly of ``examples/warehouse_world.json``
(a base and a payload body joined by a fixed joint), so ``N x N`` carts give
``2 N^2`` bodies. For each spacing it prints the number of body pairs, the pairs
the broad phase excludes because their links are connected, the candidates that
remain, and the share of all pairs that are candidates. Candidates are an upper
bound on contacts, never proof of one. The numbers are deterministic, so they can
be compared across runs; #60's scaling harness can reuse ``cart_grid``.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from kinforge import api
from kinforge.analysis import candidate_pairs, world_bounds
from kinforge.compiler.compiled import CompiledModel

ROOT = Path(__file__).resolve().parent.parent
WAREHOUSE = ROOT / "examples" / "warehouse_world.json"
CART_Z = 0.15  # the cart base sits on the floor, as in the example


@dataclass(frozen=True)
class Row:
    spacing: float
    carts: int
    bodies: int
    all_pairs: int
    connected: int
    candidates: int

    @property
    def share(self) -> float:
        return self.candidates / self.all_pairs if self.all_pairs else 0.0


def cart_grid(grid: int, spacing: float) -> CompiledModel:
    """A ``grid x grid`` arrangement of warehouse carts, ``spacing`` metres apart."""
    data = json.loads(WAREHOUSE.read_text(encoding="utf-8"))
    data["instances"] = [
        {
            "name": f"cart_{i}_{j}",
            "assembly": "warehouse_cart",
            "namespace": f"carts/{i}_{j}",
            "pose": {"xyz": [i * spacing, j * spacing, CART_Z], "rpy": [0.0, 0.0, 0.0]},
        }
        for i in range(grid)
        for j in range(grid)
    ]
    with tempfile.TemporaryDirectory(prefix="kinforge-bench-") as directory:
        path = Path(directory) / "grid.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return api.compile(api.load(path))


def measure(grid: int, spacing: float, margin: float) -> Row:
    model = cart_grid(grid, spacing)
    report = world_bounds(model, margin=margin)
    bodies = [b for b in report.bodies if b.bounds is not None]
    n = len(bodies)
    all_pairs = n * (n - 1) // 2
    with_connected = candidate_pairs(
        model, bodies, margin=margin, include_connected=True
    )
    return Row(
        spacing,
        grid * grid,
        n,
        all_pairs,
        len(with_connected) - len(report.candidates),
        len(report.candidates),
    )


def render(rows: list[Row], grid: int, margin: float) -> str:
    lines = [
        f"Broad phase on {grid} x {grid} warehouse carts, margin {margin:g} m",
        "",
        f"{'spacing (m)':>12} {'carts':>6} {'bodies':>7} {'all pairs':>10} "
        f"{'connected':>10} {'candidates':>11} {'share':>7}",
    ]
    for row in rows:
        lines.append(
            f"{row.spacing:>12g} {row.carts:>6} {row.bodies:>7} {row.all_pairs:>10} "
            f"{row.connected:>10} {row.candidates:>11} {row.share:>7.1%}"
        )
    lines += [
        "",
        "connected: pairs of directly jointed or fixed-joint-grouped links, excluded by default.",
        "candidates: pairs whose padded bounds are within the margin; contact is not implied.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--grid", type=int, default=10, help="carts per side (default 10)"
    )
    parser.add_argument(
        "--spacing",
        type=float,
        nargs="+",
        default=[2.0, 0.01],
        help="cart spacings in metres (default: 2 for a sparse and 0.01 for a dense scene)",
    )
    parser.add_argument(
        "--margin", type=float, default=0.0, help="broad-phase margin (m)"
    )
    args = parser.parse_args(argv)
    if args.grid < 1 or args.margin < 0 or any(s <= 0 for s in args.spacing):
        parser.error("grid must be at least 1, margin nonnegative, spacings positive")
    rows = [measure(args.grid, spacing, args.margin) for spacing in args.spacing]
    sys.stdout.write(render(rows, args.grid, args.margin))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
