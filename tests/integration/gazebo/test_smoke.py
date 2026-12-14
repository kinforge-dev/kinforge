"""Load generated worlds in a headless Gazebo server and compare link poses.

The reference is ``forward_kinematics`` in zero state. Free links fall under
gravity until #34 anchors them, so after the first step the check is exact
within a small tolerance, and after more steps it is bounded by free fall.
"""

import json
import math
import shutil
import time
import xml.etree.ElementTree as ET  # nosec B405 - reads files this test wrote
from pathlib import Path

import pytest
from conftest import record_conformance
from gazebo_harness import GazeboSession, HarnessTimeout, joint_positions, log_tail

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
JOINT_PLUGIN = (
    "gz-sim-joint-state-publisher-system",
    "gz::sim::systems::JointStatePublisher",
)
# A joint may overshoot its limit slightly while a free link falls; a value
# further out than this is a modelling error, not simulation noise.
LIMIT_SLACK = 0.1


def build_world(
    source: Path,
    directory: Path,
    joint_state: bool = False,
    gravity: bool = True,
) -> Path:
    """Build ``source`` to SDF for a test.

    ``joint_state`` adds the joint-state publisher plugin to each model and
    ``gravity=False`` gives the world zero gravity. Both change only this test
    copy: the exporter writes no plugins and no physics settings.
    """
    world = directory / f"{source.stem}.sdf"
    assert main(["build", str(source), "--out", str(world)]) == 0
    if joint_state or not gravity:
        tree = ET.parse(world)  # nosec B314 - reads the file this test wrote
        if joint_state:
            for model in tree.getroot().iter("model"):
                ET.SubElement(
                    model, "plugin", filename=JOINT_PLUGIN[0], name=JOINT_PLUGIN[1]
                )
        if not gravity:
            tree.getroot().find("world").insert(0, _gravity_element())
        tree.write(world, encoding="utf-8", xml_declaration=True)
    return world


def _gravity_element() -> ET.Element:
    element = ET.Element("gravity")
    element.text = "0 0 0"
    return element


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


def instance_names() -> list[str]:
    """The model name of each placement in the reference world."""
    return sorted(compile_v1(load_document(DUAL_ARM)).instances)


@pytest.fixture
def session(tmp_path):
    world = build_world(DUAL_ARM, tmp_path)
    live = GazeboSession(world, tmp_path)
    try:
        yield live
    finally:
        live.close()
        assert not live.group.group_alive(), "server processes survived teardown"


@pytest.fixture
def still_session(tmp_path):
    """The dual-arm world with gravity off, so only the placement is measured."""
    world = build_world(DUAL_ARM, tmp_path, gravity=False)
    live = GazeboSession(world, tmp_path)
    try:
        yield live
    finally:
        live.close()
        assert not live.group.group_alive(), "server processes survived teardown"


def test_dual_arm_links_match_forward_kinematics_after_one_step(
    still_session, record_property
):
    """With physics running and gravity off, the sampled poses are the placement.

    The pose message is the first one after the harness's 1-step request, stamped
    with the simulation time (and iteration) recorded below; nothing is falling,
    so a link may be off by the stated tolerance only.
    """
    session = still_session
    startup = session.wait_ready()
    record_property("startup_seconds", round(startup, 2))
    stats, poses = session.step(1)
    elapsed = sim_seconds(poses)
    allowed = FIRST_STEP_TOLERANCE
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
        f"pose stream after the first 1-step request, simulation time {elapsed:.3f} s "
        f"(iteration {stats.iterations}), physics running with gravity off",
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
    # Physics must be running: unanchored links fall about half of free fall at least.
    assert drift >= 0.25 * GRAVITY * elapsed**2, (
        f"links moved {drift:.2e} m in {elapsed:.3f} s; free fall is "
        f"{0.5 * GRAVITY * elapsed**2:.2e} m, so physics is probably not running"
    )
    record_property("max_drift_m", round(drift, 6))
    record_property("sim_seconds", round(elapsed, 4))


@pytest.fixture
def joint_session(tmp_path):
    world = build_world(DUAL_ARM, tmp_path, joint_state=True)
    live = GazeboSession(world, tmp_path, joint_models=instance_names())
    try:
        yield live
    finally:
        live.close()
        assert not live.group.group_alive(), "server processes survived teardown"


def test_every_instance_root_is_present_and_stays_within_free_fall(
    session, record_property
):
    """Both placements load, and each assembly root moves no more than gravity allows."""
    names = instance_names()
    assert len(names) == 2, names
    session.wait_ready()
    session.wait_models(names)
    _, poses = session.step(MANY_STEPS)
    elapsed = sim_seconds(poses)
    bound = FIRST_STEP_TOLERANCE + 1.5 * 0.5 * GRAVITY * elapsed**2
    model = compile_v1(load_document(DUAL_ARM))
    want, owner = reference()
    got = world_poses(poses, owner)
    drift = {}
    for name in names:
        root = model.instances[name].root_body
        assert root in got, f"root {root} of {name} is missing from the pose stream"
        assert all(math.isfinite(v) for v in got[root].translation), root
        drift[name] = math.dist(got[root].translation, want[root].translation)
        assert drift[name] <= bound, (root, drift[name], bound)
    for name, value in drift.items():
        record_property(f"root_drift_m_{name}", round(value, 6))


def test_joint_states_are_finite_named_and_inside_their_limits(
    joint_session, record_property
):
    names = instance_names()
    joint_session.wait_ready()
    joint_session.wait_models(names)
    joint_session.step(1)
    joint_session.step(MANY_STEPS)
    model = compile_v1(load_document(DUAL_ARM))
    worst = 0.0
    for name in names:
        expected = model.members_for(name).joints  # local name -> compiled key
        # The exporter may add fixed joints for frames, and a name may carry a
        # namespace prefix; compare the last path component.
        got = {
            joint.rsplit("/", 1)[-1]: position
            for joint, position in joint_positions(joint_session.joints[name]).items()
        }
        assert set(expected) <= set(got), (name, sorted(expected), sorted(got))
        for local, key in expected.items():
            position = got[local]
            assert math.isfinite(position), (name, local)
            limits = model.joints[key].limits
            if limits is not None and limits.lower is not None:
                assert position >= limits.lower - LIMIT_SLACK, (name, local, position)
            if limits is not None and limits.upper is not None:
                assert position <= limits.upper + LIMIT_SLACK, (name, local, position)
            worst = max(worst, abs(position))
    record_property("max_abs_joint_position", round(worst, 6))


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


CELL = ROOT / "examples" / "palletizing_cell" / "cell.json"


def test_palletizing_cell_loads_with_every_placement_and_anchored_arms(tmp_path):
    """The whole cell loads headless; each placement is a model in the pose stream.

    Static articulated placements (the arms) are anchored by a fixed joint to the
    world, not frozen, so the world must still start and step with them.
    """
    world = build_world(CELL, tmp_path, gravity=False)
    session = GazeboSession(world, tmp_path)
    try:
        session.wait_ready()
        _, poses = session.step(1)
        seen = {pose.name for pose in poses.pose}
        expected = set(compile_v1(load_document(CELL)).instances)
        assert expected <= seen, sorted(expected - seen)
        assert {"arm_a", "arm_b"} <= seen
    finally:
        session.close()
        assert not session.group.group_alive(), "server processes survived teardown"
