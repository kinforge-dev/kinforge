"""SDF worlds parsed by libsdformat: independent models, anchoring and placement.

Skipped with the rest of the conformance tests when the bindings are missing.
"""

from pathlib import Path

import pytest
from test_sdformat import (  # noqa: E402
    MODEL_FRAME,
    ROOT,
    TOL,
    assert_same,
    check,
    compile_file,
    load_models,
    sdformat,
    to_transform,
)

from kinforge.compiler.kinematics import forward_kinematics  # noqa: E402
from kinforge.exporters.sdf import render_sdf  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
BASELINE = ROOT / "examples" / "dual_arm.json"
CELLS = {
    "baseline": BASELINE,
    "moved": FIXTURES / "dual_arm_moved.json",
    "rotated": FIXTURES / "dual_arm_rotated.json",
    "pedestal": FIXTURES / "pedestal_arm.json",
}


def world_of(path: Path):
    compiled = compile_file(path)
    root = sdformat.Root()
    root.load_sdf_string(render_sdf(compiled).decode())
    assert root.world_count() == 1
    return compiled, root.world_by_index(0)


@pytest.mark.parametrize("name", CELLS)
def test_every_link_frame_joint_and_axis_resolves_to_the_oracle(name):
    assert check(compile_file(CELLS[name])) > 0


@pytest.mark.parametrize("name", CELLS)
def test_one_model_per_instance_with_the_instance_pose_and_members(name):
    compiled, world = world_of(CELLS[name])
    fk = forward_kinematics(compiled, mode="zero")
    assert world.model_count() == len(compiled.instances)
    for i in range(world.model_count()):
        model = world.model_by_index(i)
        instance = compiled.instances[model.name()]
        members = compiled.members_for(instance.name)
        # The model frame is the instance placement, applied once.
        assert_same(
            to_transform(model.semantic_pose().resolve()),
            fk.world[instance.root_body],
            model.name(),
        )
        assert model.link_count() == len(members.bodies) + len(members.frames)
        expected_joints = len(members.joints) + len(members.frames)
        anchored = int(model.joint_name_exists(f"{instance.root_body}__fixed"))
        assert model.joint_count() == expected_joints + anchored


def test_marker_coordinates_match_the_asymmetric_cell():
    """Resolved in the world frame, the markers sit where the issue's table says."""
    compiled, world = world_of(BASELINE)
    expected = {"left/marker": (0.4, 0.0, 0.0), "right/marker": (2.0, 0.4, 0.0)}
    found = {}
    for i in range(world.model_count()):
        model = world.model_by_index(i)
        origin = to_transform(model.semantic_pose().resolve())
        for name in expected:
            if model.link_name_exists(name):
                link = model.link_by_name(name).semantic_pose().resolve(MODEL_FRAME)
                found[name] = origin.compose(to_transform(link)).translation
    assert found.keys() == expected.keys()
    for name, xyz in expected.items():
        assert found[name] == pytest.approx(xyz, abs=TOL), name


def test_only_the_right_model_resolves_differently_when_it_moves():
    base = {m.name(): m for m in load_models_of(CELLS["baseline"])}
    moved = {m.name(): m for m in load_models_of(CELLS["moved"])}

    def links(model):
        return {
            model.link_by_index(i)
            .name(): to_transform(model.link_by_index(i).semantic_pose().resolve())
            .translation
            for i in range(model.link_count())
        }

    def pose(model):
        return to_transform(model.semantic_pose().resolve()).translation

    assert pose(moved["left_arm"]) == pytest.approx(pose(base["left_arm"]), abs=TOL)
    assert links(moved["left_arm"]) == links(base["left_arm"])
    assert pose(moved["right"])[0] == pytest.approx(
        pose(base["right"])[0] + 0.25, abs=TOL
    )
    # Inside the right model nothing moved: its links keep their model-frame poses.
    assert links(moved["right"]) == links(base["right"])


def load_models_of(path):
    return load_models(render_sdf(compile_file(path)))


def test_an_anchored_shoulder_stays_a_movable_joint():
    compiled, world = world_of(CELLS["pedestal"])
    left = next(
        world.model_by_index(i)
        for i in range(world.model_count())
        if world.model_by_index(i).name() == "left_arm"
    )
    assert left.static() is False
    anchor = left.joint_by_name("left/base__fixed")
    assert anchor.parent_name() == "world"
    assert anchor.child_name() == "left/base"
    assert anchor.type() == sdformat.JointType.FIXED
    shoulder = left.joint_by_name("left/shoulder")
    assert shoulder.type() == sdformat.JointType.REVOLUTE
    assert shoulder.parent_name() == "left/base"
    assert shoulder.child_name() == "left/arm_link"
    assert compiled.instances["left_arm"].static is True
