"""Kinforge URDF output against urdfdom and Pinocchio (marker ``ros``)."""

from pathlib import Path

import pytest
import ros_harness as h
from conftest import NOTES, ROWS

pytestmark = pytest.mark.ros

ROOT = Path(__file__).resolve().parents[3]
CASES = {
    "industrial_arm": (ROOT / "examples/industrial_arm.json", None),
    "mixed_chain": (ROOT / "tests/fixtures/mixed_chain.json", None),
    "dual_arm_left": (ROOT / "examples/dual_arm.json", "left_arm"),
    "dual_arm_right": (ROOT / "examples/dual_arm.json", "right"),
}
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
    assert parsed.returncode == 0, parsed.output
    assert "Successfully Parsed XML" in parsed.output
    assert parsed.root == root
    assert parsed.links == len(links)
    NOTES.update(
        line.strip() for line in parsed.output.splitlines() if line.startswith("Error:")
    )


@pytest.mark.xfail(
    reason="waiting on #31: urdfdom reports <inertial> without <inertia> as an error "
    "and carries on; XPASS once the URDF exporter writes an inertia tensor",
    strict=False,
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
