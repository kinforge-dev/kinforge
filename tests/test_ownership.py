"""Verify instance ownership from source assemblies independently of golden XML."""

import json
from dataclasses import replace
from pathlib import Path

import pytest
from defusedxml.ElementTree import parse

from kinforge.cli import main
from kinforge.compiler.compiled import CompiledInstance, CompiledModel
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.errors import ExportError
from kinforge.exporters.sdf import export_sdf
from kinforge.model.body import Body
from kinforge.model.joint import Joint
from kinforge.parser.loader import load_document
from kinforge.parser.models_v1 import DocumentV1

ROOT = Path(__file__).resolve().parents[1]
ARMS = ROOT / "tests/fixtures/two_arms.json"


@pytest.mark.parametrize(
    "source,counts",
    [
        ("examples/simple_arm.json", {"arm1": (3, 2)}),
        ("tests/fixtures/two_arms.json", {"arm1": (3, 2), "arm2": (3, 2)}),
        ("examples/industrial_arm.json", {"arm1": (8, 7)}),
        (
            "examples/warehouse_world.json",
            {
                "floor": (1, 0),
                "shelf_a": (1, 0),
                "shelf_b": (1, 0),
                "cart_1": (3, 2),
                "cart_2": (3, 2),
            },
        ),
    ],
)
def test_sdf_membership_and_endpoints(tmp_path, source, counts):
    data = json.loads((ROOT / source).read_text())
    output = tmp_path / "world.sdf"
    assert main(["build", str(ROOT / source), "--out", str(output)]) == 0
    models = parse(output).findall(".//model")
    assert len(models) == len(counts)
    assert {m.get("name") for m in models} == set(counts)
    assemblies = {a["name"]: a for a in data["assemblies"]}
    joints = {j["name"]: j for j in data["model"]["joints"]}
    for inst in data["instances"]:
        model = next(m for m in models if m.get("name") == inst["name"])
        asm = assemblies[inst["assembly"]]
        prefix = (inst.get("namespace") or inst["name"]) + "/"
        links = {prefix + b for b in asm["bodies"]}
        edges = {
            prefix
            + name: (prefix + joints[name]["parent"], prefix + joints[name]["child"])
            for name in asm["joints"]
        }
        for frame in data["model"]["frames"]:
            if frame["attached_to"] in asm["bodies"]:
                key = prefix + frame["name"]
                links.add(key)
                edges[key + "::frame_fixed"] = (prefix + frame["attached_to"], key)
        assert (len(model.findall("link")), len(model.findall("joint"))) == counts[
            inst["name"]
        ]
        assert {link.get("name") for link in model.findall("link")} == links
        assert {
            joint.get("name"): (joint.findtext("parent"), joint.findtext("child"))
            for joint in model.findall("joint")
        } == edges
        assert all(
            parent in links and child in links for parent, child in edges.values()
        )


def test_nested_namespace_and_recompilation_are_isolated():
    data = json.loads(ARMS.read_text())
    data["version"] = "1.0"
    left, right = data["instances"]
    left.update(namespace="cell", initial_joints={"shoulder": 0.25})
    right.update(namespace="cell/right", initial_joints={"shoulder": -0.25})
    doc = DocumentV1.model_validate(data)
    first = compile_v1(doc)
    members = first.members_for("arm2")
    assert members.bodies["arm_base"] == "cell/right/arm_base"
    assert members.frames == {"tool0": "cell/right/tool0"}
    key = members.joints["shoulder"]
    assert first.joints[key].child == "cell/right/arm_link"
    with pytest.raises(TypeError):
        members.bodies["arm_base"] = "other"
    with pytest.raises(TypeError):
        first.instances["arm2"].initial_joints["shoulder"] = 0
    original = first.instances["arm2"].pose.xyz
    doc.instances[1].pose.xyz[0] += 1
    doc.instances[1].initial_joints["shoulder"] = 1
    doc.model.joints[0].axis[2] = 2
    second = compile_v1(doc)
    assert first.instances["arm2"].pose.xyz == original
    assert first.instances["arm2"].initial_joints["shoulder"] == -0.25
    assert first.joints[key].axis[2] == 1
    assert second.instances["arm2"].pose.xyz != original
    assert second.instances["arm2"].initial_joints["shoulder"] == 1
    assert second.joints[key].axis[2] == 2
    assert first.members_for("arm1").bodies["arm_base"] == "cell/arm_base"


def test_reject_cross_instance_edit(tmp_path):
    model = compile_v0(load_document(ARMS))
    joint = model.joints["arm1/shoulder"]
    model.joints[joint.name] = replace(joint, parent="arm2/arm_base")
    with pytest.raises(ExportError, match="outside instance"):
        export_sdf(model, str(tmp_path / "world.sdf"))


def test_legacy_python_world_uses_root_components():
    model = CompiledModel(
        bodies={k: Body(k) for k in ("left", "tip", "right")},
        joints={"hinge": Joint("hinge", "fixed", "left", "tip")},
        frames={},
        instances={k: CompiledInstance(k, None, k) for k in ("left", "right")},
    )
    assert set(model.members_for("left").bodies) == {"left", "tip"}
    assert model.members_for("right").joints == {}


def test_new_body_requires_membership():
    model = compile_v0(load_document(ARMS))
    model.bodies["orphan"] = Body("orphan")
    with pytest.raises(ValueError, match="ownership of bodies"):
        model.validate()
