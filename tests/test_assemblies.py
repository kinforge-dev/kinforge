"""Compilation checks local membership before expanding or exporting instances."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from kinforge.cli import main
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.errors import CompileError
from kinforge.parser.loader import load_document

ROOT = Path(__file__).resolve().parents[1]
ARM = ROOT / "examples/simple_arm.json"


@pytest.mark.parametrize(
    "version,compile_doc", [("0.1", compile_v0), ("1.0", compile_v1)]
)
@pytest.mark.parametrize("placed", [True, False])
@pytest.mark.parametrize(
    "change,code,location,details",
    [
        ("child", "KF304", "/model/joints/0/child", ("child", "arm_link", "shoulder")),
        (
            "parent",
            "KF304",
            "/model/joints/0/parent",
            ("parent", "arm_base", "shoulder"),
        ),
        (
            "incoming",
            "KF305",
            "/assemblies/0/root",
            ("arm_link", "shoulder", "arm_base"),
        ),
        ("disconnected", "KF306", "/assemblies/0/root", ("arm_base", "arm_link")),
    ],
)
def test_bad_assembly(
    tmp_path, version, compile_doc, placed, change, code, location, details
):
    data = json.loads(ARM.read_text())
    data["version"] = version
    if not placed:
        data["instances"] = []
    assembly = data["assemblies"][0]
    if change == "child":
        assembly["bodies"].remove("arm_link")
    elif change == "parent":
        assembly["root"] = "arm_link"
        assembly["bodies"].remove("arm_base")
    elif change == "incoming":
        assembly["root"] = "arm_link"
    else:
        assembly["joints"] = []
    path = tmp_path / "model.json"
    path.write_text(json.dumps(data))
    doc = load_document(path)
    with pytest.raises(CompileError) as exc:
        compile_doc(doc)
    (issue,) = exc.value.diagnostics
    assert (issue.code, issue.pointer) == (code, location)
    assert "simple_arm" in issue.message
    assert all(detail in issue.message for detail in details)
    if change in ("child", "parent"):
        assert issue.related == ("/assemblies/0/joints/0",)
    out = tmp_path / "model.urdf"
    assert main(["build", str(path), "--out", str(out)]) == 1
    assert not out.exists()


@pytest.mark.parametrize("field", ["root", "bodies", "joints"])
def test_mutated_unused_assembly(field):
    doc = load_document(ARM)
    unused = deepcopy(doc.assemblies[0])
    unused.name = "unused"
    if field == "root":
        unused.root = "missing"
    else:
        getattr(unused, field).append("missing")
    doc.assemblies.append(unused)
    with pytest.raises(CompileError) as exc:
        compile_v0(doc)
    assert exc.value.diagnostics[0].pointer.startswith(f"/assemblies/1/{field}")


def test_two_trees_and_reuse_keep_their_own_roots():
    doc = load_document(ROOT / "tests/fixtures/two_arms.json")
    standalone = deepcopy(doc.assemblies[0])
    standalone.name = "stand"
    standalone.bodies = ["arm_base"]
    standalone.joints = []
    doc.assemblies.append(standalone)
    doc.instances.append(
        doc.instances[0].model_copy(
            update={"name": "third", "assembly": "stand", "namespace": None}
        )
    )
    compiled = compile_v0(doc)
    assert set(compiled.graph().roots()) == {
        "arm1/arm_base",
        "arm2/arm_base",
        "third/arm_base",
    }
    assert set(compiled.joints) == {"arm1/shoulder", "arm2/shoulder"}
