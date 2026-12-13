"""Compare imported URDF models with source models and check reader diagnostics."""

from pathlib import Path

import pytest

from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.errors import SchemaValidationError
from kinforge.importers import read_urdf
from kinforge.model.body import Geometry
from kinforge.model.joint import JointLimits
from kinforge.model.pose import Pose, Transform
from kinforge.parser.loader import load_document

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "tests/golden"
SOURCES = {
    "implicit": "tests/fixtures/implicit.json",
    "industrial_arm": "examples/industrial_arm.json",
    "simple_arm": "examples/simple_arm.json",
    "two_arms": "tests/fixtures/two_arms.json",
}


@pytest.mark.parametrize("golden", sorted(GOLDEN.glob("*.urdf")), ids=lambda p: p.stem)
def test_golden_round_trip(golden: Path) -> None:
    original = golden.read_bytes()
    document = load_document(ROOT / SOURCES[golden.stem])
    expected = (
        compile_v0(document) if document.version == "0.1" else compile_v1(document)
    )
    model, warnings = read_urdf(golden)

    assert golden.read_bytes() == original
    assert model.bodies == expected.bodies
    assert model.joints.keys() == expected.joints.keys()
    for name, joint in model.joints.items():
        source = expected.joints[name]
        assert (joint.name, joint.type, joint.parent, joint.child) == (
            source.name,
            source.type,
            source.parent,
            source.child,
        )
        assert joint.axis == source.axis
        assert joint.limits == source.limits
        assert Transform.from_pose(joint.origin) == Transform.from_pose(source.origin)
    assert model.frames.keys() == expected.frames.keys()
    for name, frame in model.frames.items():
        assert frame.attached_to == expected.frames[name].attached_to
        assert Transform.from_pose(frame.pose) == Transform.from_pose(
            expected.frames[name].pose
        )

    roots = sorted(expected.graph().roots())
    assert sorted(model.graph().roots()) == roots
    (instance,) = model.instances.values()
    assert instance.root_body == roots[0]
    assert instance.members is not None
    assert set(instance.members.bodies.values()) == model.bodies.keys()
    assert set(instance.members.joints.values()) == model.joints.keys()
    assert set(instance.members.frames.values()) == model.frames.keys()
    model.validate()
    if len(roots) == 1:
        actual_fk = forward_kinematics(model, mode="zero")
        expected_fk = forward_kinematics(expected, mode="zero")
        for name in model.frames:
            actual = actual_fk.relative(name, roots[0])
            reference = expected_fk.relative(name, roots[0])
            assert actual.translation == pytest.approx(reference.translation, abs=1e-10)
            for actual_row, reference_row in zip(
                actual.rotation, reference.rotation, strict=True
            ):
                assert actual_row == pytest.approx(reference_row, abs=1e-10)
    else:
        assert any(
            w.pointer == "/robot" and "placements" in w.message for w in warnings
        )


def test_geometry_joint_defaults_and_continuous(tmp_path: Path) -> None:
    source = tmp_path / "subset.urdf"
    source.write_text(
        """<robot name="robot">
          <link name="robot/base">
            <inertial><mass value="5.5"/></inertial>
            <visual><geometry><mesh filename="package://parts/base.stl" scale="1 2 3"/></geometry></visual>
            <collision><geometry><box size="2 3 4"/></geometry></collision>
          </link>
          <link name="robot/slider">
            <visual><geometry><sphere radius="0.5"/></geometry></visual>
            <collision><geometry><cylinder radius="0.2" length="1"/></geometry></collision>
          </link>
          <link name="robot/wheel"/>
          <joint name="slide" type="prismatic">
            <parent link="robot/base"/><child link="robot/slider"/>
            <origin xyz="1 0 2"/>
            <limit lower="-0.5" upper="0.75"/>
          </joint>
          <joint name="spin" type="continuous">
            <parent link="robot/slider"/><child link="robot/wheel"/>
            <origin rpy="0 0.25 0"/><axis xyz="0 0 1"/>
            <limit lower="0" upper="1" effort="10" velocity="2"/>
          </joint>
        </robot>""",
        encoding="utf-8",
    )
    model, warnings = read_urdf(str(source))
    base, slider = model.bodies["robot/base"], model.bodies["robot/slider"]
    assert base.mass == 5.5
    assert base.visual == Geometry(
        "mesh", uri="package://parts/base.stl", scale=(1, 2, 3)
    )
    assert base.collision == Geometry("box", size=(2, 3, 4))
    assert slider.visual == Geometry("sphere", radius=0.5)
    assert slider.collision == Geometry("cylinder", radius=0.2, length=1)
    slide, spin = model.joints["slide"], model.joints["spin"]
    assert slide.type == "prismatic"
    assert slide.axis == (1, 0, 0)
    assert slide.limits == JointLimits(-0.5, 0.75)
    assert slide.origin == Pose(xyz=(1, 0, 2))
    assert spin.type == "revolute"
    assert spin.axis == (0, 0, 1)
    assert spin.origin == Pose(rpy=(0, 0.25, 0))
    assert spin.limits is None
    assert [w.pointer for w in warnings] == ["/robot/joint[2]/limit"]


def test_unsupported_elements_and_attributes_are_reported(tmp_path: Path) -> None:
    source = tmp_path / "extensions.urdf"
    source.write_text(
        """<robot name="extensions">
          <link name="base">
            <inertial><mass value="1"/><inertia ixx="1"/><origin xyz="0 0 1"/></inertial>
            <visual><origin xyz="0 0 1"/><geometry><mesh filename="base.stl"/></geometry></visual>
            <visual><geometry><sphere radius="1"/></geometry></visual>
          </link>
          <link name="arm"/><link name="float"/><link name="plane"/>
          <transmission name="drive"/><gazebo reference="arm"/>
          <joint name="hinge" type="revolute">
            <parent link="base"/><child link="arm"/>
            <limit effort="1" velocity="2"/>
            <mimic joint="other"/><safety_controller/><calibration/><dynamics/>
          </joint>
          <joint name="float" type="floating"><parent link="arm"/><child link="float"/></joint>
          <joint name="plane" type="planar"><parent link="arm"/><child link="plane"/></joint>
        </robot>""",
        encoding="utf-8",
    )
    model, warnings = read_urdf(source)
    assert set(model.bodies) == {"base", "arm", "float", "plane"}
    assert model.bodies["base"].visual == Geometry("mesh", uri="base.stl")
    assert set(model.joints) == {"hinge"}
    assert all(w.code == "KF104" and w.severity == "warning" for w in warnings)
    assert [w.pointer for w in warnings] == sorted(
        [
            "/robot",
            "/robot/gazebo",
            "/robot/transmission",
            "/robot/link[1]/inertial/inertia",
            "/robot/link[1]/inertial/origin",
            "/robot/link[1]/visual[1]/origin",
            "/robot/link[1]/visual[2]",
            "/robot/joint[1]/limit/@effort",
            "/robot/joint[1]/limit/@velocity",
            "/robot/joint[1]/mimic",
            "/robot/joint[1]/safety_controller",
            "/robot/joint[1]/calibration",
            "/robot/joint[1]/dynamics",
            "/robot/joint[2]",
            "/robot/joint[3]",
        ]
    )
    assert "floating" in next(
        w.message for w in warnings if w.pointer == "/robot/joint[2]"
    )
    assert "planar" in next(
        w.message for w in warnings if w.pointer == "/robot/joint[3]"
    )


@pytest.mark.parametrize(
    "xml,code,message",
    [
        ('<robot name="malformed"><link></robot>', "KF101", "XML"),
        (
            '<!DOCTYPE robot SYSTEM "file:///not-read"><robot name="r"/>',
            "KF101",
            "DTDForbidden",
        ),
        (
            '<robot xmlns:xacro="http://www.ros.org/wiki/xacro"><xacro:macro/></robot>',
            "KF103",
            "pre-expanded",
        ),
        ('<robot name="${name}"/>', "KF103", "pre-expanded"),
        (
            '<robot name="bad"><link name="a"/><link name="a"/></robot>',
            "KF103",
            "Duplicate link",
        ),
        (
            '<robot name="bad"><link name="a"><visual><geometry>'
            '<box size="1 2"/></geometry></visual></link></robot>',
            "KF103",
            "three numbers",
        ),
        (
            '<robot name="bad"><link name="a"><inertial><mass value="nan"/></inertial></link></robot>',
            "KF103",
            "finite",
        ),
        (
            '<robot name="bad"><link name="a"/><joint name="j" type="fixed">'
            '<parent link="a"/><child link="missing"/></joint></robot>',
            "KF103",
            "unknown child",
        ),
        ("<sdf/>", "KF103", "robot"),
    ],
)
def test_invalid_input(tmp_path: Path, xml: str, code: str, message: str) -> None:
    source = tmp_path / "bad.urdf"
    source.write_text(xml, encoding="utf-8")
    with pytest.raises(SchemaValidationError, match=message) as caught:
        read_urdf(source)
    assert caught.value.diagnostics[0].code == code
    assert source.read_text(encoding="utf-8") == xml


def test_entity_expansion_is_rejected(tmp_path: Path) -> None:
    declarations = ['<!ENTITY lol0 "lol">']
    for level in range(1, 10):
        replacement = f"&lol{level - 1};" * 10
        declarations.append(f'<!ENTITY lol{level} "' + replacement + '">')
    xml = "<!DOCTYPE robot [" + "".join(declarations) + ']><robot name="&lol9;"/>'
    source = tmp_path / "entities.urdf"
    source.write_text(xml, encoding="utf-8")
    with pytest.raises(SchemaValidationError, match="DTDForbidden") as caught:
        read_urdf(source)
    assert caught.value.diagnostics[0].code == "KF101"
    assert source.read_text(encoding="utf-8") == xml


def test_input_size_bound(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("kinforge.importers.urdf._MAX_BYTES", 10)
    source = tmp_path / "large.urdf"
    source.write_bytes(b'<robot name="r"><link name="base"/></robot>')
    with pytest.raises(SchemaValidationError, match="10-byte input limit") as caught:
        read_urdf(source)
    assert caught.value.diagnostics[0].code == "KF101"
