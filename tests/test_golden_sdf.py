import json
from pathlib import Path
from typing import cast

import defusedxml
import pytest
from defusedxml.ElementTree import fromstring, tostring

defusedxml.defuse_stdlib()  # type: ignore[no-untyped-call] # nosec B404

from kinforge.cli import main  # noqa: E402
from kinforge.compiler.compiler_v0 import compile_v0  # noqa: E402
from kinforge.compiler.compiler_v1 import compile_v1  # noqa: E402
from kinforge.exporters.sdf import export_sdf  # noqa: E402
from kinforge.parser.loader import load_document  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def _canon(xml_text: str) -> bytes:
    el = fromstring(xml_text.encode("utf-8"))
    return tostring(el)


def _run_and_compare(json_name: str, golden_name: str, tmp_path: Path):
    src = ROOT / "examples" / json_name
    golden = ROOT / "tests" / "golden" / golden_name
    out = tmp_path / golden_name

    doc = load_document(src)

    # Determine version and compile accordingly
    if getattr(doc, "version", None) == "1.0":
        compiled = compile_v1(doc)  # type: ignore[arg-type]
    else:
        compiled = compile_v0(doc)  # type: ignore[arg-type]

    export_sdf(compiled, str(out))

    _compare_xml(out, golden)


def _compare_xml(out, golden):
    got = _canon(out.read_text())
    expected = _canon(golden.read_text())
    assert got == expected  # nosec B101


def test_golden_simple_arm(tmp_path):
    _run_and_compare(
        "simple_arm.json",
        "simple_arm.sdf",
        tmp_path,
    )


def test_golden_kuka_like_arm(tmp_path):
    _run_and_compare(
        "industrial_arm.json",
        "industrial_arm.sdf",
        tmp_path,
    )


def test_golden_warehouse_world(tmp_path):
    """Test multi-model export with warehouse world example."""
    _run_and_compare(
        "warehouse_world.json",
        "warehouse_world.sdf",
        tmp_path,
    )


@pytest.mark.parametrize(
    "source, filename, extra",
    [
        ("tests/fixtures/implicit.json", "implicit.urdf", []),
        ("examples/simple_arm.json", "simple_arm.urdf", []),
        ("tests/fixtures/two_arms.json", "two_arms.arm1.urdf", ["--instance", "arm1"]),
        ("tests/fixtures/two_arms.json", "two_arms.arm2.urdf", ["--instance", "arm2"]),
        ("tests/fixtures/two_arms.json", "two_arms.sdf", []),
        ("examples/industrial_arm.json", "industrial_arm.urdf", []),
    ],
)
def test_additional_exports(source, filename, extra, tmp_path):
    out = tmp_path / filename
    assert main(["build", str(ROOT / source), "--out", str(out), *extra]) == 0
    _compare_xml(out, ROOT / "tests/golden" / filename)


@pytest.mark.parametrize(
    "source, names",
    [
        ("examples/simple_arm.json", ["arm1"]),
        ("tests/fixtures/two_arms.json", ["arm1", "arm2"]),
    ],
)
def test_arm_ownership_before_export(source, names):
    model = compile_v0(load_document(ROOT / source))
    assert set(model.instances) == set(names)
    assert set(model.graph().roots()) == {f"{n}/arm_base" for n in names}
    assert set(model.bodies) == {
        f"{n}/{body}" for n in names for body in ("arm_base", "arm_link")
    }
    assert set(model.joints) == {f"{n}/shoulder" for n in names}
    assert set(model.frames) == {f"{n}/tool0" for n in names}
    for name in names:
        joint = model.joints[f"{name}/shoulder"]
        assert model.instances[name].root_body == joint.parent == f"{name}/arm_base"
        assert (
            model.frames[f"{name}/tool0"].attached_to
            == joint.child
            == f"{name}/arm_link"
        )


@pytest.mark.parametrize("fmt", ["sdf", "urdf"])
def test_initial_state_is_separate_from_xml(fmt, tmp_path):
    src = ROOT / "examples/industrial_arm.json"
    out = tmp_path / f"industrial_arm.{fmt}"
    sidecar = out.with_suffix(".arm1.joint_states.json")
    expected = json.loads((ROOT / "tests/golden" / sidecar.name).read_text())
    assert main(["build", str(src), "--out", str(out)]) == 0
    assert json.loads(sidecar.read_text()) == expected
    original = out.read_bytes()

    data = json.loads(src.read_text())
    data["instances"][0]["initial_joints"]["joint_2_shoulder_pitch"] = 0.25
    changed = tmp_path / src.name
    changed.write_text(json.dumps(data))
    assert main(["build", str(changed), "--out", str(out)]) == 0
    assert json.loads(sidecar.read_text()) == dict(
        expected, joint_2_shoulder_pitch=0.25
    )
    assert out.read_bytes() == original


def test_golden_comparison_detects_changed_mass(tmp_path):
    golden = ROOT / "tests/golden/simple_arm.sdf"
    changed = tmp_path / golden.name
    tree = fromstring(golden.read_bytes())
    mass = tree.find("model/link/inertial/mass")
    mass.text = str(float(mass.text) + 1)
    changed.write_bytes(tostring(tree))
    with pytest.raises(AssertionError):
        _compare_xml(changed, golden)
