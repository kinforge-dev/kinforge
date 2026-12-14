"""Property tests: generated trees, placements and broken documents against oracles
that do not share code with the compiler.

Profiles, seeds and the replay command are in CONTRIBUTING.md. The oracles use plain
lists and ``math``; nothing below calls ``Transform`` except the identity property,
which is about ``Transform`` itself.
"""

from __future__ import annotations

import copy
import os
import xml.etree.ElementTree as ET  # nosec B405 - parses bytes this test just rendered
from math import cos, pi, sin, sqrt

import pytest

if os.environ.get("KINFORGE_REQUIRE_HYPOTHESIS") == "1":
    import hypothesis  # noqa: F401  (a missing install must fail in CI, not skip)
else:
    pytest.importorskip("hypothesis", reason="hypothesis is a test extra")

from hypothesis import example, given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402
from strategies import (  # noqa: E402
    back_edges,
    broken_documents,
    detached_cycles,
    documents,
    implicit_documents,
    poses,
    shuffled,
)

from kinforge import api  # noqa: E402
from kinforge.compiler.kinematics import forward_kinematics  # noqa: E402
from kinforge.errors import KinforgeError  # noqa: E402
from kinforge.exporters.sdf import render_sdf  # noqa: E402
from kinforge.exporters.urdf import render_urdf  # noqa: E402
from kinforge.model.pose import Pose, Transform  # noqa: E402
from kinforge.parser.loader import parse_object  # noqa: E402

Matrix = list[list[float]]


def build(document: dict):
    return api.compile(parse_object(copy.deepcopy(document)))


def diagnostics(document: dict) -> list:
    """The diagnostics of a document the compiler refuses; fail if it accepts it."""
    try:
        build(document)
    except KinforgeError as exc:
        return list(exc.diagnostics)
    raise AssertionError("the compiler accepted a document that was broken on purpose")


# --- an independent kinematics oracle: 4x4 matrices written from docs/transforms.md ----


def identity() -> Matrix:
    return [[1.0 if i == j else 0.0 for j in range(4)] for i in range(4)]


def multiply(a: Matrix, b: Matrix) -> Matrix:
    return [
        [sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)
    ]


def from_pose(pose: dict | None) -> Matrix:
    """Fixed-axis roll, pitch, yaw: R = Rz(yaw) Ry(pitch) Rx(roll), then the translation."""
    pose = pose or {}
    x, y, z = pose.get("xyz", (0.0, 0.0, 0.0))
    roll, pitch, yaw = pose.get("rpy", (0.0, 0.0, 0.0))
    rx = [[1, 0, 0], [0, cos(roll), -sin(roll)], [0, sin(roll), cos(roll)]]
    ry = [[cos(pitch), 0, sin(pitch)], [0, 1, 0], [-sin(pitch), 0, cos(pitch)]]
    rz = [[cos(yaw), -sin(yaw), 0], [sin(yaw), cos(yaw), 0], [0, 0, 1]]
    r = [
        [
            sum(rz[i][k] * sum(ry[k][m] * rx[m][j] for m in range(3)) for k in range(3))
            for j in range(3)
        ]
        for i in range(3)
    ]
    return [r[0] + [x], r[1] + [y], r[2] + [z], [0.0, 0.0, 0.0, 1.0]]


def motion(joint: dict, value: float) -> Matrix:
    """The joint's own motion: a rotation about, or a slide along, its unit axis."""
    if joint["type"] == "fixed" or value == 0.0:
        return identity()
    ax, ay, az = joint["axis"]
    norm = sqrt(ax * ax + ay * ay + az * az)
    ax, ay, az = ax / norm, ay / norm, az / norm
    if joint["type"] == "prismatic":
        out = identity()
        out[0][3], out[1][3], out[2][3] = ax * value, ay * value, az * value
        return out
    c, s, t = cos(value), sin(value), 1 - cos(value)  # Rodrigues
    return [
        [t * ax * ax + c, t * ax * ay - s * az, t * ax * az + s * ay, 0.0],
        [t * ax * ay + s * az, t * ay * ay + c, t * ay * az - s * ax, 0.0],
        [t * ax * az - s * ay, t * ay * az + s * ax, t * az * az + c, 0.0],
        [0.0, 0.0, 0.0, 1.0],
    ]


def world_poses(
    document: dict, instance: dict, state: dict[str, float]
) -> dict[str, Matrix]:
    """World matrices of every body and frame of one instance, key = ``ns/name``."""
    model = document["model"]
    prefix = instance["namespace"] + "/"
    world = {"b0": from_pose(instance.get("pose"))}
    pending = list(model["joints"])
    while pending:  # parents are always earlier bodies, so one pass per level suffices
        rest = []
        for joint in pending:
            if joint["parent"] in world:
                world[joint["child"]] = multiply(
                    multiply(world[joint["parent"]], from_pose(joint.get("origin"))),
                    motion(joint, state.get(joint["name"], 0.0)),
                )
            else:
                rest.append(joint)
        pending = rest
    for frame in model["frames"]:
        world[frame["name"]] = multiply(
            world[frame["attached_to"]], from_pose(frame["pose"])
        )
    return {prefix + name: matrix for name, matrix in world.items()}


def matrix_of(transform: Transform) -> Matrix:
    return [
        list(transform.rotation[i]) + [transform.translation[i]] for i in range(3)
    ] + [[0.0, 0.0, 0.0, 1.0]]


def assert_close(got: Matrix, want: Matrix, tolerance: float = 1e-9) -> None:
    for i in range(4):
        for j in range(4):
            assert abs(got[i][j] - want[i][j]) <= tolerance, (got, want)


# --- properties -------------------------------------------------------------------------


@given(implicit_documents())
def test_a_valid_tree_has_exactly_one_root(document):
    model = document["model"]
    bodies, joints = len(model["bodies"]), len(model["joints"])
    children = {j["child"] for j in model["joints"]}
    expected_roots = [b["name"] for b in model["bodies"] if b["name"] not in children]
    assert len(expected_roots) == bodies - joints == 1  # the oracle, from the dict
    compiled = build(document)
    assert compiled.graph().roots() == expected_roots
    assert len(compiled.bodies) == bodies and len(compiled.joints) == joints


@given(back_edges())
# The shape the issue describes: a cycle through the root, and one that skips it.
@example(
    (
        {
            "version": "0.1",
            "model": {
                "bodies": [{"name": "b0", "mass": 1.0}, {"name": "b1", "mass": 1.0}],
                "joints": [
                    {"name": "j1", "type": "fixed", "parent": "b0", "child": "b1"},
                    {"name": "back", "type": "fixed", "parent": "b1", "child": "b0"},
                ],
                "frames": [],
            },
        },
        {"code": "KF307", "needle": "back"},
    )
)
def test_a_back_edge_is_a_cycle_or_a_second_parent_and_names_its_joint(case):
    document, expected = case
    found = diagnostics(document)
    assert [d.code for d in found] == [expected["code"]]
    assert expected["needle"] in found[0].message  # the cycle path or the two parents


@given(detached_cycles())
def test_a_cycle_detached_from_the_root_is_refused_and_names_its_joints(case):
    document, expected = case
    found = diagnostics(document)
    assert [d.code for d in found] == [expected["code"]]
    assert expected["needle"] in found[0].message
    assert "loop" in found[0].message  # the joints of the ring are in the witness


@given(broken_documents())
def test_each_mutation_fails_with_its_code_and_names_the_changed_item(case):
    document, expected, kind = case
    found = diagnostics(document)
    assert expected["code"] in {d.code for d in found}, (kind, [d.code for d in found])
    assert any(
        expected["needle"] in f"{d.pointer} {d.message}"
        for d in found
        if d.code == expected["code"]
    ), (kind, [(d.code, d.pointer, d.message) for d in found])


@given(poses)
def test_a_transform_composed_with_its_inverse_is_the_identity(pose):
    transform = Transform.from_pose(
        Pose(xyz=tuple(pose["xyz"]), rpy=tuple(pose["rpy"]))
    )
    for composed in (
        transform.compose(transform.inverse()),
        transform.inverse().compose(transform),
    ):
        assert_close(matrix_of(composed), identity(), 1e-10)


@given(st.data())
def test_permuting_independent_definitions_leaves_the_bytes_unchanged(data):
    document = data.draw(documents(max_instances=3))
    other = data.draw(shuffled(document))
    first, second = build(document), build(other)
    assert render_sdf(first) == render_sdf(second)
    for instance in sorted(first.instances):
        assert render_urdf(first, instance=instance) == render_urdf(
            second, instance=instance
        )


@given(st.data())
def test_moving_one_instance_leaves_every_other_instance_where_it_was(data):
    document = data.draw(documents(min_instances=2, max_instances=4))
    moved = copy.deepcopy(document)
    target = data.draw(st.integers(0, len(moved["instances"]) - 1))
    moved["instances"][target]["pose"] = data.draw(poses)
    before = forward_kinematics(build(document), mode="zero")
    after = forward_kinematics(build(moved), mode="zero")
    for index, instance in enumerate(document["instances"]):
        prefix = instance["namespace"] + "/"
        owned = [key for key in before.world if key.startswith(prefix)]
        assert owned, prefix
        if index != target:
            assert {k: before.world[k] for k in owned} == {
                k: after.world[k] for k in owned
            }


@given(st.data())
def test_each_instance_owns_its_bodies_and_frames_as_sdf_links(data):
    document = data.draw(documents(max_instances=3))
    root = ET.fromstring(render_sdf(build(document)))  # nosec B314
    expected = len(document["assemblies"][0]["bodies"]) + len(
        document["model"]["frames"]
    )
    models = {m.get("name"): m for m in root.iter("model")}
    assert set(models) == {i["name"] for i in document["instances"]}
    for instance in document["instances"]:
        links = [link.get("name") for link in models[instance["name"]].findall("link")]
        assert len(links) == len(set(links)) == expected
        assert all(name.startswith(instance["namespace"] + "/") for name in links)


@given(st.data())
def test_forward_kinematics_equals_a_matrix_product_written_in_the_test(data):
    document = data.draw(documents(max_instances=2))

    def inside(limits: dict, steps: int) -> float:
        """A value in [lower, upper]; clamped, since lower + span * 1.0 can round past upper."""
        value = limits["lower"] + (limits["upper"] - limits["lower"]) * steps / 1000
        return min(limits["upper"], max(limits["lower"], value))

    state = {
        joint["name"]: inside(joint["limits"], data.draw(st.integers(0, 1000)))
        for joint in document["model"]["joints"]
        if joint["type"] != "fixed"
    }
    compiled = build(document)
    overrides = {
        instance["namespace"] + "/" + name: value
        for instance in document["instances"]
        for name, value in state.items()
    }
    result = forward_kinematics(compiled, mode="zero", overrides=overrides)
    for instance in document["instances"]:
        for key, want in world_poses(document, instance, state).items():
            assert_close(matrix_of(result.world[key]), want)


# --- the generators can expose the fault the issue names ------------------------------------


def test_skipping_the_cycle_check_is_found_and_shrunk(monkeypatch):
    """Inject the fault: the kinematic graph no longer looks for cycles.

    A back edge is still refused (a tree without a root, or a body with two
    parents, is caught elsewhere), so the fault is invisible to it. A ring that is
    detached from the tree is not: ``hypothesis.find`` searches for a generated one
    that the compiler accepts, and shrinks it to the smallest: a two-body tree and
    a two-body ring.
    """
    from hypothesis import find

    from kinforge.model import graph

    def accepted(case):
        try:
            build(case[0])
        except KinforgeError:
            return False
        return True

    options = settings(max_examples=400, derandomize=True, database=None)
    with pytest.raises(Exception, match="No examples found"):  # the real check holds
        find(detached_cycles(), accepted, settings=options)
    monkeypatch.setattr(graph, "_validate_no_cycles", lambda outgoing: None)
    document = find(detached_cycles(), accepted, settings=options)[0]
    assert [b["name"] for b in document["model"]["bodies"]] == [
        "b0",
        "b1",
        "ring0",
        "ring1",
    ]
    assert [j["name"] for j in document["model"]["joints"]] == ["j1", "loop0", "loop1"]
    monkeypatch.undo()
    with pytest.raises(KinforgeError, match="Cycle detected"):
        build(document)
