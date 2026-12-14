"""Seeded generators of workcell documents for the scaling harness.

Every generator returns a schema 1.0 document (a plain dict) and is a pure
function of its arguments: the same size and seed always give the same bytes.
``write`` puts one in a directory, ``entities`` counts what it will compile to.

chain(n)               one assembly holding a serial chain of n revolute joints
wide_tree(n, fanout)   one assembly whose bodies form a balanced tree
repeated_cells(k)      the warehouse world with k copies of the cart placed on a grid
dense_scene(n, seed)   n one-box instances scattered so that neighbours overlap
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


def chain(n: int) -> Document:
    """A serial chain of n revolute joints: n + 1 bodies, one instance."""
    bodies = [{"name": f"b{i}", "mass": 1.0, "visual": _box(0.1)} for i in range(n + 1)]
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
        "assemblies": [_assembly("chain", bodies, joints)],
        "instances": [{"name": "chain", "assembly": "chain"}],
    }


def wide_tree(n: int, fanout: int = 4) -> Document:
    """A balanced tree of n revolute joints with at most ``fanout`` children each.

    Body k sits 0.3 m along x from body 0, 0.3 m up per level, so no two boxes
    touch and the broad phase has no candidate pairs to report.
    """
    if fanout < 1:
        raise ValueError("fanout must be at least 1")
    bodies = [{"name": f"b{i}", "mass": 1.0, "visual": _box(0.1)} for i in range(n + 1)]
    joints = []
    for child in range(1, n + 1):
        parent = (child - 1) // fanout
        joints.append(
            {
                "name": f"j{child}",
                "type": "revolute",
                "parent": f"b{parent}",
                "child": f"b{child}",
                "origin": {"xyz": [0.3 * (child - parent), 0, 0.3]},
                "axis": [0, 1, 0],
                "limits": {"lower": -1.0, "upper": 1.0},
            }
        )
    return {
        "version": "1.0",
        "model": {"bodies": bodies, "joints": joints, "frames": []},
        "assemblies": [_assembly("tree", bodies, joints)],
        "instances": [{"name": "tree", "assembly": "tree"}],
    }


def repeated_cells(k: int) -> Document:
    """``examples/warehouse_world.json`` with its carts replaced by k placed on a grid.

    The floor and the shelves stay as they are, so the per-instance link counts
    of the cart can be told apart from the fixed part of the world.
    """
    doc = json.loads(WAREHOUSE.read_text(encoding="utf-8"))
    kept = [i for i in doc["instances"] if i["assembly"] != "warehouse_cart"]
    side = max(1, int(k**0.5 + 0.999))
    carts = [
        {
            "name": f"cart_{i}",
            "assembly": "warehouse_cart",
            "namespace": f"robots/cart_{i}",
            "pose": {
                "xyz": [float(i % side), float(i // side), 0.15],
                "rpy": [0, 0, 0],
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
    spec = FAMILIES[family]
    if family == "dense_scene":
        return spec.make(size, seed)
    return spec.make(size)


def write(doc: Document, directory: Path, name: str = "model.json") -> Path:
    """Write ``doc`` as JSON (sorted keys, so the bytes are reproducible)."""
    path = directory / name
    path.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return path
