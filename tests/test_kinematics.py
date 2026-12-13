"""Check forward kinematics against hand-derived world and relative poses."""

import json
from math import nan, pi
from pathlib import Path

import pytest

from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.parser.models_v0 import DocumentV0
from kinforge.parser.models_v1 import DocumentV1


def chain():
    # Deliberately declare the joints in reverse traversal order.
    return compile_v0(
        DocumentV0.model_validate(
            {
                "version": "0.1",
                "model": {
                    "bodies": [
                        {"name": name} for name in ("root", "rotor", "rail", "end")
                    ],
                    "joints": [
                        {
                            "name": "weld",
                            "type": "fixed",
                            "parent": "rail",
                            "child": "end",
                            "origin": {"xyz": [0, 0, 0.3]},
                        },
                        {
                            "name": "slide",
                            "type": "prismatic",
                            "parent": "rotor",
                            "child": "rail",
                            "axis": [4, 0, 0],
                            "origin": {"xyz": [1, 0, 0]},
                        },
                        {
                            "name": "turn",
                            "type": "revolute",
                            "parent": "root",
                            "child": "rotor",
                            "axis": [0, 0, 2],
                            "limits": {"lower": -pi, "upper": pi},
                        },
                    ],
                    "frames": [
                        {
                            "name": "tool",
                            "attached_to": "rotor",
                            "pose": {"xyz": [1, 0, 0]},
                        }
                    ],
                },
            }
        )
    )


def test_mixed_chain():
    result = forward_kinematics(chain(), overrides={"turn": pi / 2, "slide": 0.2})
    assert result.version == "0.1"
    assert result.positions == {"turn": pi / 2, "slide": 0.2}
    assert result.world["tool"].translation == pytest.approx((0, 1, 0))
    assert result.world["end"].translation == pytest.approx((0, 1.2, 0.3))
    assert result.relative("rail", "tool").translation == pytest.approx((0.2, 0, 0))
    for row, expected in zip(
        result.world["end"].rotation, ((0, -1, 0), (1, 0, 0), (0, 0, 1)), strict=True
    ):
        assert row == pytest.approx(expected, abs=1e-10)


def test_implicit_zero_and_unit_axis():
    model = chain()
    result = forward_kinematics(model)
    assert result.sources == {"turn": "zero", "slide": "zero"}
    moved = forward_kinematics(model, overrides={"slide": 0.2})
    assert moved.relative("rail", "tool").translation == pytest.approx((0.2, 0, 0))
    assert model.joints["slide"].axis == (4, 0, 0)


def test_two_arms_resolve_local_defaults_once():
    path = Path(__file__).parents[1] / "tests/fixtures/two_arms.json"
    data = json.loads(path.read_text())
    data["version"] = "1.0"
    data["model"]["frames"][0]["pose"]["xyz"] = [1, 0, 0]
    left, right = data["instances"]
    left["initial_joints"] = {"shoulder": pi / 2}
    right.update(namespace="cell/right", initial_joints={"shoulder": -pi / 2})
    right["pose"]["rpy"] = [0, 0, pi / 2]
    model = compile_v1(DocumentV1.model_validate(data))
    default = forward_kinematics(model)
    assert default.version == "1.0"
    assert default.sources["cell/right/shoulder"] == "initial_joints"
    assert default.relative("arm1/tool0").translation == pytest.approx((0, 1, 0.05))
    assert default.relative("cell/right/tool0").translation == pytest.approx(
        (2, 0, 0.05)
    )
    changed = forward_kinematics(model, overrides={"cell/right/shoulder": 0})
    assert changed.positions["cell/right/shoulder"] == 0
    assert changed.sources["cell/right/shoulder"] == "override"
    assert changed.relative("cell/right/tool0").translation == pytest.approx(
        (1, 1, 0.05)
    )
    assert changed.world["arm1/tool0"] == default.world["arm1/tool0"]
    assert model.instances["arm2"].initial_joints == {"shoulder": -pi / 2}
    zero = forward_kinematics(model, mode="zero")
    assert zero.relative("arm1/tool0").translation == pytest.approx((1, 0, 0.05))
    assert zero.positions == {"arm1/shoulder": 0, "cell/right/shoulder": 0}
    with pytest.raises(TypeError):
        zero.positions["arm1/shoulder"] = 1
    with pytest.raises(ValueError, match="Unknown joint"):
        forward_kinematics(model, overrides={"shoulder": 0})


@pytest.mark.parametrize(
    "key,value,reason",
    [
        ("weld", 0, "fixed"),
        ("slide", nan, "finite"),
        ("turn", 4, "upper limit"),
    ],
)
def test_invalid_overrides(key, value, reason):
    with pytest.raises(ValueError, match=reason):
        forward_kinematics(chain(), overrides={key: value})


def test_unknown_state_and_reference():
    with pytest.raises(ValueError, match="Unknown state mode"):
        forward_kinematics(chain(), mode="bad")
    with pytest.raises(ValueError, match="reference"):
        forward_kinematics(chain()).relative("tool", "reference")


def test_oblique_axis_in_translated_joint_frame():
    from dataclasses import replace

    from kinforge.model.pose import Pose

    model = chain()
    model.joints["turn"] = replace(
        model.joints["turn"], axis=(1, 1, 1), origin=Pose((2, 0, 0), (pi / 2, 0, 0))
    )
    # 120 degrees around (1,1,1) maps X to Y. The origin rotates Y to Z.
    result = forward_kinematics(model, overrides={"turn": 2 * pi / 3})
    assert result.world["tool"].translation == pytest.approx((2, 0, 1), abs=1e-10)
