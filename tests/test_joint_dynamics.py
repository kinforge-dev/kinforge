"""Joint effort and velocity limits: schema 1.1, exporters, reader and diff."""

import json
import logging
from copy import deepcopy
from pathlib import Path

import pytest
from defusedxml.ElementTree import fromstring

from kinforge import api
from kinforge.errors import KinforgeError
from kinforge.exporters.sdf import render_sdf
from kinforge.exporters.urdf import render_urdf
from kinforge.importers.urdf import read_urdf
from kinforge.model.joint import JointLimits
from kinforge.parser.loader import parse_object
from kinforge.review.diff import compare

ROOT = Path(__file__).resolve().parent.parent
DUAL_ARM = ROOT / "examples/dual_arm.json"


def dual_arm_11(**limits) -> dict:
    data = json.loads(DUAL_ARM.read_text(encoding="utf-8"))
    data["version"] = "1.1"
    data["model"]["joints"][0]["limits"].update(limits)
    return data


def compiled(data):
    return api.compile(parse_object(data))


def write(tmp_path, data, name="doc.json"):
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


# --- schema ---------------------------------------------------------------------


def test_compiled_joints_of_every_instance_carry_the_limits():
    model = compiled(dual_arm_11(effort=12.5, velocity=3.0))
    for key in ("left/shoulder", "right/shoulder"):
        assert model.joints[key].limits == JointLimits(-3.14, 3.14, 12.5, 3.0)


def test_each_limit_is_optional_and_zero_is_a_value():
    only_effort = compiled(dual_arm_11(effort=4.0)).joints["left/shoulder"].limits
    assert (only_effort.effort, only_effort.velocity) == (4.0, None)
    zero = compiled(dual_arm_11(velocity=0)).joints["left/shoulder"].limits
    assert (zero.effort, zero.velocity) == (None, 0.0)
    plain = compiled(dual_arm_11()).joints["left/shoulder"].limits
    assert (plain.effort, plain.velocity) == (None, None)


@pytest.mark.parametrize("bad", [-1.0, float("nan"), float("inf"), "5", True])
@pytest.mark.parametrize("field", ["effort", "velocity"])
def test_invalid_values_are_input_errors_with_a_pointer(field, bad):
    with pytest.raises(KinforgeError) as caught:
        parse_object(dual_arm_11(**{field: bad}))
    (first, *_) = caught.value.diagnostics
    assert first.code == "KF103"
    assert first.pointer == f"/model/joints/0/limits/{field}"


@pytest.mark.parametrize("version", ["0.1", "1.0"])
def test_older_versions_still_reject_the_new_fields(version):
    data = dual_arm_11(effort=1.0)
    data["version"] = version
    if version == "0.1":
        del data["instances"], data["assemblies"]
    with pytest.raises(KinforgeError) as caught:
        parse_object(data)
    assert caught.value.diagnostics[0].code == "KF103"
    assert caught.value.diagnostics[0].pointer == "/model/joints/0/limits/effort"


def test_implicit_models_keep_local_joint_names():
    data = {
        "version": "1.1",
        "model": {
            "bodies": [{"name": "a"}, {"name": "b"}],
            "joints": [
                {
                    "name": "j",
                    "type": "revolute",
                    "parent": "a",
                    "child": "b",
                    "axis": [0, 0, 1],
                    "limits": {"lower": -1, "upper": 1, "effort": 7, "velocity": 2},
                }
            ],
        },
    }
    assert compiled(data).joints["j"].limits == JointLimits(-1.0, 1.0, 7.0, 2.0)


# --- exporters ------------------------------------------------------------------


def test_urdf_writes_the_authored_limits_and_placeholders_for_the_rest():
    both = fromstring(
        render_urdf(compiled(dual_arm_11(effort=12.5, velocity=3.0)), "r", "left_arm")
    )
    limit = both.find("joint/limit")
    assert dict(limit.attrib) == {
        "lower": "-3.14",
        "upper": "3.14",
        "effort": "12.5",
        "velocity": "3.0",
    }
    one = fromstring(render_urdf(compiled(dual_arm_11(velocity=3.0)), "r", "left_arm"))
    assert (
        one.find("joint/limit").get("effort"),
        one.find("joint/limit").get("velocity"),
    ) == (
        "1.0",
        "3.0",
    )
    none = fromstring(render_urdf(compiled(dual_arm_11()), "r", "left_arm"))
    assert none.find("joint/limit").get("effort") == "1.0"


def test_sdf_writes_effort_and_velocity_after_the_bounds_when_given():
    root = fromstring(render_sdf(compiled(dual_arm_11(effort=12.5, velocity=3.0))))
    limit = next(root.iter("limit"))
    assert [(c.tag, c.text) for c in limit] == [
        ("lower", "-3.14"),
        ("upper", "3.14"),
        ("effort", "12.5"),
        ("velocity", "3.0"),
    ]
    plain = fromstring(render_sdf(compiled(dual_arm_11())))
    assert [c.tag for c in next(plain.iter("limit"))] == ["lower", "upper"]


def test_a_document_without_the_fields_exports_like_version_1_0():
    old = api.compile(api.load(DUAL_ARM))
    new = compiled(dual_arm_11())
    assert render_sdf(new) == render_sdf(old)
    assert render_urdf(new, "r", "left_arm") == render_urdf(old, "r", "left_arm")


def test_the_urdf_preflight_names_only_what_is_still_a_placeholder(caplog):
    def messages(**limits):
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="kinforge.exporters.capabilities"):
            render_urdf(compiled(dual_arm_11(**limits)), "r", "left_arm")
        return [r.getMessage() for r in caplog.records if "KF409" in r.getMessage()]

    assert "effort and velocity" in messages()[0]
    (one,) = messages(effort=4.0)
    assert one.endswith("velocity") or "velocity" in one.split(":")[-1]
    assert "effort" not in one.split(":")[-1]
    assert messages(effort=4.0, velocity=2.0) == []


# --- reader ---------------------------------------------------------------------


def test_the_reader_reads_effort_and_velocity_and_reports_nothing_for_them(tmp_path):
    path = tmp_path / "r.urdf"
    path.write_bytes(
        render_urdf(compiled(dual_arm_11(effort=12.5, velocity=3.0)), "r", "left_arm")
    )
    result = read_urdf(path)
    assert result.model.joints["left/shoulder"].limits == JointLimits(
        -3.14, 3.14, 12.5, 3.0
    )
    assert not any(
        "effort" in d.message or "velocity" in d.message for d in result.diagnostics
    )


def test_a_negative_limit_in_a_urdf_is_an_input_error(tmp_path):
    path = tmp_path / "bad.urdf"
    path.write_text(
        '<robot name="r"><link name="a"/><link name="b"/>'
        '<joint name="j" type="revolute"><parent link="a"/><child link="b"/>'
        '<axis xyz="0 0 1"/><limit lower="0" upper="1" effort="-2" velocity="1"/>'
        "</joint></robot>",
        encoding="utf-8",
    )
    with pytest.raises(KinforgeError) as caught:
        read_urdf(path)
    assert caught.value.diagnostics[0].code == "KF103"
    assert "effort" in caught.value.diagnostics[0].message


def test_an_exported_urdf_reads_back_with_no_coverage_gap(tmp_path):
    for name in ("simple_arm", "industrial_arm", "two_arms.arm1"):
        result = read_urdf(ROOT / "tests/golden" / f"{name}.urdf")
        assert result.coverage == (), name


# --- diff -----------------------------------------------------------------------


def test_effort_and_velocity_edits_are_direct_changes_with_units(tmp_path):
    base = write(tmp_path, dual_arm_11(effort=10.0, velocity=2.0), "base.json")
    head = write(tmp_path, dual_arm_11(effort=15.0, velocity=2.5), "head.json")
    result = compare(base, head)
    changes = {c.field: c for c in result.changes}
    assert (changes["limits/effort"].before, changes["limits/effort"].after) == (
        10.0,
        15.0,
    )
    assert changes["limits/effort"].unit == "N*m"
    assert changes["limits/velocity"].unit == "rad/s"
    data = json.loads(result.to_json())
    assert (
        data["units"]["N*m"] == "newton metre"
        and data["units"]["rad/s"] == "radian per second"
    )
    assert "N" not in data["units"]


def test_a_report_declares_only_the_units_it_uses():
    data = json.loads(
        compare(DUAL_ARM, ROOT / "tests/fixtures/dual_arm_moved.json").to_json()
    )
    assert data["units"] == {"kg": "kilogram", "m": "metre", "rad": "radian"}


def test_prismatic_limits_use_newtons_and_metres_per_second(tmp_path):
    def doc(effort):
        data = deepcopy(dual_arm_11())
        joint = data["model"]["joints"][0]
        joint.update(type="prismatic", axis=[1, 0, 0])
        joint["limits"] = {"lower": 0, "upper": 1, "effort": effort, "velocity": 1}
        for inst in data["instances"]:
            inst["initial_joints"] = {}
        return data

    result = compare(
        write(tmp_path, doc(5.0), "a.json"), write(tmp_path, doc(6.0), "b.json")
    )
    (change,) = result.changes
    assert (change.field, change.unit) == ("limits/effort", "N")


def test_a_diff_with_changes_that_have_no_unit_still_renders_json():
    data = json.loads(
        compare(
            ROOT / "examples/simple_arm.json", ROOT / "examples/industrial_arm.json"
        ).to_json()
    )
    assert data["units"] == {"kg": "kilogram", "m": "metre", "rad": "radian"}


def test_a_component_file_can_give_effort_and_velocity(tmp_path):
    import shutil

    shutil.copytree(ROOT / "examples/parts", tmp_path / "parts")
    shutil.copy(ROOT / "examples/conveyor_component.json", tmp_path / "doc.json")
    part = tmp_path / "parts/conveyor.component.json"
    data = json.loads(part.read_text(encoding="utf-8"))
    data["model"]["joints"][0]["limits"].update(effort=9.0, velocity=1.5)
    part.write_text(json.dumps(data), encoding="utf-8")
    model = api.compile(api.load(tmp_path / "doc.json"))
    for belt in ("belt_a", "belt_b"):
        limits = model.joints[f"{belt}/end_roller_joint"].limits
        assert (limits.lower, limits.upper) == (-3.14, 3.14)
        assert (limits.effort, limits.velocity) == (9.0, 1.5)
