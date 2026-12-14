"""The parameterized roller conveyor and the two-conveyor cell (#52)."""

import json
import shutil
from math import cos, pi, sin
from pathlib import Path

import pytest

from kinforge import api
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.errors import KinforgeError

ROOT = Path(__file__).resolve().parents[1]
CELL = ROOT / "examples" / "conveyor_cell.json"
PORTS = ("entry", "exit", "surface")


def build(path):
    return api.compile(api.load(path))


def project(tmp_path, infeed=None, outfeed=None):
    """A copy of the example cell with some parameters changed."""
    shutil.copytree(ROOT / "examples" / "parts", tmp_path / "parts")
    data = json.loads(CELL.read_text())
    data["instances"][0]["parameters"].update(infeed or {})
    data["instances"][1]["parameters"].update(outfeed or {})
    path = tmp_path / "cell.json"
    path.write_text(json.dumps(data))
    return path


def expected_origin(length, width, height, margin, radius, count, k):
    """Roller link origin in the conveyor frame, derived without the compiler."""
    pitch = (length - 2 * margin) / (count - 1)
    return (
        -length / 2 + margin + k * pitch,
        (width - 0.04) / 2,
        height / 2 + radius,
    )


def test_the_shipped_cell_has_the_documented_arithmetic():
    model = build(CELL)
    fk = forward_kinematics(model)
    # infeed: 5 m, 0.1 m margins, 13 rollers: span 4.8 m, pitch 0.4 m
    xs = [fk.world[f"infeed/roller_{k:04d}"].translation[0] for k in range(13)]
    assert xs[0] == pytest.approx(-2.4) and xs[-1] == pytest.approx(2.4)
    assert xs[-1] - xs[0] == pytest.approx(4.8)
    for a, b in zip(xs, xs[1:], strict=False):
        assert b - a == pytest.approx(0.4)
    assert sum(1 for key in model.bodies if key.startswith("infeed/roller_")) == 13
    assert sum(1 for key in model.bodies if key.startswith("outfeed/roller_")) == 7


@pytest.mark.parametrize(
    "length,width,height,margin,radius,count",
    [
        (5.0, 0.6, 0.2, 0.1, 0.04, 13),
        (3.0, 0.8, 0.3, 0.25, 0.05, 7),
        (1.2, 0.3, 0.1, 0.0, 0.02, 2),
    ],
)
def test_roller_centres_match_an_independent_calculation(
    tmp_path, length, width, height, margin, radius, count
):
    path = project(
        tmp_path,
        {
            "length": length,
            "width": width,
            "height": height,
            "end_margin": margin,
            "roller_radius": radius,
            "roller_count": count,
        },
    )
    fk = forward_kinematics(build(path))
    roller_length = width - 0.04
    for k in range(count):
        origin = expected_origin(length, width, height, margin, radius, count, k)
        world = fk.world[f"infeed/roller_{k:04d}"]
        assert world.translation == pytest.approx(origin, abs=1e-12)
        # rpy = (pi/2, 0, 0) turns the cylinder's +Z into -Y: the axis runs across
        # the belt, and the cylinder (centred length/2 along +Z) is centred on y = 0
        axis = world.apply_direction((0.0, 0.0, 1.0))
        assert axis == pytest.approx((0.0, -sin(pi / 2), cos(pi / 2)), abs=1e-12)
        centre = world.apply_point((0.0, 0.0, roller_length / 2))
        assert centre == pytest.approx((origin[0], 0.0, origin[2]), abs=1e-12)
    # the surface port is the top of the rollers, centred
    surface = fk.world["infeed/surface"].translation
    assert surface == pytest.approx((0.0, 0.0, height / 2 + 2 * radius), abs=1e-12)


def test_the_outfeed_is_mated_entry_to_exit(tmp_path):
    model = build(CELL)
    fk = forward_kinematics(model)
    assert fk.relative("outfeed/entry", "infeed/exit").translation == pytest.approx(
        (0.0, 0.0, 0.0), abs=1e-12
    )
    assert model.instances["outfeed"].attached_to == "infeed/exit"
    # 3 m outfeed: its centre sits half a length beyond the infeed's end (x = 2.5)
    assert model.instances["outfeed"].pose.xyz == pytest.approx((4.0, 0.0, 0.0))


def test_a_taller_outfeed_still_meets_the_infeed_surface(tmp_path):
    path = project(tmp_path, outfeed={"height": 0.5, "roller_radius": 0.06})
    fk = forward_kinematics(build(path))
    assert fk.world["outfeed/surface"].translation[2] == pytest.approx(
        fk.world["infeed/surface"].translation[2], abs=1e-12
    )


def test_changing_only_the_outfeed_width_leaves_every_infeed_transform(tmp_path):
    base = forward_kinematics(build(project(tmp_path / "a")))
    wide = forward_kinematics(build(project(tmp_path / "b", outfeed={"width": 1.4})))
    infeed = [k for k in base.world if k.startswith("infeed/")]
    assert infeed and all(base.world[k] == wide.world[k] for k in infeed)
    changed = [k for k in base.world if k.startswith("outfeed/")]
    assert any(base.world[k] != wide.world[k] for k in changed)
    # the mate is along x only, so the outfeed frame itself does not move either
    assert base.world["outfeed/frame"] == wide.world["outfeed/frame"]


def test_a_single_roller_is_rejected_at_the_parameter(tmp_path):
    path = project(tmp_path, infeed={"roller_count": 1})
    with pytest.raises(KinforgeError) as caught:
        build(path)
    (item,) = caught.value.diagnostics
    assert (item.code, item.pointer) == (
        "KF214",
        "/instances/0/parameters/roller_count",
    )


def test_rollers_closer_than_a_diameter_are_rejected_with_the_values(tmp_path):
    path = project(tmp_path, infeed={"roller_count": 100})
    with pytest.raises(KinforgeError) as caught:
        build(path)
    (item,) = caught.value.diagnostics
    assert item.code == "KF218"
    assert (
        item.pointer
        == "parts/parametric_conveyor.component.json#/constraints/0/require"
    )
    assert "roller_count=100" in item.message and "length=5.0" in item.message
    assert "0.0484848 >= 0.08 is false" in item.message
    assert "would intersect" in item.message
    assert "/instances/0/parameters/roller_count" in item.related


def test_the_exact_limit_is_accepted(tmp_path):
    # pitch = 0.08 = 2 * radius: rollers touching, not intersecting
    path = project(
        tmp_path, infeed={"length": 1.0, "end_margin": 0.1, "roller_count": 11}
    )
    assert len(build(path).instances) == 2


def test_the_cell_builds_to_sdf_deterministically():
    model = build(CELL)
    first = api.render(model, "sdf")
    assert first == api.render(build(CELL), "sdf")
    assert b"outfeed" in first and b"infeed" in first


def test_more_rollers_redistribute_the_pitch_and_keep_every_existing_id(tmp_path):
    """Raising the count spreads the same span over more gaps: the end rollers stay,
    the pitch shrinks as span / (count - 1), the old ids survive and new ones append."""
    small = build(project(tmp_path / "a"))
    bigger_dir = tmp_path / "b"
    bigger_dir.mkdir()
    bigger = build(project(bigger_dir, infeed={"roller_count": 14}))
    old = sorted(k for k in small.bodies if k.startswith("infeed/roller_"))
    new = sorted(k for k in bigger.bodies if k.startswith("infeed/roller_"))
    assert len(old) == 13 and len(new) == 14
    assert set(old) < set(new) and new[-1] == "infeed/roller_0013"
    before, after = forward_kinematics(small), forward_kinematics(bigger)
    xs = [after.world[k].translation[0] for k in new]
    # the first and last rollers do not move, so the span is still 4.8 m
    assert xs[0] == pytest.approx(-2.4) and xs[-1] == pytest.approx(2.4)
    pitch = 4.8 / 13
    assert [b - a for a, b in zip(xs, xs[1:], strict=False)] == pytest.approx(
        [pitch] * 13
    )
    # the interior rollers moved (the redistribution), each by a different amount
    moved = [
        after.world[k].translation[0] - before.world[k].translation[0] for k in old
    ]
    assert moved[0] == pytest.approx(0.0) and any(abs(m) > 1e-3 for m in moved[1:])
    # the roller's own properties are unchanged
    assert (
        bigger.bodies["infeed/roller_0003"].inertial.mass
        == small.bodies["infeed/roller_0003"].inertial.mass
    )


def test_the_numbers_in_the_examples_readme_are_the_computed_ones():
    fk = forward_kinematics(build(CELL))
    at = lambda key: fk.world[key].translation  # noqa: E731
    assert at("infeed/surface") == pytest.approx((0.0, 0.0, 0.18))
    assert at("infeed/exit") == pytest.approx((2.5, 0.0, 0.18))
    assert at("outfeed/frame")[:2] == pytest.approx((4.0, 0.0))
    assert fk.relative("outfeed/entry", "infeed/exit").translation == pytest.approx(
        (0, 0, 0), abs=1e-12
    )
    xs = [at(f"outfeed/roller_{k:04d}")[0] for k in (0, 6)]
    assert xs == pytest.approx([2.6, 5.4])
    assert (xs[1] - xs[0]) / 6 == pytest.approx(2.8 / 6)  # pitch 0.4667
