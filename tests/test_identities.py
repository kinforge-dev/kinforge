"""Source-level identity checks before template and placement expansion."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from kinforge.cli import main
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.errors import CompileError, SchemaValidationError
from kinforge.parser.loader import load_document

ROOT = Path(__file__).resolve().parents[1]


def simple_arm():
    return json.loads((ROOT / "examples/simple_arm.json").read_text())


def save(tmp_path, data):
    path = tmp_path / "model.json"
    path.write_text(json.dumps(data))
    return path


@pytest.mark.parametrize("version", ["0.1", "1.0"])
@pytest.mark.parametrize("field", ["bodies", "joints"])
def test_assembly_cannot_repeat_member(version, field, tmp_path):
    data = simple_arm()
    data["version"] = version
    members = data["assemblies"][0][field]
    members.append(members[0])
    data["instances"] = []
    with pytest.raises(SchemaValidationError) as exc:
        load_document(save(tmp_path, data))
    (issue,) = exc.value.diagnostics
    assert issue.code == "KF205"
    assert issue.pointer == f"/assemblies/0/{field}/{len(members) - 1}"
    assert issue.related == (f"/assemblies/0/{field}/0",)


@pytest.mark.parametrize("name", ["", "arm/base", "arm::base", " base"])
def test_invalid_template_name(name, tmp_path):
    data = simple_arm()
    data["model"]["frames"][0]["name"] = name
    with pytest.raises(SchemaValidationError) as exc:
        load_document(save(tmp_path, data))
    assert exc.value.diagnostics[0].pointer == "/model/frames/0/name"


def test_frame_and_link_share_export_identity(tmp_path):
    data = simple_arm()
    data["model"]["frames"][0]["name"] = "arm_base"
    with pytest.raises(SchemaValidationError) as exc:
        load_document(save(tmp_path, data))
    (issue,) = exc.value.diagnostics
    assert issue.pointer == "/model/frames/0/name"
    assert issue.related == ("/model/bodies/0/name",)


def test_modified_templates_rechecked_by_public_compiler():
    doc = load_document(ROOT / "examples/simple_arm.json")
    doc.model.bodies.append(deepcopy(doc.model.bodies[0]))
    with pytest.raises(CompileError) as exc:
        compile_v0(doc)
    (issue,) = exc.value.diagnostics
    assert issue.pointer == "/model/bodies/2/name"
    assert issue.related == ("/model/bodies/0/name",)


@pytest.mark.parametrize(
    "version,compile_doc", [("0.1", compile_v0), ("1.0", compile_v1)]
)
def test_namespace_collision_reports_both_sources(version, compile_doc, tmp_path):
    data = simple_arm()
    data["version"] = version
    (first,) = data["instances"]
    first.pop("namespace")
    data["instances"].append(dict(first, name="arm2", namespace="arm1"))
    path = save(tmp_path, data)
    with pytest.raises(CompileError) as exc:
        compile_doc(load_document(path))
    (issue,) = exc.value.diagnostics
    assert issue.code == "KF303"
    assert issue.pointer == "/instances/1/namespace"
    assert issue.related == ("/instances/0/name",)
    assert "arm1/arm_base" in issue.message
    output = tmp_path / "out.sdf"
    assert main(["build", str(path), "--out", str(output)]) == 1
    assert not output.exists()


def test_repeated_v1_name_cannot_overwrite_initial_state():
    doc = load_document(ROOT / "examples/industrial_arm.json")
    other = deepcopy(doc.instances[0])
    other.initial_joints["joint_2_shoulder_pitch"] = -0.5
    other.namespace = "other"
    doc.instances.append(other)
    with pytest.raises(CompileError, match="Duplicate instance name"):
        compile_v1(doc)


def test_reuse_with_fallback_and_nested_namespaces():
    doc = load_document(ROOT / "tests/fixtures/two_arms.json")
    doc.instances[0].namespace = "cell/left"
    doc.instances[1].namespace = None
    result = compile_v0(doc)
    assert set(result.graph().roots()) == {"cell/left/arm_base", "arm2/arm_base"}


@pytest.mark.parametrize(
    "field,value", [("name", ""), ("namespace", "a//b"), ("assembly", "missing")]
)
def test_invalid_placement(field, value):
    doc = load_document(ROOT / "examples/simple_arm.json")
    setattr(doc.instances[0], field, value)
    with pytest.raises(CompileError) as exc:
        compile_v0(doc)
    assert exc.value.diagnostics[0].pointer == f"/instances/0/{field}"
