"""Public compilation guarantees, with no extra call to graph()."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from kinforge.cli import main
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.errors import CompileError, ExportError
from kinforge.exporters.sdf import export_sdf
from kinforge.exporters.urdf import export_urdf
from kinforge.parser.loader import load_document

ROOT = Path(__file__).resolve().parents[1]
ARM = ROOT / "examples/simple_arm.json"


@pytest.fixture(params=[("0.1", compile_v0), ("1.0", compile_v1)])
def compiler(request):
    return request.param


@pytest.mark.parametrize("invalid", ["cycle", "duplicate", "forest"])
def test_compiler_rejects_invalid_graph(tmp_path, compiler, invalid, caplog):
    version, compile_doc = compiler
    data = json.loads(ARM.read_text())
    data["version"] = version
    joints = data["model"]["joints"]
    if invalid == "duplicate":
        joints.append(dict(joints[0], name="parallel"))
        data["assemblies"][0]["joints"].append("parallel")
        reason = "Duplicate edge"
    else:
        data.update(assemblies=[], instances=[])
        if invalid == "cycle":
            joints.append(
                dict(joints[0], name="back", parent="arm_link", child="arm_base")
            )
            reason = "Cycle detected"
        else:
            joints.clear()
            reason = "Expected one implicit root"
    source = tmp_path / "broken.json"
    source.write_text(json.dumps(data))
    with pytest.raises(CompileError, match=reason) as error:
        compile_doc(load_document(source))
    assert error.value.diagnostics[0].code == "KF307"
    out = tmp_path / "existing.urdf"
    out.write_text("original")
    assert main(["build", str(source), "--out", str(out)]) == 1
    assert str(error.value) in caplog.text
    assert out.read_text() == "original"
    assert not list(tmp_path.glob("*.joint_states.json"))


def test_invalid_frame_cannot_disappear_during_expansion(tmp_path, compiler):
    version, compile_doc = compiler
    data = json.loads(ARM.read_text())
    data["version"] = version
    source = tmp_path / "arm.json"
    source.write_text(json.dumps(data))
    doc = load_document(source)
    doc.model.frames[0].attached_to = "missing"
    with pytest.raises(CompileError) as error:
        compile_doc(doc)
    assert error.value.diagnostics[0].pointer == "/model/frames/0/attached_to"


def test_implicit_target_preflight(tmp_path, compiler):
    version, compile_doc = compiler
    data = json.loads(ARM.read_text())
    data.update(version=version, assemblies=[], instances=[])
    source = tmp_path / "arm.json"
    source.write_text(json.dumps(data))
    compiled = compile_doc(load_document(source))
    assert not compiled.instances
    export_urdf(compiled, str(tmp_path / "arm.urdf"))
    assert 'link name="arm_base"' in (tmp_path / "arm.urdf").read_text()
    dest = tmp_path / "subdir" / "arm.sdf"
    with pytest.raises(ExportError) as error:
        export_sdf(compiled, str(dest))
    assert error.value.diagnostics[0].code == "KF401"
    assert not dest.parent.exists()


def test_v1_world_keeps_independent_states_and_roots(tmp_path):
    data = json.loads((ROOT / "tests/fixtures/two_arms.json").read_text())
    data["version"] = "1.0"
    for inst, value in zip(data["instances"], (-1, 1), strict=True):
        inst["initial_joints"] = {"shoulder": value}
    source = tmp_path / "world.json"
    source.write_text(json.dumps(data))
    world = compile_v1(load_document(source))
    assert {
        key: (i.root_body, i.initial_joints) for key, i in world.instances.items()
    } == {
        "arm1": ("arm1/arm_base", {"shoulder": -1}),
        "arm2": ("arm2/arm_base", {"shoulder": 1}),
    }


@pytest.mark.parametrize("broken", ["frame", "root"])
def test_recheck_after_public_map_edit(tmp_path, broken):
    model = compile_v0(load_document(ARM))
    if broken == "frame":
        model.frames["arm1/tool0"] = replace(
            model.frames["arm1/tool0"], attached_to="unknown"
        )
    else:
        model.instances["arm1"] = replace(
            model.instances["arm1"], root_body="arm1/arm_link"
        )
    with pytest.raises(ExportError):
        export_sdf(model, str(tmp_path / "out.sdf"))
    assert not list(tmp_path.iterdir())
