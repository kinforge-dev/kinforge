"""Load generated worlds in a headless Gazebo server and compare link poses.

The reference is ``forward_kinematics`` in zero state. Free links fall under
gravity until #34 anchors them, so after the first step the check is exact
within a small tolerance, and after more steps it is bounded by free fall.
"""

import json
import math
import shutil
import time
from pathlib import Path

import pytest
from conftest import record_conformance
from gazebo_harness import GazeboSession, HarnessTimeout, log_tail

from kinforge.cli import main
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.model.pose import Transform
from kinforge.parser.loader import load_document

pytestmark = [pytest.mark.gazebo, pytest.mark.usefixtures("gazebo")]

ROOT = Path(__file__).resolve().parents[3]
DUAL_ARM = ROOT / "examples" / "dual_arm.json"
GRAVITY = 9.81
FIRST_STEP_TOLERANCE = 1e-4  # metres and radians, plus free fall over one step
MANY_STEPS = 200


def build_world(source: Path, directory: Path) -> Path:
    world = directory / f"{source.stem}.sdf"
    assert main(["build", str(source), "--out", str(world)]) == 0
    return world


def quaternion_matrix(q):
    n = math.sqrt(q.x**2 + q.y**2 + q.z**2 + q.w**2)
    x, y, z, w = q.x / n, q.y / n, q.z / n, q.w / n
    return (
        (1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
        (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
        (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)),
    )


def angle_between(a, b) -> float:
    """Angle of the relative rotation a^T b; plain trace form, enough for 1e-4."""
    trace = sum(a[k][i] * b[k][i] for i in range(3) for k in range(3))
    return math.acos(max(-1.0, min(1.0, (trace - 1) / 2)))


def sim_seconds(message) -> float:
    return message.header.stamp.sec + message.header.stamp.nsec * 1e-9


def reference():
    """Compiled dual arm, its zero-state world poses and the SDF model of each link."""
    model = compile_v1(load_document(DUAL_ARM))
    owner = {}
    for name in model.instances:
        members = model.members_for(name)
        for key in (*members.bodies.values(), *members.frames.values()):
            owner[key] = name
    return forward_kinematics(model, mode="zero").world, owner


def world_poses(message, owner):
    """Link poses in the world frame.

    The scene broadcaster reports a link relative to its model, so compose it
    with the model pose, which is in the world frame.
    """
    seen = {p.name: p for p in message.pose}
    result = {}
    for key, model in owner.items():
        parent = Transform(
            rotation=quaternion_matrix(seen[model].orientation),
            translation=(
                seen[model].position.x,
                seen[model].position.y,
                seen[model].position.z,
            ),
        )
        link = seen[key]
        local = Transform(
            rotation=quaternion_matrix(link.orientation),
            translation=(link.position.x, link.position.y, link.position.z),
        )
        result[key] = parent.compose(local)
    return result


@pytest.fixture
def session(tmp_path):
    world = build_world(DUAL_ARM, tmp_path)
    live = GazeboSession(world, tmp_path)
    try:
        yield live
    finally:
        live.close()
        assert not live.group.group_alive(), "server processes survived teardown"


def test_dual_arm_links_match_forward_kinematics_after_one_step(
    session, record_property
):
    startup = session.wait_ready()
    record_property("startup_seconds", round(startup, 2))
    stats, poses = session.step(1)
    elapsed = sim_seconds(poses)
    allowed = FIRST_STEP_TOLERANCE + 0.5 * GRAVITY * elapsed**2
    want, owner = reference()
    got = world_poses(poses, owner)
    assert set(got) == set(want)
    translation = max(
        math.dist(got[key].translation, expected.translation)
        for key, expected in want.items()
    )
    angle = max(
        angle_between(got[key].rotation, expected.rotation)
        for key, expected in want.items()
    )
    record_conformance(
        "dual_arm",
        translation,
        angle,
        allowed,
        FIRST_STEP_TOLERANCE,
        f"pose stream after 1 step, simulation time {elapsed:.3f} s "
        f"(iteration {stats.iterations})",
    )
    for key, expected in want.items():
        assert got[key].translation == pytest.approx(
            expected.translation, abs=allowed
        ), key
        assert (
            angle_between(got[key].rotation, expected.rotation) < FIRST_STEP_TOLERANCE
        ), key


def test_state_after_many_steps_is_finite_advances_and_drift_is_bounded(
    session, record_property
):
    session.wait_ready()
    _, first = session.step(1)
    stats, poses = session.step(MANY_STEPS)
    assert stats.iterations >= 1 + MANY_STEPS
    elapsed = sim_seconds(poses)
    assert elapsed > sim_seconds(first)
    # Free fall is the worst drift of an unanchored link; allow half again.
    bound = FIRST_STEP_TOLERANCE + 1.5 * 0.5 * GRAVITY * elapsed**2
    want, owner = reference()
    drift = 0.0
    for key, pose in world_poses(poses, owner).items():
        assert all(math.isfinite(v) for v in pose.translation), key
        error = math.dist(pose.translation, want[key].translation)
        drift = max(drift, error)
        assert error <= bound, (key, error, bound)
    record_property("max_drift_m", round(drift, 6))
    record_property("sim_seconds", round(elapsed, 4))


def test_missing_mesh_is_reported_within_the_timeout(tmp_path):
    source = tmp_path / "missing_mesh.json"
    source.write_text(
        json.dumps(
            {
                "version": "0.1",
                "model": {
                    "bodies": [
                        {
                            "name": "base",
                            "mass": 1.0,
                            "visual": {
                                "type": "mesh",
                                "uri": "file:///kinforge-missing/absent-mesh.dae",
                            },
                        }
                    ]
                },
                "assemblies": [{"name": "a", "root": "base", "bodies": ["base"]}],
                "instances": [{"name": "i", "assembly": "a"}],
            }
        )
    )
    world = build_world(source, tmp_path)
    live = GazeboSession(world, tmp_path)
    started = time.monotonic()
    try:
        try:
            live.group.wait_for(
                lambda: "absent-mesh.dae" in log_tail(live.group.log, 400),
                15,
                "the missing mesh to be named in the log",
            )
        except HarnessTimeout as exc:
            raise AssertionError(f"missing mesh was not reported: {exc}") from exc
        assert time.monotonic() - started < 15
    finally:
        live.close()
    assert not live.group.group_alive()
