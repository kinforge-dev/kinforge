"""Independent rigid transform examples in a right-handed coordinate system."""

from math import nan, pi

import pytest

from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.model.frame import Pose as FramePose
from kinforge.model.instance import Pose as InstancePose
from kinforge.model.joint import Pose as JointPose
from kinforge.model.pose import Pose, Transform
from kinforge.parser.models_v0 import DocumentV0
from kinforge.parser.models_v1 import DocumentV1

HALF_PI = pi / 2


def check_rotation(actual, expected):
    for row, wanted in zip(actual, expected, strict=True):
        assert row == pytest.approx(wanted, abs=1e-10)


def test_rotated_offset_and_order():
    placement = Transform.from_pose(Pose((2, 0, 0), (0, 0, HALF_PI)))
    tool = Transform.from_pose(Pose((0.4, 0, 0), (HALF_PI, 0, 0)))
    world = placement.compose(tool)
    assert placement.apply_point((0.4, 0, 0)) == pytest.approx((2, 0.4, 0), abs=1e-10)
    assert world.translation == pytest.approx((2, 0.4, 0), abs=1e-10)
    check_rotation(world.rotation, ((0, 0, 1), (1, 0, 0), (0, 1, 0)))
    assert tool.compose(placement).translation == pytest.approx((2.4, 0, 0))
    assert world.apply_direction((0, 0, 1)) == pytest.approx((1, 0, 0))


def test_translation_has_no_effect_on_directions():
    shift = Transform(translation=(1, 2, 3))
    assert shift.apply_direction((2, -1, 4)) == (2, -1, 4)
    assert shift.apply_point((2, -1, 4)) == (3, 1, 7)


def test_fixed_axis_roll_then_pitch():
    rotation = Transform.from_pose(Pose(rpy=(HALF_PI, HALF_PI, 0)))
    check_rotation(rotation.rotation, ((0, 1, 0), (0, 0, -1), (-1, 0, 0)))


@pytest.mark.parametrize("angles", [(0.3, -0.4, 2.1), (0, HALF_PI, -0.77), (pi, 0, pi)])
def test_inverse(angles):
    transform = Transform.from_pose(Pose((-1.3, 2, 0.6), angles))
    inverse = transform.inverse()
    for result in (transform.compose(inverse), inverse.compose(transform)):
        assert result.translation == pytest.approx((0, 0, 0), abs=1e-10)
        check_rotation(result.rotation, ((1, 0, 0), (0, 1, 0), (0, 0, 1)))


@pytest.mark.parametrize(
    "version,document,compile_doc",
    [("0.1", DocumentV0, compile_v0), ("1.0", DocumentV1, compile_v1)],
)
def test_legacy_defaults(version, document, compile_doc):
    assert Pose is JointPose is InstancePose is FramePose
    doc = document.model_validate(
        {
            "version": version,
            "model": {
                "bodies": [{"name": "base"}, {"name": "tip"}],
                "joints": [
                    {
                        "name": "j",
                        "parent": "base",
                        "child": "tip",
                        "type": "fixed",
                        "origin": {},
                    }
                ],
                "frames": [
                    {"name": "tool", "attached_to": "tip", "pose": {"xyz": [1, 0, 0]}}
                ],
            },
        }
    )
    model = compile_doc(doc)
    assert model.joints["j"].origin == Pose()
    assert model.frames["tool"].pose.rpy is None
    assert Transform.from_pose(None) == Transform.from_pose(Pose()) == Transform()
    assert Transform.from_pose(model.frames["tool"].pose) == Transform(
        translation=(1, 0, 0)
    )


@pytest.mark.parametrize(
    "rotation",
    [
        ((1, 0, 0),),
        ((1, 0, 0), (0, 2, 0), (0, 0, 1)),
        ((1, 0, 0), (0, 1, 0), (0, 0, -1)),
        ((1, 0, 0), (0, 1, 0), (0, nan, 1)),
    ],
)
def test_reject_invalid_rotation(rotation):
    with pytest.raises(ValueError):
        Transform(rotation=rotation)


def test_input_lists_are_copied():
    xyz = [1, 2, 3]
    matrix = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    pose = Pose(xyz=xyz)
    transform = Transform(matrix, xyz)
    xyz[0] = 10
    matrix[0][0] = 3
    assert transform == Transform.from_pose(pose) == Transform(translation=(1, 2, 3))


@pytest.mark.parametrize(
    "rpy",
    [
        (0, 0, 0),
        (0.3, -0.4, 1.2),
        (-3.0, 0.5, 3.0),
        (HALF_PI, 0, 0),
        (0, HALF_PI - 1e-6, 0.7),
        (0.2, -HALF_PI + 1e-6, -0.7),
        (0.5, HALF_PI - 1e-12, 0.25),
    ],
)
def test_to_rpy_round_trip(rpy):
    transform = Transform.from_pose(Pose((1, 2, 3), rpy))
    rebuilt = Transform.from_pose(Pose(rpy=transform.to_rpy()))
    check_rotation(rebuilt.rotation, transform.rotation)


@pytest.mark.parametrize("pitch", [HALF_PI, -HALF_PI])
def test_to_rpy_gimbal_poles(pitch):
    transform = Transform.from_pose(Pose(rpy=(0.4, pitch, 0.9)))
    roll, got_pitch, yaw = transform.to_rpy()
    assert roll == 0.0
    assert got_pitch == pytest.approx(pitch)
    rebuilt = Transform.from_pose(Pose(rpy=(roll, got_pitch, yaw)))
    check_rotation(rebuilt.rotation, transform.rotation)


def test_to_rpy_known_values():
    assert Transform().to_rpy() == (0.0, 0.0, 0.0)
    rpy = Transform.from_pose(Pose(rpy=(0, 0, HALF_PI))).to_rpy()
    assert rpy == pytest.approx((0, 0, HALF_PI))


@pytest.mark.parametrize(
    "pose",
    [
        Pose(xyz=(1.0, -2.0, 0.5), rpy=(0.3, -0.4, 2.9)),
        Pose(xyz=(0.0, 0.0, 0.0), rpy=(0.0, pi / 2, 0.0)),
        Pose(xyz=(0.1, 0.2, 0.3), rpy=(1.0, -pi / 2, -2.0)),
        Pose(xyz=(0.1, 0.2, 0.3), rpy=(2.0, pi / 2 - 1e-10, 0.4)),
        Pose(xyz=(5.0, 0.0, 0.0), rpy=(pi, 0.0, pi)),
    ],
)
def test_to_pose_rebuilds_the_same_transform(pose):
    """Compare transforms, not angles: rpy is not unique at the poles."""
    transform = Transform.from_pose(pose)
    rebuilt = Transform.from_pose(transform.to_pose())
    assert rebuilt.translation == pytest.approx(transform.translation, abs=1e-12)
    for got, want in zip(rebuilt.rotation, transform.rotation, strict=True):
        assert got == pytest.approx(want, abs=1e-8)


def test_to_pose_of_a_composition_keeps_both_parts():
    parent = Transform.from_pose(Pose(xyz=(1, 2, 3), rpy=(0.0, 0.0, pi / 2)))
    child = Transform.from_pose(Pose(xyz=(0.5, 0, 0), rpy=(0.0, 0.2, 0.0)))
    pose = parent.compose(child).to_pose()
    assert pose.xyz == pytest.approx((1.0, 2.5, 3.0), abs=1e-12)
