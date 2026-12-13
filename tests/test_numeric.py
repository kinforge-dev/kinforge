"""Boundary cases for both document versions and direct Python callers."""

import json
from dataclasses import replace
from math import inf, nan
from pathlib import Path

import pytest

from kinforge.cli import main
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.errors import CompileError, ExportError, SchemaValidationError
from kinforge.exporters.sdf import export_sdf
from kinforge.exporters.urdf import export_urdf
from kinforge.model.body import Geometry
from kinforge.model.instance import Pose
from kinforge.parser.loader import load_document

ARM = Path(__file__).parents[1] / "examples/simple_arm.json"


def arm():
    return json.loads(ARM.read_text())


def load(tmp_path, data):
    source = tmp_path / "arm.json"
    source.write_text(json.dumps(data))
    return load_document(source)


@pytest.mark.parametrize("version", ["0.1", "1.0"])
@pytest.mark.parametrize("kind", ["fixed", "prismatic", "revolute"])
@pytest.mark.parametrize("norm", [0, 1e-13, 1e-12])
def test_invalid_axis(tmp_path, version, kind, norm):
    data = arm()
    data["version"] = version
    data["model"]["joints"][0].update(type=kind, axis=[0, norm, 0])
    with pytest.raises(SchemaValidationError) as error:
        load(tmp_path, data)
    (issue,) = error.value.diagnostics
    assert issue.pointer == "/model/joints/0/axis"
    assert "nonzero direction" in issue.remedy


@pytest.mark.parametrize("axis", [[0, 0, 1.1e-12], [3, 4, 0]])
def test_preserve_valid_axis(tmp_path, axis):
    data = arm()
    data["model"]["joints"][0]["axis"] = axis
    assert compile_v0(load(tmp_path, data)).joints["arm1/shoulder"].axis == tuple(axis)


@pytest.mark.parametrize(
    "path,value",
    [
        ("model/bodies/1/mass", inf),
        ("model/bodies/0/visual/size/2", -1),
        ("model/bodies/1/visual/radius", 0),
        ("model/bodies/1/collision/length", -1),
        ("model/bodies/1/collision/scale", [1, inf, 1]),
        ("model/joints/0/origin/xyz/0", nan),
        ("model/joints/0/limits/lower", -inf),
        ("model/joints/0/axis/1", inf),
        ("model/frames/0/pose/rpy/0", nan),
        ("instances/0/pose/xyz/0", nan),
    ],
)
def test_cli_rejects_invalid_values_before_export(tmp_path, caplog, path, value):
    data = arm()
    node = data
    *parents, key = path.split("/")
    for part in parents:
        node = node[int(part) if part.isdecimal() else part]
    node[int(key) if key.isdecimal() else key] = value
    with pytest.raises(SchemaValidationError):
        load(tmp_path, data)
    out = tmp_path / "robot.urdf"
    assert main(["build", str(tmp_path / "arm.json"), "--out", str(out)]) == 1
    assert f"/{path}" in caplog.text
    assert "Traceback" not in caplog.text
    assert not out.exists()


def test_reversed_bounds_report_both_values(tmp_path):
    data = arm()
    data["model"]["joints"][0]["limits"] = {"lower": 3, "upper": -3}
    with pytest.raises(SchemaValidationError, match="lower 3.0 > upper -3.0") as error:
        load(tmp_path, data)
    assert error.value.diagnostics[0].pointer == "/model/joints/0/limits"


def with_state(value):
    data = arm()
    data["version"] = "1.0"
    data["instances"][0]["initial_joints"] = {"shoulder": value}
    return data


@pytest.mark.parametrize(
    "limits,value,valid",
    [
        ({"lower": -3.14, "upper": 3.14}, 9, False),
        ({"lower": 0, "upper": 0}, 0, True),
        ({"lower": 0}, -0.1, False),
        ({"upper": 0}, 0.1, False),
        ({"upper": 0}, -10, True),
        ({"lower": 0}, 10, True),
        ({}, nan, False),
    ],
)
def test_state_bounds(tmp_path, limits, value, valid):
    data = with_state(value)
    data["model"]["joints"][0].update(type="prismatic", limits=limits)
    if valid:
        model = compile_v1(load(tmp_path, data))
        assert model.instances["arm1"].initial_joints == {"shoulder": value}
    else:
        with pytest.raises(SchemaValidationError) as error:
            load(tmp_path, data)
        assert (
            error.value.diagnostics[0].pointer == "/instances/0/initial_joints/shoulder"
        )


def test_initial_joint_must_belong_to_assembly(tmp_path):
    data = with_state(0)
    data["assemblies"][0].update(bodies=["arm_base"], joints=[])
    with pytest.raises(SchemaValidationError, match="outside assembly") as error:
        load(tmp_path, data)
    assert error.value.diagnostics[0].code == "KF206"


def test_fixed_joint_has_no_state(tmp_path):
    data = with_state(0)
    data["model"]["joints"][0].update(type="fixed", axis=None)
    with pytest.raises(SchemaValidationError, match="fixed joints"):
        load(tmp_path, data)


def test_mutated_documents(tmp_path):
    doc = load_document(ARM)
    doc.model.joints[0].axis[2] = 0
    with pytest.raises(CompileError, match="axis norm"):
        compile_v0(doc)
    v1 = load(tmp_path, with_state(0))
    v1.instances[0].initial_joints["shoulder"] = 9
    with pytest.raises(CompileError, match="upper limit"):
        compile_v1(v1)


@pytest.mark.parametrize(
    "export,error", [(export_sdf, ExportError), (export_urdf, ValueError)]
)
@pytest.mark.parametrize(
    "field", ["radius", "pose", "state", "scale", "limits", "axis"]
)
def test_programmatic_export(tmp_path, export, error, field):
    model = compile_v0(load_document(ARM))
    body = model.bodies["arm1/arm_base"]
    inst = model.instances["arm1"]
    joint = model.joints["arm1/shoulder"]
    if field == "radius":
        model.bodies[body.name] = replace(body, visual=Geometry("sphere", radius=0))
    elif field == "scale":
        model.bodies[body.name] = replace(
            body, collision=Geometry("mesh", uri="x", scale=(1, inf, 1))
        )
    elif field == "pose":
        model.instances[inst.name] = replace(inst, pose=Pose(rpy=(0, 0, nan)))
    elif field == "state":
        model.instances[inst.name] = replace(inst, initial_joints={"shoulder": inf})
    elif field == "limits":
        model.joints[joint.name] = replace(
            joint, limits=replace(joint.limits, upper=inf)
        )
    else:
        model.joints[joint.name] = replace(joint, axis=(0, 0, 0))
    output = tmp_path / "robot.xml"
    with pytest.raises(error):
        export(model, str(output))
    assert not output.exists()
