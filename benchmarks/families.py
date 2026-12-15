"""Seeded generators of workcell documents for the scaling harness.

Every generator returns a schema 1.0 document (a plain dict) and is a pure
function of its arguments: the same size and seed always give the same bytes.
``write`` puts one in a directory.

chain(n, seed)               one assembly holding a serial chain of n revolute joints
wide_tree(n, fanout, seed)   one assembly whose bodies form a balanced tree
repeated_cells(k, seed)      the warehouse world with k carts placed on a grid
dense_scene(n, seed)         n one-box instances scattered so that neighbours overlap

The seed changes the numbers of every family (masses, axes, limits, step lengths,
cart poses, box positions) and never the entity counts.
"""

from __future__ import annotations

import json
import random
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
WAREHOUSE = ROOT / "examples" / "warehouse_world.json"

Document = dict[str, Any]


def _box(size: float) -> dict[str, Any]:
    return {"type": "box", "size": [size, size, size]}


def _assembly(name: str, bodies: list[Document], joints: list[Document]) -> Document:
    return {
        "name": name,
        "root": bodies[0]["name"],
        "bodies": [b["name"] for b in bodies],
        "joints": [j["name"] for j in joints],
    }


def _rng(family: str, seed: int) -> random.Random:
    """One generator per (family, seed); independent of every other family's."""
    return random.Random(f"{family}:{seed}")  # nosec B311 - reproducible layout


def _round(value: float) -> float:
    return round(value, 6)  # so the written bytes do not depend on float noise


def _bodies(n: int, rng: random.Random) -> list[Document]:
    return [
        {"name": f"b{i}", "mass": _round(rng.uniform(0.5, 2.0)), "visual": _box(0.1)}
        for i in range(n + 1)
    ]


def _joint(
    index: int, parent: int, child: int, origin: list[float], rng: random.Random
) -> Document:
    """A revolute joint with a seeded axis (x, y or z) and symmetric limits."""
    return {
        "name": f"j{index}",
        "type": "revolute",
        "parent": f"b{parent}",
        "child": f"b{child}",
        "origin": {"xyz": origin},
        "axis": rng.choice([[1, 0, 0], [0, 1, 0], [0, 0, 1]]),
        "limits": {"lower": -(limit := _round(rng.uniform(0.5, 2.0))), "upper": limit},
    }


def chain(n: int, seed: int = 0) -> Document:
    """A serial chain of n revolute joints: n + 1 bodies, one instance.

    The seed picks each body's mass, each joint's axis and limits and the step
    between bodies (0.11 to 0.2 m, so only neighbours ever touch).
    """
    rng = _rng("chain", seed)
    bodies = _bodies(n, rng)
    joints = [
        _joint(i, i, i + 1, [0, 0, _round(rng.uniform(0.11, 0.2))], rng)
        for i in range(n)
    ]
    return {
        "version": "1.0",
        "model": {"bodies": bodies, "joints": joints, "frames": []},
        "assemblies": [_assembly("chain", bodies, joints)],
        "instances": [{"name": "chain", "assembly": "chain"}],
    }


def wide_tree(n: int, fanout: int = 4, seed: int = 0) -> Document:
    """A balanced tree of n revolute joints with at most ``fanout`` children each.

    Body k sits 0.3 m along x from body 0 and 0.25 to 0.35 m up per level, so no two
    boxes touch and the broad phase has no candidate pairs to report. The seed
    picks masses, axes, limits and the height of each step.
    """
    if fanout < 1:
        raise ValueError("fanout must be at least 1")
    rng = _rng("wide_tree", seed)
    bodies = _bodies(n, rng)
    joints = [
        _joint(
            child,
            (child - 1) // fanout,
            child,
            [
                _round(0.3 * (child - (child - 1) // fanout)),
                0,
                _round(rng.uniform(0.25, 0.35)),
            ],
            rng,
        )
        for child in range(1, n + 1)
    ]
    return {
        "version": "1.0",
        "model": {"bodies": bodies, "joints": joints, "frames": []},
        "assemblies": [_assembly("tree", bodies, joints)],
        "instances": [{"name": "tree", "assembly": "tree"}],
    }


def repeated_cells(k: int, seed: int = 0) -> Document:
    """``examples/warehouse_world.json`` with its carts replaced by k placed on a grid.

    The floor and the shelves stay as they are, so the per-instance link counts
    of the cart can be told apart from the fixed part of the world. Carts sit on a
    1.5 m grid; the seed moves each by up to 0.1 m and turns it by up to 0.3 rad,
    which keeps neighbours apart.
    """
    rng = _rng("repeated_cells", seed)
    doc = json.loads(WAREHOUSE.read_text(encoding="utf-8"))
    kept = [i for i in doc["instances"] if i["assembly"] != "warehouse_cart"]
    side = max(1, int(k**0.5 + 0.999))
    carts = [
        {
            "name": f"cart_{i}",
            "assembly": "warehouse_cart",
            "namespace": f"robots/cart_{i}",
            "pose": {
                "xyz": [
                    _round(1.5 * (i % side) + rng.uniform(-0.1, 0.1)),
                    _round(1.5 * (i // side) + rng.uniform(-0.1, 0.1)),
                    0.15,
                ],
                "rpy": [0, 0, _round(rng.uniform(-0.3, 0.3))],
            },
        }
        for i in range(k)
    ]
    doc["instances"] = kept + carts
    return doc


def dense_scene(n: int, seed: int = 0, spacing: float = 0.15) -> Document:
    """n one-box instances in a cube whose side is ``spacing`` times the cube root of n.

    A box is 0.2 m wide, so the smaller the spacing, the more neighbours overlap
    and the more candidate pairs a broad phase has to report. Positions come
    from ``random.Random(seed)``.
    """
    rng = random.Random(seed)  # nosec B311 - reproducible layout, not security
    side = spacing * max(1.0, n ** (1 / 3))
    body = {
        "name": "block",
        "mass": 1.0,
        "visual": _box(0.2),
        "collision": _box(0.2),
    }
    return {
        "version": "1.0",
        "model": {"bodies": [body], "joints": [], "frames": []},
        "assemblies": [_assembly("block", [body], [])],
        "instances": [
            {
                "name": f"block_{i}",
                "assembly": "block",
                "namespace": f"b{i}",
                "pose": {
                    "xyz": [round(rng.uniform(0, side), 6) for _ in range(3)],
                    "rpy": [0, 0, 0],
                },
            }
            for i in range(n)
        ],
    }


@dataclass(frozen=True)
class Family:
    """A generator, the sizes to try by default and how the size counts entities."""

    name: str
    make: Callable[..., Document]
    sizes: tuple[int, ...]
    sparse: bool  # False when the output is dense by design (many contacts)
    description: str


FAMILIES: dict[str, Family] = {
    f.name: f
    for f in (
        Family("chain", chain, (250, 500, 1000, 2000, 4000), True, "serial chain"),
        Family(
            "wide_tree", wide_tree, (250, 500, 1000, 2000, 4000), True, "balanced tree"
        ),
        Family(
            "repeated_cells",
            repeated_cells,
            (250, 500, 1000, 2000, 4000),
            True,
            "warehouse carts on a grid",
        ),
        Family(
            "dense_scene",
            dense_scene,
            (100, 200, 400, 800, 1600),
            False,
            "overlapping boxes",
        ),
    )
}


def generate(family: str, size: int, seed: int = 0) -> Document:
    """The document of ``family`` at ``size``; ``seed`` matters to seeded families."""
    return FAMILIES[family].make(size, seed=seed)


def write(doc: Document, directory: Path, name: str = "model.json") -> Path:
    """Write ``doc`` as JSON (sorted keys, so the bytes are reproducible)."""
    path = directory / name
    path.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return path
