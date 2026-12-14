"""Independent geometry checks and broad-phase acceptance cases."""

import itertools
import json
import random
from dataclasses import FrozenInstanceError, replace
from math import cos, pi, sin, sqrt
from pathlib import Path

import pytest

from kinforge.analysis import AABB, candidate_pairs, world_bounds
from kinforge.api import compile, load
from kinforge.compiler.compiled import CompiledModel
from kinforge.model.body import Body, Geometry
from kinforge.model.joint import Joint
from kinforge.model.pose import Pose, Transform, Vec3

ROOT = Path(__file__).resolve().parents[1]


def _model(name: str) -> CompiledModel:
    return compile(load(ROOT / "examples" / f"{name}.json"))


def _primitive(geometry: Geometry, pose: Pose) -> CompiledModel:
    root = Body("root")
    target = Body("target", collision=geometry)
    joint = Joint("pose", "fixed", "root", "target", origin=pose)
    return CompiledModel({"root": root, "target": target}, {"pose": joint}, {}, {})


def _assert_box(actual: AABB | None, low: Vec3, high: Vec3) -> None:
    assert actual is not None
    assert actual.minimum == pytest.approx(low, rel=0, abs=1e-12)
    assert actual.maximum == pytest.approx(high, rel=0, abs=1e-12)


def test_rotated_box_has_center_at_the_link_origin() -> None:
    model = _primitive(
        Geometry("box", size=(4, 2, 6)), Pose((1, -2, 3), (0, 0, pi / 4))
    )
    root, target = world_bounds(model).bodies
    assert (root.source, root.bounds, root.reason) == (None, None, "no_geometry")
    xy = 3 / sqrt(2)
    _assert_box(target.bounds, (1 - xy, -2 - xy, 0), (1 + xy, -2 + xy, 6))


def test_rotated_cylinder_has_exact_disk_projection_and_positive_z_center() -> None:
    model = _primitive(
        Geometry("cylinder", radius=2, length=6),
        Pose((1, -2, 3), (0, pi / 4, pi / 4)),
    )
    _, target = world_bounds(model).bodies
    # The transformed axis is (1/2, 1/2, 1/sqrt(2)).
    # The center is three units along it and the disk contributes sqrt(3) in X/Y.
    xy = 1.5 + sqrt(3)
    z = 5 / sqrt(2)
    center_z = 3 + 3 / sqrt(2)
    _assert_box(
        target.bounds,
        (2.5 - xy, -0.5 - xy, center_z - z),
        (2.5 + xy, -0.5 + xy, center_z + z),
    )


def test_seeded_box_bounds_match_all_rotated_corners() -> None:
    rng = random.Random(43)  # nosec B311 - deterministic geometry test data
    size = (1.0, 2.0, 4.0)
    corners = tuple(itertools.product(*[(-side / 2, side / 2) for side in size]))
    for _ in range(24):
        pose = Pose(
            (rng.uniform(-3, 3), rng.uniform(-3, 3), rng.uniform(-3, 3)),
            (rng.uniform(-pi, pi), rng.uniform(-pi, pi), rng.uniform(-pi, pi)),
        )
        transform = Transform.from_pose(pose)
        points = [transform.apply_point(corner) for corner in corners]
        x, y, z = zip(*points, strict=True)
        result = world_bounds(_primitive(Geometry("box", size=size), pose))
        _assert_box(
            result.world.bounds, (min(x), min(y), min(z)), (max(x), max(y), max(z))
        )


def test_dual_arm_world_and_instance_bounds() -> None:
    model = _model("dual_arm")
    for mode in ("default", "zero"):
        report = world_bounds(model, mode=mode)
        assert report.mode == mode
        _assert_box(report.world.bounds, (-0.15, -0.15, -0.05), (2.15, 0.15, 0.45))
        left, right = report.instances
        assert (left.instance, right.instance) == ("left_arm", "right")
        _assert_box(left.aggregate.bounds, (-0.15, -0.15, -0.05), (0.15, 0.15, 0.45))
        _assert_box(right.aggregate.bounds, (1.85, -0.15, -0.05), (2.15, 0.15, 0.45))
        assert [entry.owner for entry in report.bodies] == ["left_arm"] * 2 + [
            "right"
        ] * 2


def test_world_bounds_warehouse_contacts() -> None:
    model = _model("warehouse_world")
    carts_and_shelves = {
        ("robots/cart_1/cart_base", "world/warehouse_floor"),
        ("robots/cart_2/cart_base", "world/warehouse_floor"),
        ("storage/shelf_a/shelf", "world/warehouse_floor"),
        ("storage/shelf_b/shelf", "world/warehouse_floor"),
    }
    payload_contacts = {
        ("robots/cart_1/cart_base", "robots/cart_1/cart_payload"),
        ("robots/cart_2/cart_base", "robots/cart_2/cart_payload"),
    }
    report = world_bounds(model)
    assert {(pair.a, pair.b) for pair in report.candidates} == carts_and_shelves
    assert all(pair.owner_b == "floor" for pair in report.candidates)
    all_contacts = world_bounds(model, include_connected=True)
    assert {
        (p.a, p.b) for p in all_contacts.candidates
    } == carts_and_shelves | payload_contacts
    assert all(p.lower_bound_gap == 0 for p in all_contacts.candidates)

    cart1, cart2 = (
        next(b for b in report.bodies if b.body == name)
        for name in ("robots/cart_1/cart_base", "robots/cart_2/cart_base")
    )
    _assert_box(cart1.bounds, (-3.45, 1.2, 0), (-2.55, 1.8, 0.3))
    hx = 0.45 * cos(1.57) + 0.3 * sin(1.57)
    hy = 0.45 * sin(1.57) + 0.3 * cos(1.57)
    _assert_box(cart2.bounds, (-3 - hx, -1.5 - hy, 0), (-3 + hx, -1.5 + hy, 0.3))


@pytest.mark.parametrize("example", ["dual_arm", "warehouse_world"])
def test_sweep_matches_exhaustive_pairs_and_is_deterministic(example: str) -> None:
    model = _model(example)
    report = world_bounds(model, include_connected=True)
    expected = set()
    for a, b in itertools.combinations(report.bodies, 2):
        assert a.bounds is not None and b.bounds is not None
        if all(
            a.bounds.minimum[i] <= b.bounds.maximum[i]
            and b.bounds.minimum[i] <= a.bounds.maximum[i]
            for i in range(3)
        ):
            expected.add((a.body, b.body))
    assert {(pair.a, pair.b) for pair in report.candidates} == expected

    reordered = replace(
        model,
        bodies=dict(reversed(model.bodies.items())),
        joints=dict(reversed(model.joints.items())),
        instances=dict(reversed(model.instances.items())),
    )
    payload = report.to_json()
    assert world_bounds(reordered, include_connected=True).to_json() == payload
    decoded = json.loads(payload)
    assert decoded["units"] == {"length": "m", "angle": "rad"}
    assert (
        decoded["geometry_convention"] == "link-centered-box-sphere-positive-z-cylinder"
    )
    assert payload == json.dumps(decoded, sort_keys=True, indent=2)
    with pytest.raises(FrozenInstanceError):
        report.margin = 1.0


def test_parent_child_and_transitive_fixed_group_filters() -> None:
    bodies = {
        name: Body(name, collision=Geometry("sphere", radius=1)) for name in "abcd"
    }
    joints = {
        "ab": Joint("ab", "fixed", "a", "b"),
        "bc": Joint("bc", "fixed", "b", "c"),
        "cd": Joint("cd", "revolute", "c", "d", axis=(0, 0, 1)),
    }
    model = CompiledModel(bodies, joints, {}, {})
    report = world_bounds(model)
    assert [(p.a, p.b) for p in report.candidates] == [("a", "d"), ("b", "d")]
    assert {
        (p.a, p.b)
        for p in candidate_pairs(
            model, report.bodies, include_connected=True, exclude=[("c", "a")]
        )
    } == {("a", "b"), ("a", "d"), ("b", "c"), ("b", "d"), ("c", "d")}


def test_explicit_state_padding_and_euclidean_margin() -> None:
    sphere = Geometry("sphere", radius=0.5)
    model = CompiledModel(
        {"a": Body("a", visual=sphere), "b": Body("b", collision=sphere)},
        {
            "slide": Joint(
                "slide",
                "prismatic",
                "a",
                "b",
                origin=Pose(xyz=(0, 1.5, 0)),
                axis=(1, 0, 0),
            )
        },
        {},
        {},
    )
    overrides = {"slide": 1.5}
    report = world_bounds(
        model, mode="zero", overrides=overrides, include_connected=True, margin=0.6
    )
    assert report.overrides == (("slide", 1.5),)
    assert not report.candidates  # The gap is sqrt(0.5² + 0.5²), not 0.5.
    first, second = report.bodies
    assert first.source == "visual"
    _assert_box(first.bounds, (-0.5, -0.5, -0.5), (0.5, 0.5, 0.5))
    _assert_box(second.bounds, (1, 1, -0.5), (2, 2, 0.5))

    padded = world_bounds(
        model, overrides=overrides, padding=0.1, margin=0.5, include_connected=True
    )
    (pair,) = padded.candidates
    assert pair.lower_bound_gap == pytest.approx(0.3 * sqrt(2))
    _assert_box(padded.world.bounds, (-0.6, -0.6, -0.6), (2.1, 2.1, 0.6))


def test_mesh_and_scaled_primitive_remain_unresolved() -> None:
    model = _model("dual_arm")
    base = model.bodies["left/base"]
    model.bodies["left/base"] = replace(
        base, collision=Geometry("mesh", uri="part.stl")
    )
    link = model.bodies["left/arm_link"]
    model.bodies["left/arm_link"] = replace(
        link, collision=Geometry("cylinder", radius=1, length=2, scale=(1, 2, 1))
    )
    report = world_bounds(model, include_connected=True)
    records = {body.body: body for body in report.bodies}
    mesh = records["left/base"]
    assert (mesh.bounds, mesh.reason, mesh.source, mesh.mesh_uri) == (
        None,
        "mesh",
        "collision",
        "part.stl",
    )
    assert records["left/arm_link"].reason == "primitive_scale"
    assert report.world.unresolved == ("left/arm_link", "left/base")
    left, right = report.instances
    assert left.aggregate.bounds is None
    assert left.aggregate.unresolved == report.world.unresolved
    assert report.world.bounds == right.aggregate.bounds
    (candidate,) = report.candidates
    assert candidate.owner_a == candidate.owner_b == "right"


@pytest.mark.parametrize("name", ["padding", "margin"])
@pytest.mark.parametrize("value", [-0.1, float("inf"), float("nan")])
def test_invalid_distances_are_rejected(name: str, value: float) -> None:
    with pytest.raises(ValueError, match=name):
        world_bounds(_model("dual_arm"), **{name: value})


def test_role_selects_collision_visual_or_the_fallback() -> None:
    both = Body(
        "both",
        visual=Geometry("box", size=(2, 2, 2)),
        collision=Geometry("box", size=(1, 1, 1)),
    )
    visual_only = Body("v", visual=Geometry("sphere", radius=1.0))
    model = CompiledModel(
        {"root": Body("root"), "both": both, "v": visual_only},
        {
            "a": Joint("a", "fixed", "root", "both"),
            "b": Joint("b", "fixed", "root", "v"),
        },
        {},
        {},
    )

    def records(role):
        return {b.body: b for b in world_bounds(model, role=role).bodies}

    default, collision, visual = records("any"), records("collision"), records("visual")
    assert default["both"].source == "collision" and default["v"].source == "visual"
    assert collision["both"].source == "collision"
    assert (collision["v"].bounds, collision["v"].reason) == (None, "no_geometry")
    assert visual["both"].source == "visual"
    _assert_box(visual["both"].bounds, (-1, -1, -1), (1, 1, 1))
    _assert_box(collision["both"].bounds, (-0.5, -0.5, -0.5), (0.5, 0.5, 0.5))
    assert world_bounds(model, role="visual").role == "visual"
    assert json.loads(world_bounds(model).to_json())["role"] == "any"
    with pytest.raises(ValueError, match="role must be"):
        world_bounds(model, role="both")  # type: ignore[arg-type]


def test_a_precomputed_configuration_gives_the_same_bounds() -> None:
    from kinforge.compiler.kinematics import forward_kinematics

    model = _model("dual_arm")
    shared = forward_kinematics(model, mode="zero")
    assert world_bounds(model, kinematics=shared).bodies == (
        world_bounds(model, mode="zero").bodies
    )
