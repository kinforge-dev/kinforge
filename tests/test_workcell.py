"""Numerical contract for inspection, export and comparison of the dual arm."""

import json
from pathlib import Path

import pytest
from defusedxml.ElementTree import parse

from kinforge.cli import main
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.errors import CompileError
from kinforge.parser.loader import load_document

ROOT = Path(__file__).parents[1]
BASELINE = ROOT / "examples/dual_arm.json"
MOVED = ROOT / "tests/fixtures/dual_arm_moved.json"
BROKEN = ROOT / "tests/fixtures/dual_arm_broken.json"


def test_only_right_base_moves():
    data = json.loads(BASELINE.read_text())
    data["instances"][1]["pose"]["xyz"][0] += 0.25
    assert data == json.loads(MOVED.read_text())


@pytest.mark.parametrize("path,x", [(BASELINE, 2.0), (MOVED, 2.25)])
@pytest.mark.parametrize("mode", ["default", "zero"])
def test_marker_reference_frames(path, x, mode):
    model = compile_v1(load_document(path))
    assert (
        len(model.instances),
        len(model.bodies),
        len(model.joints),
        len(model.frames),
    ) == (2, 4, 2, 4)
    assert model.instances["left_arm"].root_body == "left/base"
    assert model.instances["right"].root_body == "right/base"
    result = forward_kinematics(model, mode=mode)
    assert result.relative("left/marker").translation == pytest.approx((0.4, 0, 0))
    marker = result.relative("right/marker")
    assert marker.translation == pytest.approx((x, 0.4, 0))
    assert marker.apply_direction((1, 0, 0)) == pytest.approx((0, 1, 0))
    assert result.relative("right/marker", "right/base").translation == pytest.approx(
        (0.4, 0, 0)
    )
    assert result.relative("right/marker", "left/marker").translation == pytest.approx(
        (x - 0.4, 0.4, 0)
    )
    tool = result.relative("right/tool0")
    assert tool.translation == pytest.approx((x, 0, 0.25))
    expected = (1, 0, 0) if mode == "default" else (0, 1, 0)
    assert tool.apply_direction((1, 0, 0)) == pytest.approx(expected)


@pytest.mark.parametrize("path", [BASELINE, MOVED])
def test_workcell_export(tmp_path, path):
    out = tmp_path / "cell.sdf"
    assert main(["build", str(path), "--out", str(out)]) == 0
    models = parse(out).findall("world/model")
    assert [m.get("name") for m in models] == ["left_arm", "right"]
    for model, prefix in zip(models, ("left", "right"), strict=True):
        assert len(model.findall("link")) == 4
        assert len(model.findall("joint")) == 3
        marker = model.find(f"joint[@name='{prefix}/marker::frame_fixed']")
        assert marker.findtext("parent") == f"{prefix}/base"
        assert marker.findtext("child") == f"{prefix}/marker"


def test_broken_marker_is_diagnosed(tmp_path):
    with pytest.raises(CompileError) as error:
        compile_v1(load_document(BROKEN))
    assert error.value.diagnostics[0].pointer == "/model/frames/1/attached_to"
    assert main(["build", str(BROKEN), "--out", str(tmp_path / "cell.sdf")]) == 1
    assert not list(tmp_path.iterdir())
