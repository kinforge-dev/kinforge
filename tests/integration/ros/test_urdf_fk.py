"""Kinforge URDF output against urdfdom and Pinocchio (marker ``ros``)."""

from pathlib import Path

import pytest
import ros_harness as h
from conftest import CHECKED, NOTES, ROWS

pytestmark = pytest.mark.ros

ROOT = Path(__file__).resolve().parents[3]
CASES = {
    "industrial_arm": (ROOT / "examples/industrial_arm.json", None),
    "mixed_chain": (ROOT / "tests/fixtures/mixed_chain.json", None),
    "dual_arm_left": (ROOT / "examples/dual_arm.json", "left_arm"),
    "dual_arm_right": (ROOT / "examples/dual_arm.json", "right"),
    # Schema 1.1 documents whose bodies carry an inertial (mass, centre of mass, tensor).
    "industrial_arm_1_1": (
        ROOT / "tests/fixtures/inertial/industrial_arm_1_1.json",
        None,
    ),
    "mixed_chain_1_1": (ROOT / "tests/fixtures/inertial/mixed_chain_1_1.json", None),
    "dual_arm_1_1_left": (
        ROOT / "tests/fixtures/inertial/dual_arm_1_1.json",
        "left_arm",
    ),
    "dual_arm_1_1_right": (ROOT / "tests/fixtures/inertial/dual_arm_1_1.json", "right"),
}
INERTIAL_CASES = [
    name for name in CASES if name.endswith(("_1_1", "_1_1_left", "_1_1_right"))
]
MODELS = {name: h.compile_file(path) for name, (path, _) in CASES.items()}
STATE_IDS = [
    (name, state) for name in CASES for state in h.states(MODELS[name], CASES[name][1])
]


def urdf_for(name: str, tmp_path: Path) -> Path:
    return h.write_urdf(MODELS[name], CASES[name][1], tmp_path / f"{name}.urdf")


@pytest.mark.parametrize("name", CASES)
def test_check_urdf_accepts_each_robot(name, check_urdf, tmp_path):
    model, (_, instance) = MODELS[name], CASES[name]
    root, links, _ = h.members(model, instance)
    parsed = h.run_check_urdf(check_urdf, urdf_for(name, tmp_path))
    CHECKED[name] = (
        parsed.returncode == 0 and "Successfully Parsed XML" in parsed.output
    )
    assert parsed.returncode == 0, parsed.output
    assert "Successfully Parsed XML" in parsed.output
    assert parsed.root == root
    assert parsed.links == len(links)
    NOTES.update(
        line.strip() for line in parsed.output.splitlines() if line.startswith("Error:")
    )


@pytest.mark.parametrize("name", CASES)
def test_check_urdf_reports_no_errors(name, check_urdf, tmp_path):
    parsed = h.run_check_urdf(check_urdf, urdf_for(name, tmp_path))
    assert not [
        line for line in parsed.output.splitlines() if line.startswith("Error:")
    ]


@pytest.mark.parametrize(
    "name,state", STATE_IDS, ids=[f"{n}-{s[0]}" for n, s in STATE_IDS]
)
def test_pinocchio_matches_forward_kinematics(name, state, pin, tmp_path):
    rows = h.compare(
        pin, MODELS[name], CASES[name][1], urdf_for(name, tmp_path), name, state
    )
    ROWS.extend(rows)
    bad = [r for r in rows if not r.ok]
    assert not bad, "\n".join(
        f"{r.fixture} state {r.state} link {r.link}: {r.translation_error:.3e} m, "
        f"{r.angle_error:.3e} rad"
        for r in bad
    )


def test_fixture_has_non_unit_axes_and_a_prismatic_joint():
    joints = MODELS["mixed_chain"].joints
    assert joints["slide"].type == "prismatic"
    assert joints["slide"].axis == (4, 0, 0) and joints["turn"].axis == (0, 0, 2)


def test_harness_reports_a_flipped_axis_by_joint_and_state(pin, tmp_path):
    original = MODELS["mixed_chain"]
    flipped = h.flip_axis(original, "turn")
    urdf = h.write_urdf(flipped, None, tmp_path / "flipped.urdf")
    mismatches = []
    for state in h.states(original, None):
        mismatches += [
            r
            for r in h.compare(pin, original, None, urdf, "flipped", state)
            if not r.ok
        ]
    # At zero the reversed axis cannot be seen; once the joint moves it must be.
    assert mismatches and all(r.state != "zero" for r in mismatches)
    states = {r.state for r in mismatches}
    assert "turn@upper-1e-6" in states and "turn@lower-1e-6" in states
    assert {"rotor", "rail", "end", "tool"} <= {r.link for r in mismatches}
    assert not any(r.link == "root" for r in mismatches)


def test_hand_calculated_mixed_state_agrees_with_pinocchio(pin, tmp_path):
    """turn = pi/2 and slide = 0.2 give end at (0, 1.2, 0.3), rotated by pi/2 about Z."""
    from math import pi

    import numpy as np

    urdf = urdf_for("mixed_chain", tmp_path)
    poses = h.pinocchio_poses(pin, urdf, {"turn": pi / 2, "slide": 0.2}, "root")
    rotation, translation = poses["end"]
    assert translation == pytest.approx((0, 1.2, 0.3), abs=1e-9)
    assert np.allclose(rotation, ((0, -1, 0), (1, 0, 0), (0, 0, 1)), atol=1e-9)
    assert poses["tool"][1] == pytest.approx((0, 1, 0), abs=1e-9)


@pytest.mark.parametrize("name", INERTIAL_CASES)
def test_pinocchio_reads_back_the_authored_inertial(name, pin, tmp_path):
    """Mass, centre of mass and tensor, in the link axes, survive the URDF round trip."""
    import numpy as np

    model, instance = MODELS[name], CASES[name][1]
    expected = h.authored_inertias(model, instance)
    assert expected, "the fixture must have at least one checkable link"
    found = h.pinocchio_inertias(pin, urdf_for(name, tmp_path), sorted(expected))
    for link, (mass, com, tensor) in expected.items():
        got_mass, got_com, got_tensor = found[link]
        assert got_mass == pytest.approx(mass, abs=1e-12), link
        assert np.allclose(got_com, com, atol=1e-9), link
        assert np.allclose(got_tensor, tensor, atol=1e-9), link


def test_inertial_fixtures_are_1_1_and_every_body_with_mass_has_one():
    import json

    for name in INERTIAL_CASES:
        assert json.loads(CASES[name][0].read_text())["version"] == "1.1"
        assert all(
            b.inertial is not None for b in MODELS[name].bodies.values() if b.mass
        )
