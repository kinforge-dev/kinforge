"""Exercise diagnostics at the public load, compilation and CLI boundaries."""

import json
from pathlib import Path

import pytest

from kinforge.cli import main
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.errors import CompileError, Diagnostic, SchemaValidationError, pointer
from kinforge.parser.loader import load_document
from kinforge.parser.validator import load_and_validate, validate_document

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def write_input(tmp_path, data):
    path = tmp_path / "input.json"
    path.write_text(json.dumps(data))
    return path


def test_reference_order_and_rendering(tmp_path):
    data = json.loads((EXAMPLES / "simple_arm.json").read_text())
    data["model"]["joints"][0]["child"] = "absent"
    data["model"]["frames"][0]["attached_to"] = "unknown"
    path = write_input(tmp_path, data)
    with pytest.raises(SchemaValidationError) as first:
        load_document(path)
    with pytest.raises(SchemaValidationError) as second:
        validate_document(data)
    assert first.value.to_json() == second.value.to_json()
    assert [item.pointer for item in first.value.diagnostics] == [
        "/model/frames/0/attached_to",
        "/model/joints/0/child",
    ]
    assert json.loads(first.value.to_json())[1] == {
        "pointer": "/model/joints/0/child",
        "code": "KF201",
        "severity": "error",
        "message": "joint 'shoulder' child 'absent' not found in bodies",
        "related": [],
        "remedy": "Use a declared body name.",
    }
    assert str(first.value).splitlines()[1] == (
        "error KF201 /model/joints/0/child: joint 'shoulder' child 'absent' "
        "not found in bodies. Use a declared body name."
    )


@pytest.mark.parametrize(
    "example,compile_doc",
    [
        ("simple_arm.json", compile_v0),
        ("industrial_arm.json", compile_v1),
    ],
)
def test_duplicate_placement_points_to_first(tmp_path, example, compile_doc):
    data = json.loads((EXAMPLES / example).read_text())
    data["instances"].append(dict(data["instances"][0], namespace="other"))
    path = write_input(tmp_path, data)
    with pytest.raises(CompileError) as exc:
        compile_doc(load_document(path))
    assert isinstance(exc.value, ValueError)
    assert exc.value.diagnostics == (
        Diagnostic(
            "/instances/1/name",
            "KF301",
            "Duplicate instance name 'arm1'",
            related=("/instances/0/name",),
            remedy="Give each placement a distinct name.",
        ),
    )
    assert "(see /instances/0/name)" in str(exc.value)
    out = tmp_path / "out.sdf"
    assert main(["build", str(path), "--out", str(out)]) == 1
    assert not out.exists()


def test_v1_lowering_preserves_template_location(tmp_path):
    data = json.loads((EXAMPLES / "industrial_arm.json").read_text())
    data["model"]["joints"][0]["child"] = "missing"
    path = write_input(tmp_path, data)
    with pytest.raises(CompileError) as exc:
        compile_v1(load_document(path))
    assert exc.value.diagnostics[0].pointer == "/model/joints/0/child"
    assert "missing" in str(exc.value)
    assert main(["build", str(path), "--out", str(tmp_path / "out.sdf")]) == 1


def test_initial_state_pointer_escapes_name(tmp_path):
    data = json.loads((EXAMPLES / "industrial_arm.json").read_text())
    data["instances"][0]["initial_joints"]["arm/a~b"] = 1
    with pytest.raises(SchemaValidationError) as exc:
        load_document(write_input(tmp_path, data))
    (issue,) = exc.value.diagnostics
    assert issue.code == "KF203"
    assert issue.pointer == "/instances/0/initial_joints/arm~1a~0b"
    assert issue.related == ("/model/joints",)


def test_structural_errors_preserve_locations_and_sort(tmp_path):
    data = {"version": "0.1", "model": {"bodies": [{"mass": -1}]}, "instances": [{}]}
    path = write_input(tmp_path, data)
    results = []
    for _ in range(2):
        with pytest.raises(SchemaValidationError) as exc:
            load_document(path)
        results.append(exc.value.to_json())
    assert results[0] == results[1]
    assert [i["pointer"] for i in json.loads(results[0])] == [
        "/instances/0/assembly",
        "/instances/0/name",
        "/model/bodies/0/mass",
        "/model/bodies/0/name",
    ]


def test_empty_pointer_and_non_object(tmp_path):
    assert pointer() == ""
    with pytest.raises(SchemaValidationError, match="<root>") as exc:
        load_document(write_input(tmp_path, []))
    assert exc.value.diagnostics[0].code == "KF103"


def test_parent_and_self_edge(tmp_path):
    data = json.loads((EXAMPLES / "simple_arm.json").read_text())
    data["model"]["joints"][0].update(parent="gone", child="gone")
    with pytest.raises(SchemaValidationError) as exc:
        load_document(write_input(tmp_path, data))
    assert {d.code for d in exc.value.diagnostics} == {"KF201", "KF202"}
    assert any(d.pointer.endswith("/parent") for d in exc.value.diagnostics)


def test_v0_helper_and_loader_preserve_read_failures(tmp_path):
    path = tmp_path / "invalid.json"
    path.write_text("{")
    for load in (load_document, load_and_validate):
        with pytest.raises(SchemaValidationError) as exc:
            load(path)
        assert exc.value.diagnostics[0].code == "KF101"
        assert isinstance(exc.value.__cause__, json.JSONDecodeError)


def test_unknown_version_diagnostic(tmp_path):
    with pytest.raises(SchemaValidationError) as exc:
        load_document(write_input(tmp_path, {"version": "9.9"}))
    (issue,) = exc.value.diagnostics
    assert (issue.code, issue.pointer) == ("KF102", "/version")
