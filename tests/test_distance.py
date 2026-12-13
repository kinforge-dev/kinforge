"""Closed-form checks of the narrow-phase distance query."""

import json
import random
from dataclasses import FrozenInstanceError
from math import cos, hypot, pi, sin, sqrt
from pathlib import Path

import pytest

from kinforge.analysis import DistanceResult, distance, pair_distances, world_bounds
from kinforge.analysis.narrow_phase import _box, _cylinder, _signed_distance, _sphere
from kinforge.api import compile, load
from kinforge.compiler.compiled import CompiledModel
from kinforge.model.body import Body, Geometry
from kinforge.model.joint import Joint
from kinforge.model.pose import Pose, Transform

ROOT = Path(__file__).resolve().parents[1]
TOL = 1e-9
UNIT = (1.0, 1.0, 1.0)


def at(x: float, y: float, z: float, yaw: float = 0.0) -> Transform:
    return Transform.from_pose(Pose((x, y, z), (0, 0, yaw)))


def signed(a, b) -> float:
    value, exact, _ = _signed_distance(a, b)
    assert exact
    return value


def pair(a: Geometry, b: Geometry, pose_b: Pose) -> CompiledModel:
    """Body ``a`` at the origin and body ``b`` placed by ``pose_b``."""
    root = Body("a", collision=a)
    other = Body("b", collision=b)
    joint = Joint("place", "fixed", "a", "b", origin=pose_b)
    return CompiledModel({"a": root, "b": other}, {"place": joint}, {}, {})


# --- the issue's acceptance numbers --------------------------------------------


def test_unit_cubes_1082_apart_leave_a_gap_that_fails_a_015_minimum() -> None:
    cube = Geometry("box", size=UNIT)
    result = distance(pair(cube, cube, Pose((1.082, 0, 0))), "a", "b")
    assert result.status == "separated"
    assert result.distance_m == pytest.approx(0.082, abs=1e-12)
    assert result.shortfall_m(0.15) == pytest.approx(0.068, abs=1e-12)
    assert result.shortfall_m(0.05) == 0.0
    wa, wb = result.witness
    # Face to face, so only the x coordinate of the witness points is determined.
    assert (wa[0], wb[0]) == pytest.approx((0.5, 0.582), abs=1e-12)


def test_unit_cubes_1_apart_touch_and_09_apart_penetrate() -> None:
    cube = Geometry("box", size=UNIT)
    touching = distance(pair(cube, cube, Pose((1.0, 0, 0))), "a", "b")
    assert (touching.status, touching.distance_m) == (
        "touching",
        pytest.approx(0, abs=TOL),
    )
    deep = distance(pair(cube, cube, Pose((0.9, 0, 0))), "a", "b")
    assert deep.status == "penetrating"
    assert deep.distance_m == pytest.approx(-0.1, abs=1e-9)
    assert deep.shortfall_m(0.0) == pytest.approx(0.1, abs=1e-9)


def test_sphere_near_the_corner_of_a_rotated_box_is_separated_though_bounds_overlap() -> (
    None
):
    box = Geometry("box", size=UNIT)
    ball = Geometry("sphere", radius=0.1)
    model = pair(box, ball, Pose((0.6, 0.6, 0.0)))
    # Rotate the box 45 degrees about Z by hanging it below a rotated fixed joint.
    rotated = CompiledModel(
        {"r": Body("r"), "a": Body("a", collision=box), "b": Body("b", collision=ball)},
        {
            "turn": Joint(
                "turn", "fixed", "r", "a", origin=Pose((0, 0, 0), (0, 0, pi / 4))
            ),
            "place": Joint("place", "fixed", "r", "b", origin=Pose((0.6, 0.6, 0.0))),
        },
        {},
        {},
    )
    result = distance(rotated, "a", "b")
    # The diamond |x|+|y| <= sqrt(2)/2 is cut by the sphere's bounds, not by the sphere.
    expected = (1.2 - sqrt(2) / 2) / sqrt(2) - 0.1
    assert result.status == "separated"
    assert result.distance_m == pytest.approx(expected, abs=1e-12)
    bounds = {b.body: b.bounds for b in world_bounds(rotated).bodies}
    assert bounds["a"].maximum[0] > bounds["b"].minimum[0]  # bounds overlap in x
    assert bounds["a"].maximum[1] > bounds["b"].minimum[1]  # and in y
    # Unrotated, the corner is 0.1414 m from the sphere centre.
    plain = distance(model, "a", "b")
    assert plain.distance_m == pytest.approx(hypot(0.1, 0.1) - 0.1, abs=1e-12)


# --- closed-form oracles -------------------------------------------------------


def test_sphere_sphere() -> None:
    a, b = _sphere(0.5, at(0, 0, 0)), _sphere(0.25, at(1.2, 0, 0))
    assert signed(a, b) == pytest.approx(0.45, abs=1e-12)
    assert signed(b, a) == pytest.approx(0.45, abs=1e-12)
    assert signed(
        _sphere(0.5, at(0, 0, 0)), _sphere(0.5, at(0.4, 0, 0))
    ) == pytest.approx(-0.6)
    assert signed(
        _sphere(0.5, at(0, 0, 0)), _sphere(0.5, at(0, 0, 0))
    ) == pytest.approx(-1.0)


@pytest.mark.parametrize(
    "center, expected",
    [
        ((1.0, 0.0, 0.0), 0.5 - 0.1),  # face
        ((1.0, 1.0, 0.0), hypot(0.5, 0.5) - 0.1),  # edge
        ((1.0, 1.0, 1.0), sqrt(0.75) - 0.1),  # corner
        ((0.3, 0.0, 0.0), -(0.1 + 0.2)),  # centre inside, nearest face at 0.2
        ((0.5, 0.0, 0.0), -0.1),  # centre on the face
    ],
)
def test_sphere_box_against_closed_form(center, expected) -> None:
    box = _box(UNIT, at(0, 0, 0))
    ball = _sphere(0.1, at(*center))
    assert signed(box, ball) == pytest.approx(expected, abs=1e-9)
    assert signed(ball, box) == pytest.approx(expected, abs=1e-9)


def test_aligned_box_box_matches_the_axis_gap_formula() -> None:
    rng = random.Random(7)  # nosec B311
    for _ in range(200):
        size_a = tuple(rng.uniform(0.2, 2) for _ in range(3))
        size_b = tuple(rng.uniform(0.2, 2) for _ in range(3))
        offset = tuple(rng.uniform(-3, 3) for _ in range(3))
        gaps = [
            max(0.0, abs(o) - (sa + sb) / 2)
            for o, sa, sb in zip(offset, size_a, size_b, strict=True)
        ]
        value = signed(_box(size_a, at(0, 0, 0)), _box(size_b, at(*offset)))
        if any(g > 1e-6 for g in gaps):
            assert value == pytest.approx(sqrt(sum(g * g for g in gaps)), abs=1e-9)
        else:
            depth = min(
                (sa + sb) / 2 - abs(o)
                for o, sa, sb in zip(offset, size_a, size_b, strict=True)
            )
            assert value == pytest.approx(-depth, abs=1e-8)


@pytest.mark.parametrize("separation", [1.2, 1.5, 3.0])
def test_unit_cubes_rotated_45_degrees_about_z(separation: float) -> None:
    value = signed(_box(UNIT, at(0, 0, 0)), _box(UNIT, at(separation, 0, 0, pi / 4)))
    assert value == pytest.approx(separation - 0.5 - sqrt(2) / 2, abs=1e-12)


def test_rotated_boxes_penetration_depth() -> None:
    value = signed(_box(UNIT, at(0, 0, 0)), _box(UNIT, at(1.0, 0, 0, pi / 4)))
    assert value == pytest.approx(1.0 - 0.5 - sqrt(2) / 2, abs=1e-9)


def test_cylinders_end_side_and_sphere_cases() -> None:
    def cyl(x: float, y: float, z: float):
        return _cylinder(0.1, 0.4, at(x, y, z))

    # A cylinder starts at the link origin and extends along +Z.
    assert signed(cyl(0, 0, 0), cyl(0, 0, 0.5)) == pytest.approx(
        0.1, abs=1e-12
    )  # end to end
    assert signed(cyl(0, 0, 0), cyl(0.5, 0, 0)) == pytest.approx(
        0.3, abs=1e-12
    )  # side by side
    assert signed(cyl(0, 0, 0), cyl(0, 0, 0.4)) == pytest.approx(
        0.0, abs=1e-12
    )  # stacked
    ball = _sphere(0.05, at(0, 0, 0.4 + 0.05 + 0.02))
    assert signed(cyl(0, 0, 0), ball) == pytest.approx(0.02, abs=1e-12)  # above the end
    ball = _sphere(0.05, at(0.1 + 0.05 + 0.03, 0, 0.2))
    assert signed(cyl(0, 0, 0), ball) == pytest.approx(
        0.03, abs=1e-12
    )  # beside the side
    below = _sphere(0.05, at(0, 0, -0.07))
    assert signed(cyl(0, 0, 0), below) == pytest.approx(
        0.02, abs=1e-12
    )  # below the start


def test_cylinder_penetration_and_edge_case() -> None:
    cyl = _cylinder(0.1, 0.4, at(0, 0, 0))
    other = _cylinder(0.1, 0.4, at(0.15, 0, 0))
    assert signed(cyl, other) == pytest.approx(-0.05, abs=1e-6)
    # Rim of one disk against the rim of another, offset diagonally.
    corner = _cylinder(0.1, 0.4, at(0.2 + 0.03, 0, 0.4 + 0.04))
    assert signed(cyl, corner) == pytest.approx(hypot(0.03, 0.04), abs=1e-9)
    # Cylinder against a box, face contact on the end disk.
    box = _box((1, 1, 1), at(0, 0, 0.4 + 0.5))
    assert signed(cyl, box) == pytest.approx(0.0, abs=1e-12)


def test_cylinder_axis_is_rotated_with_its_link() -> None:
    # Rolled by 90 degrees about Y the cylinder extends along +X from the origin.
    pose = Transform.from_pose(Pose((0, 0, 0), (0, pi / 2, 0)))
    cyl = _cylinder(0.1, 0.4, pose)
    ball = _sphere(0.05, at(0.4 + 0.05 + 0.02, 0, 0))
    assert signed(cyl, ball) == pytest.approx(0.02, abs=1e-12)
    behind = _sphere(0.05, at(-0.05 - 0.02, 0, 0))
    assert signed(cyl, behind) == pytest.approx(0.02, abs=1e-12)


def test_distance_is_symmetric_and_invariant_under_rotating_the_scene() -> None:
    rng = random.Random(11)  # nosec B311
    for _ in range(100):
        yaw = rng.uniform(0, pi)
        x, y = rng.uniform(-1.5, 1.5), rng.uniform(-1.5, 1.5)
        a = _box((0.4, 0.7, 0.5), at(0, 0, 0, yaw))
        b = _cylinder(0.2, 0.6, at(x, y, 0))
        value = signed(a, b)
        assert value == pytest.approx(signed(b, a), abs=1e-9)
        theta = rng.uniform(0, 2 * pi)
        c, s = cos(theta), sin(theta)
        a2 = _box((0.4, 0.7, 0.5), at(0, 0, 0, yaw + theta))
        b2 = _cylinder(0.2, 0.6, at(c * x - s * y, s * x + c * y, 0))
        assert signed(a2, b2) == pytest.approx(value, abs=1e-9)


# --- model level -----------------------------------------------------------------


def test_witness_points_lie_on_the_closest_features() -> None:
    result = distance(
        pair(
            Geometry("sphere", radius=0.5),
            Geometry("box", size=UNIT),
            Pose((2.0, 0, 0)),
        ),
        "a",
        "b",
    )
    assert result.distance_m == pytest.approx(1.0, abs=1e-12)
    wa, wb = result.witness
    assert wa == pytest.approx((0.5, 0, 0), abs=1e-12)
    assert wb == pytest.approx((1.5, 0, 0), abs=1e-12)


def test_unsupported_shapes_and_missing_backend_are_unavailable_not_passes() -> None:
    cube = Geometry("box", size=UNIT)
    mesh = Geometry("mesh", uri="file:///x.stl")
    scaled = Geometry("box", size=UNIT, scale=(1, 1, 2))
    for other in (mesh, scaled):
        result = distance(pair(cube, other, Pose((3, 0, 0))), "a", "b")
        assert result.status == "unavailable"
        assert result.distance_m is None and result.reason
        assert result.shortfall_m(0.15) is None
    nothing = CompiledModel(
        {"a": Body("a", collision=cube), "b": Body("b")},
        {"j": Joint("j", "fixed", "a", "b")},
        {},
        {},
    )
    assert distance(nothing, "a", "b").status == "unavailable"
    assert distance(nothing, "a", "ghost").status == "unavailable"
    with pytest.raises(ValueError):
        distance(nothing, "a", "b", tolerance_m=-1)


def test_results_are_frozen_json_records_with_units_and_scope() -> None:
    cube = Geometry("box", size=UNIT)
    result = distance(pair(cube, cube, Pose((1.082, 0, 0))), "a", "b")
    with pytest.raises(FrozenInstanceError):
        result.status = "touching"  # type: ignore[misc]
    data = json.loads(result.to_json())
    assert data["units"] == {"length": "m"}
    assert data["scope"] == "single configuration"
    assert data["status"] == "separated" and data["exact"] is True
    assert result.to_json() == result.to_json()
    assert isinstance(result, DistanceResult)


def test_warehouse_contacts_are_touching_and_pairs_are_deterministic() -> None:
    model = compile(load(ROOT / "examples" / "warehouse_world.json"))
    report = pair_distances(model, margin=0.01)
    assert report.results == pair_distances(model, margin=0.01).results
    by_pair = {(r.a, r.b): r for r in report.results}
    touching = {k for k, r in by_pair.items() if r.status == "touching"}
    # Every cart and shelf stands exactly on the floor.
    floor = "world/warehouse_floor"
    standing = {b for (a, b) in touching if a == floor} | {
        a for (a, b) in touching if b == floor
    }
    assert len(standing) >= 4, touching
    assert all(r.status != "penetrating" for r in report.results)
    json.loads(report.to_json())


def test_every_candidate_pair_gets_a_result_and_overlapping_bounds_can_be_separated() -> (
    None
):
    model = compile(load(ROOT / "examples" / "dual_arm.json"))
    bounds = world_bounds(model, margin=5.0)
    report = pair_distances(model, margin=5.0)
    assert {(c.a, c.b) for c in bounds.candidates} == {
        (r.a, r.b) for r in report.results
    }
    for result, candidate in zip(report.results, bounds.candidates, strict=True):
        assert result.distance_m is not None
        assert (
            result.distance_m >= candidate.lower_bound_gap - 1e-9
        )  # AABB gap is a lower bound


# --- tilted cylinders: support point must stay on the cylinder --------------------


def tilted(
    radius: float, length: float, roll: float, pitch: float, at_xyz
) -> Transform:
    return Transform.from_pose(Pose(at_xyz, (roll, pitch, 0.3)))


def point_to_cylinder(radius: float, length: float, pose: Transform, point) -> float:
    """Signed distance from a point to a cylinder, from the closed form."""
    local = pose.inverse().apply_point(point)
    rho = hypot(local[0], local[1])
    outside = max(0.0, rho - radius), max(0.0, -local[2], local[2] - length)
    if outside != (0.0, 0.0):
        return hypot(*outside)
    return -min(radius - rho, local[2], length - local[2])


def test_support_point_never_leaves_a_tilted_cylinder_near_the_axis() -> None:
    radius, length = 0.723, 0.328
    pose = tilted(radius, length, 0.281, 0.17, (0.4, -0.2, 0.9))
    cylinder = _cylinder(radius, length, pose)
    axis = pose.apply_direction((0, 0, 1))
    u = pose.apply_direction((1, 0, 0))
    rng = random.Random(3)  # nosec B311
    for exponent in range(0, 17):
        for sign in (1.0, -1.0):
            angle = 10.0 ** (-exponent)
            phi = rng.uniform(0, 2 * pi)
            tangent = tuple(
                cos(phi) * a + sin(phi) * b
                for a, b in zip(u, pose.apply_direction((0, 1, 0)), strict=True)
            )
            direction = tuple(
                sign * (c * 1.0 + angle * t) for c, t in zip(axis, tangent, strict=True)
            )
            local = pose.inverse().apply_point(cylinder.support(direction))
            assert hypot(local[0], local[1]) <= radius + 1e-12
            assert -1e-12 <= local[2] <= length + 1e-12


def test_reported_reproduction_of_the_tilted_cylinder_distance() -> None:
    radius, length = 0.723, 0.328
    pose = Transform.from_pose(Pose((0, 0, 0), (0.281, 0, 0)))
    point = (0.035, 0.534, -0.931)
    expected = point_to_cylinder(radius, length, pose, point)
    assert expected == pytest.approx(1.04258, abs=1e-5)
    cylinder = _cylinder(radius, length, pose)
    ball = _sphere(0.0, at(*point))
    assert signed(cylinder, ball) == pytest.approx(expected, abs=1e-9)
    assert signed(ball, cylinder) == pytest.approx(expected, abs=1e-9)


def test_tilted_cylinders_against_the_point_closed_form_in_both_orders() -> None:
    rng = random.Random(5)  # nosec B311
    for _ in range(600):
        radius, length = rng.uniform(0.05, 1.0), rng.uniform(0.05, 1.0)
        pose = Transform.from_pose(
            Pose(
                (rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1)),
                (rng.uniform(-pi, pi), rng.uniform(-pi, pi), rng.uniform(-pi, pi)),
            )
        )
        point = tuple(rng.uniform(-2, 2) for _ in range(3))
        ball_radius = rng.choice([0.0, 0.05, 0.3])
        expected = point_to_cylinder(radius, length, pose, point) - ball_radius
        cylinder = _cylinder(radius, length, pose)
        ball = _sphere(ball_radius, at(*point))
        for first, second in ((cylinder, ball), (ball, cylinder)):
            value, exact, _ = _signed_distance(first, second)
            if abs(expected) > 1e-6:  # the touching band is its own case
                assert value == pytest.approx(expected, abs=1e-7), (expected, value)
                assert (value > 0) == (expected > 0)
            assert exact


def test_random_rotated_pairs_are_symmetric() -> None:
    rng = random.Random(9)  # nosec B311

    def random_pose() -> Transform:
        return Transform.from_pose(
            Pose(
                (
                    rng.uniform(-1.2, 1.2),
                    rng.uniform(-1.2, 1.2),
                    rng.uniform(-1.2, 1.2),
                ),
                (rng.uniform(-pi, pi), rng.uniform(-pi, pi), rng.uniform(-pi, pi)),
            )
        )

    def random_shape():
        kind = rng.choice(["box", "sphere", "cylinder"])
        pose = random_pose()
        if kind == "box":
            return _box(
                (rng.uniform(0.2, 1), rng.uniform(0.2, 1), rng.uniform(0.2, 1)), pose
            )
        if kind == "sphere":
            return _sphere(rng.uniform(0.1, 0.6), pose)
        return _cylinder(rng.uniform(0.1, 0.6), rng.uniform(0.2, 1.0), pose)

    for _ in range(400):
        a, b = random_shape(), random_shape()
        assert signed(a, b) == pytest.approx(signed(b, a), abs=1e-7)


def test_a_solver_that_stops_early_does_not_claim_to_be_exact(monkeypatch) -> None:
    from kinforge.analysis import narrow_phase

    monkeypatch.setattr(narrow_phase, "_GJK_ITERATIONS", 1)
    a = _cylinder(0.3, 0.5, Transform.from_pose(Pose((0, 0, 0), (0.4, 0.2, 0))))
    b = _box((0.4, 0.4, 0.4), at(1.0, 0.3, 0.2, 0.5))
    value, exact, _ = _signed_distance(a, b)
    assert not exact
    narrow_phase_value = narrow_phase.distance_between("a", "b", a, b)
    assert narrow_phase_value.exact is False
