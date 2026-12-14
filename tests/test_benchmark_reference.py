"""The reference answers of scripts/analyze_benchmark.py, recomputed from dual_arm.json.

Nothing in the table is trusted by hand: each number is derived here by forward
kinematics of the Kinforge example with the task's edit applied.
"""

import json
import sys
from copy import deepcopy
from math import pi
from pathlib import Path

import pytest

from kinforge import api
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.parser.loader import parse_object

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import analyze_benchmark as bench  # noqa: E402

DUAL_ARM = json.loads((ROOT / "examples/dual_arm.json").read_text())


def cell(right_pose=None, right_shoulder=None):
    doc = deepcopy(DUAL_ARM)
    right = doc["instances"][1]
    if right_pose is not None:
        right["pose"] = right_pose
    if right_shoulder is not None:
        right["initial_joints"] = {"shoulder": right_shoulder}
    return forward_kinematics(api.compile(parse_object(doc)), mode="default")


def yaw(transform):
    return transform.to_rpy()[2]


def derived(task, variant):
    """The reference quantities of ``task`` in pass ``variant``, from kinematics."""
    if (task, variant) == ("add_second_arm", 1):
        fk = cell()
        return {
            "right/marker@world": fk.world["right/marker"].translation,
            "right/tool0@world": fk.world["right/tool0"].translation,
            "right/tool0.x_axis@world": fk.world["right/tool0"].apply_direction(
                (1.0, 0.0, 0.0)
            ),
        }
    if (task, variant) == ("add_second_arm", 2):
        fk = cell({"xyz": [0, 2, 0], "rpy": [0, 0, -pi / 2]}, pi / 2)
        return {
            "right/marker@world": fk.world["right/marker"].translation,
            "right/tool0@world": fk.world["right/tool0"].translation,
            "right/tool0.x_axis@world": fk.world["right/tool0"].apply_direction(
                (1.0, 0.0, 0.0)
            ),
        }
    if task == "rotate_base":
        turn = pi if variant == 1 else -pi / 2
        fk = cell({"xyz": [2, 0, 0], "rpy": [0, 0, turn]})
        rel = fk.relative("right/marker", "left/marker")
        out = {
            "right/marker@world": fk.world["right/marker"].translation,
            "right/marker@left/marker": rel.translation,
        }
        if variant == 1:
            out["right/marker@left/marker.yaw"] = yaw(rel)
        return out
    if (task, variant) == ("report_relative_pose", 1):
        fk = cell()
        a = fk.relative("right/marker", "right/base")
        b = fk.relative("right/marker", "left/marker")
        return {
            "right/marker@right/base": a.translation,
            "right/marker@right/base.yaw": yaw(a),
            "right/marker@left/marker": b.translation,
            "right/marker@left/marker.yaw": yaw(b),
        }
    if (task, variant) == ("report_relative_pose", 2):
        fk = cell()
        a = fk.relative("left/tool0", "left/base")
        b = fk.relative("right/base", "left/marker")
        return {
            "left/tool0@left/base": a.translation,
            "left/tool0@left/base.yaw": yaw(a),
            "right/base@left/marker": b.translation,
            "right/base@left/marker.yaw": yaw(b),
        }
    raise AssertionError((task, variant))


NUMERIC = [key for key in bench.REFERENCE if key[0] != "locate_broken_endpoint"]


@pytest.mark.parametrize("key", NUMERIC, ids=lambda k: f"{k[0]}-pass{k[1]}")
def test_every_numeric_reference_answer_is_the_kinematic_result(key):
    got = derived(*key)
    assert got.keys() == bench.REFERENCE[key].keys()
    for name, want in bench.REFERENCE[key].items():
        value = got[name]
        if isinstance(want, float):
            delta = (value - want + pi) % (2 * pi) - pi
            assert abs(delta) < 1e-9, name
        else:
            assert value == pytest.approx(want, abs=1e-9), name


@pytest.mark.parametrize("key", NUMERIC, ids=lambda k: f"{k[0]}-pass{k[1]}")
def test_the_kinematic_answers_score_as_correct(key):
    reported = {
        name: list(value) if isinstance(value, tuple) else value
        for name, value in derived(*key).items()
    }
    assert bench.score_answer(key[0], key[1], reported) == (True, [])


def test_the_broken_endpoint_names_match_the_fixture():
    broken = json.loads((ROOT / "tests/fixtures/dual_arm_broken.json").read_text())
    frames = {f["name"]: f["attached_to"] for f in broken["model"]["frames"]}
    assert frames["marker"] == bench.REFERENCE[("locate_broken_endpoint", 1)]["target"]
    assert bench.REFERENCE[("locate_broken_endpoint", 1)]["element"] == "marker"
    assert any(j["name"] == "shoulder" for j in DUAL_ARM["model"]["joints"])
