"""Strategies that return plain JSON dicts: kinematic trees, placed assemblies, and
documents broken in exactly one way.

Values are decimals with three digits (integers divided by 1000) so a shrunk
failing example is short enough to read and paste into a regression test.
Nothing here imports Kinforge: a generated case must not be validated by the
code it tests.
"""

from __future__ import annotations

import copy
from typing import Any

from hypothesis import strategies as st
from hypothesis_support import load_profile

load_profile()

JOINT_TYPES = ("fixed", "revolute", "prismatic")


def _decimal(low: int, high: int) -> st.SearchStrategy[float]:
    return st.integers(low, high).map(lambda value: value / 1000)


coordinate = _decimal(-2000, 2000)
angle = _decimal(-3141, 3141)
positive = _decimal(100, 5000)
xyz = st.tuples(coordinate, coordinate, coordinate).map(list)
rpy = st.tuples(angle, angle, angle).map(list)
poses = st.fixed_dictionaries({"xyz": xyz, "rpy": rpy})


@st.composite
def axes(draw: st.DrawFn) -> list[float]:
    """A joint axis that is not near zero (the compiler refuses a zero axis)."""
    parts = draw(st.tuples(*[_decimal(-1000, 1000)] * 3))
    if sum(part * part for part in parts) < 0.04:
        parts = (1.0, parts[1], parts[2])
    return list(parts)


@st.composite
def trees(draw: st.DrawFn, max_bodies: int = 10, min_bodies: int = 2) -> dict[str, Any]:
    """A model dict: one rooted tree of ``b0 .. bN`` joined by ``j1 .. jN``, plus frames.

    Each body after the first hangs from an earlier one, so the graph is a tree with
    root ``b0`` by construction. Joint types are mixed; revolute and prismatic joints
    get an axis and limits.
    """
    count = draw(st.integers(min_bodies, max_bodies))
    bodies = [{"name": f"b{i}", "mass": draw(positive)} for i in range(count)]
    joints = []
    for child in range(1, count):
        kind = draw(st.sampled_from(JOINT_TYPES))
        joint: dict[str, Any] = {
            "name": f"j{child}",
            "type": kind,
            "parent": f"b{draw(st.integers(0, child - 1))}",
            "child": f"b{child}",
            "origin": draw(poses),
        }
        if kind != "fixed":
            low, high = draw(st.integers(0, 3000)), draw(st.integers(1, 3000))
            joint["axis"] = draw(axes())
            # The limits contain zero, so the zero state is always a legal state.
            joint["limits"] = {"lower": -low / 1000, "upper": high / 1000}
        joints.append(joint)
    frames = [
        {
            "name": f"f{k}",
            "attached_to": f"b{draw(st.integers(0, count - 1))}",
            "pose": draw(poses),
        }
        for k in range(draw(st.integers(0, 3)))
    ]
    return {"bodies": bodies, "joints": joints, "frames": frames}


@st.composite
def implicit_documents(draw: st.DrawFn, max_bodies: int = 10) -> dict[str, Any]:
    """A version 0.1 document with a model and no assemblies or instances."""
    return {"version": "0.1", "model": draw(trees(max_bodies))}


@st.composite
def documents(
    draw: st.DrawFn, max_instances: int = 3, max_bodies: int = 8, min_instances: int = 1
) -> dict[str, Any]:
    """A version 1.0 document: one assembly placed several times.

    Instances have distinct names and namespaces and mixed poses.
    """
    model = draw(trees(max_bodies))
    count = draw(st.integers(min_instances, max_instances))
    return {
        "version": "1.0",
        "model": model,
        "assemblies": [
            {
                "name": "asm",
                "root": "b0",
                "bodies": [b["name"] for b in model["bodies"]],
                "joints": [j["name"] for j in model["joints"]],
            }
        ],
        "instances": [
            {
                "name": f"inst{i}",
                "namespace": f"ns{i}",
                "assembly": "asm",
                "pose": draw(poses),
            }
            for i in range(count)
        ],
    }


def _ancestors(model: dict[str, Any], body: str) -> list[str]:
    """Bodies above ``body`` in the tree, nearest first (computed from the dict)."""
    parent = {j["child"]: j["parent"] for j in model["joints"]}
    chain = []
    while body in parent:
        body = parent[body]
        chain.append(body)
    return chain


@st.composite
def back_edges(
    draw: st.DrawFn, max_bodies: int = 10
) -> tuple[dict[str, Any], dict[str, Any]]:
    """An implicit tree plus one extra joint from a body up to one of its ancestors.

    The joint is named ``back``. The graph then has a cycle, or a body with two
    parents; either way the compiler must refuse it with ``KF307`` and name ``back``.
    Returns ``(document, expectation)``.
    """
    document = draw(implicit_documents(max_bodies))
    model = document["model"]
    deep = [b["name"] for b in model["bodies"] if _ancestors(model, b["name"])]
    child = draw(st.sampled_from(deep))
    ancestor = draw(st.sampled_from(_ancestors(model, child)))
    model["joints"].append(
        {"name": "back", "type": "fixed", "parent": child, "child": ancestor}
    )
    return document, {"code": "KF307", "needle": "back"}


@st.composite
def detached_cycles(
    draw: st.DrawFn, max_bodies: int = 8
) -> tuple[dict[str, Any], dict[str, Any]]:
    """An implicit tree plus a ring of two or three extra bodies joined to nothing else.

    The ring has no body without a parent, so it is invisible to a search that starts
    at roots, and the tree still has exactly one root. Only a check that visits every
    component finds it. Returns ``(document, expectation)``.
    """
    document = draw(implicit_documents(max_bodies))
    model = document["model"]
    size = draw(st.integers(2, 3))
    names = [f"ring{i}" for i in range(size)]
    model["bodies"] += [{"name": name, "mass": 1.0} for name in names]
    model["joints"] += [
        {
            "name": f"loop{i}",
            "type": "fixed",
            "parent": names[i],
            "child": names[(i + 1) % size],
        }
        for i in range(size)
    ]
    return document, {"code": "KF307", "needle": "Cycle detected"}


MUTATIONS = (
    "duplicate_body",
    "duplicate_joint",
    "unknown_parent",
    "zero_axis",
    "unknown_assembly_body",
    "unreachable_assembly_body",
    "duplicate_instance",
    "unknown_assembly",
)


@st.composite
def broken_documents(
    draw: st.DrawFn,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    """A valid document broken in exactly one way: ``(document, expectation, kind)``.

    ``expectation`` is the diagnostic code and a ``needle`` that must appear in the
    diagnostic's pointer or message (the index of the item that was changed, or the
    name that was invented), so a failure is attributed to the right item.
    """
    document = draw(documents(min_instances=2))
    model = document["model"]
    kind = draw(st.sampled_from(MUTATIONS))
    if kind == "duplicate_body":
        source = draw(st.sampled_from(model["bodies"]))
        model["bodies"].append(copy.deepcopy(source))
        return (
            document,
            {"code": "KF205", "needle": f"/model/bodies/{len(model['bodies']) - 1}"},
            kind,
        )
    if kind == "duplicate_joint":
        source = draw(st.sampled_from(model["joints"]))
        model["joints"].append(copy.deepcopy(source))
        return (
            document,
            {"code": "KF205", "needle": f"/model/joints/{len(model['joints']) - 1}"},
            kind,
        )
    if kind == "unknown_parent":
        index = draw(st.integers(0, len(model["joints"]) - 1))
        model["joints"][index]["parent"] = "ghost"
        return (
            document,
            {"code": "KF201", "needle": f"/model/joints/{index}/parent"},
            kind,
        )
    if kind == "zero_axis":
        movable = [i for i, j in enumerate(model["joints"]) if j["type"] != "fixed"]
        if not movable:  # make one so that the mutation is always possible
            model["joints"][0].update(
                type="revolute",
                axis=[1.0, 0.0, 0.0],
                limits={"lower": -1.0, "upper": 1.0},
            )
            movable = [0]
        index = draw(st.sampled_from(movable))
        model["joints"][index]["axis"] = [0.0, 0.0, 0.0]
        return (
            document,
            {"code": "KF103", "needle": f"/model/joints/{index}/axis"},
            kind,
        )
    if kind == "unknown_assembly_body":
        document["assemblies"][0]["bodies"].append("ghost")
        return document, {"code": "KF103", "needle": "ghost"}, kind
    if kind == "unreachable_assembly_body":
        model["bodies"].append({"name": "island", "mass": 1.0})
        document["assemblies"][0]["bodies"].append("island")
        return document, {"code": "KF306", "needle": "island"}, kind
    if kind == "duplicate_instance":
        document["instances"][1]["name"] = document["instances"][0]["name"]
        return document, {"code": "KF301", "needle": "/instances/1/name"}, kind
    document["instances"][draw(st.integers(0, len(document["instances"]) - 1))][
        "assembly"
    ] = "nowhere"
    return document, {"code": "KF103", "needle": "nowhere"}, kind


@st.composite
def shuffled(draw: st.DrawFn, document: dict[str, Any]) -> dict[str, Any]:
    """The same document with every list of independent definitions reordered."""
    other = copy.deepcopy(document)
    for holder, key in (
        (other["model"], "bodies"),
        (other["model"], "joints"),
        (other["model"], "frames"),
        (other, "instances"),
        (other["assemblies"][0], "bodies"),
        (other["assemblies"][0], "joints"),
        (other, "assemblies"),
    ):
        holder[key] = draw(st.permutations(holder[key]))
    return other
