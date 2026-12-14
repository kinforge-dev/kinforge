"""Compare imported URDF models with source models and check reader diagnostics."""

import hashlib
from dataclasses import replace
from pathlib import Path

import pytest

from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.errors import SchemaValidationError
from kinforge.importers import read_urdf
from kinforge.model.body import Geometry
from kinforge.model.inertia import Inertial, derive_uniform
from kinforge.model.joint import JointLimits
from kinforge.model.pose import Pose, Transform
from kinforge.parser.loader import load_document

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "tests/golden"
# golden stem -> (source document, instance exported as that URDF robot)
SOURCES: dict[str, tuple[str, str | None]] = {
    "implicit": ("tests/fixtures/implicit.json", None),
    "industrial_arm": ("examples/industrial_arm.json", None),
    "simple_arm": ("examples/simple_arm.json", None),
    "two_arms.arm1": ("tests/fixtures/two_arms.json", "arm1"),
    "two_arms.arm2": ("tests/fixtures/two_arms.json", "arm2"),
}


def _only_instance(model: CompiledModel, name: str) -> CompiledModel:
    """The part of a multi-instance model that one URDF file describes."""
    members = model.members_for(name)
    bodies = set(members.bodies.values())
    joints = set(members.joints.values())
    frames = set(members.frames.values())
    return CompiledModel(
        bodies={k: v for k, v in model.bodies.items() if k in bodies},
        joints={k: v for k, v in model.joints.items() if k in joints},
        frames={k: v for k, v in model.frames.items() if k in frames},
        instances={name: model.instances[name]},
        version=model.version,
    )


@pytest.mark.parametrize("golden", sorted(GOLDEN.glob("*.urdf")), ids=lambda p: p.stem)
def test_golden_round_trip(golden: Path) -> None:
    original = golden.read_bytes()
    source, instance_name = SOURCES[golden.stem]
    document = load_document(ROOT / source)
    expected = (
        compile_v0(document) if document.version == "0.1" else compile_v1(document)
    )
    if instance_name is not None:
        expected = _only_instance(expected, instance_name)
    result = read_urdf(golden, allow_partial=True)
    model, warnings = result.model, result.coverage
    assert result.source_sha256 == hashlib.sha256(original).hexdigest()
    assert result.diagnostics == result.coverage

    assert golden.read_bytes() == original

    # A mass without a tensor is exported with a derived uniform-density tensor
    # when the body has one primitive geometry (KF414), and the reader reads that
    # tensor back. Only a body without such geometry loses its mass.
    def expected_body(body):
        if body.inertial is None:
            derived = derive_uniform(body)
            if derived is None:
                return replace(body, mass=None)
            body = replace(body, inertial=derived[0])
        com = body.inertial.com
        zero = (0.0, 0.0, 0.0)
        com = Pose(
            xyz=(com.xyz if com and com.xyz else zero),
            rpy=(com.rpy if com and com.rpy else zero),
        )
        # A URDF file carries numbers, not where they came from.
        read_back = replace(body.inertial, com=com, source="authored")
        return replace(body, inertial=read_back)

    assert model.bodies == {k: expected_body(b) for k, b in expected.bodies.items()}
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
        # URDF needs effort and velocity, so the exporter wrote placeholders (KF409)
        # for the ones the source lacks, and the reader reads them back as given.
        want = source.limits
        if want is not None:
            want = replace(
                want,
                effort=1.0 if want.effort is None else want.effort,
                velocity=1.0 if want.velocity is None else want.velocity,
            )
        assert joint.limits == want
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
    result = read_urdf(str(source), allow_partial=True)
    model, warnings = result.model, result.coverage
    base, slider = model.bodies["robot/base"], model.bodies["robot/slider"]
    assert base.mass == 5.5
    assert base.visual == Geometry(
        "mesh", uri="package://parts/base.stl", scale=(1, 2, 3)
    )
    assert base.collision == Geometry("box", size=(2, 3, 4))
    assert slider.visual == Geometry("sphere", radius=0.5)
    # URDF centres a cylinder; Kinforge's rule would not, so the origin is stored.
    assert slider.collision == Geometry(
        "cylinder", radius=0.2, length=1, origin=Pose(xyz=(0.0, 0.0, 0.0))
    )
    slide, spin = model.joints["slide"], model.joints["spin"]
    assert slide.type == "prismatic"
    assert slide.axis == (1, 0, 0)
    assert slide.limits == JointLimits(-0.5, 0.75)
    assert slide.origin == Pose(xyz=(1, 0, 2))
    assert spin.type == "revolute"
    assert spin.axis == (0, 0, 1)
    assert spin.origin == Pose(rpy=(0, 0.25, 0))
    assert spin.limits is None
    assert [w.pointer for w in warnings] == [
        "/robot/joint[2]/@type",
        "/robot/joint[2]/limit",
        "/robot/link[1]/inertial",
    ]
    assert all(w.code == "KF104" and w.severity == "warning" for w in warnings)
    assert "continuous" in warnings[0].message
    assert "no position limits" in warnings[0].message


def test_unsupported_elements_and_attributes_are_reported(tmp_path: Path) -> None:
    source = tmp_path / "extensions.urdf"
    source.write_text(
        """<robot name="extensions">
          <link name="base">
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
    result = read_urdf(source, allow_partial=True)
    model, warnings = result.model, result.coverage
    assert set(model.bodies) == {"base", "arm", "float", "plane"}
    assert model.bodies["base"].visual == Geometry(
        "mesh", uri="base.stl", origin=Pose(xyz=(0.0, 0.0, 1.0))
    )
    assert set(model.joints) == {"hinge"}
    assert all(w.code == "KF104" and w.severity == "warning" for w in warnings)
    assert [w.pointer for w in warnings] == sorted(
        [
            "/robot",
            "/robot/gazebo",
            "/robot/transmission",
            "/robot/link[1]/visual[2]",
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
        (
            '<robot name="bad"><link name="a::b"/></robot>',
            "KF204",
            "Invalid name",
        ),
        (
            '<robot name="bad"><link name="a"/><link name="b"/>'
            '<joint name=" j" type="fixed"><parent link="a"/><child link="b"/></joint>'
            "</robot>",
            "KF204",
            "Invalid name",
        ),
        ('<robot name="a::b"/>', "KF204", "Invalid name"),
        (
            '<robot name="bad"><link name="a"><inertial><mass value="1_0"/>'
            "</inertial></link></robot>",
            "KF103",
            "Expected a number",
        ),
        (
            '<robot name="bad"><link name="a"><visual><geometry><box size="1_0 2 3"/>'
            "</geometry></visual></link></robot>",
            "KF103",
            "three numbers",
        ),
        (
            '<robot name="bad"><link name="a"><inertial><mass value=" 1"/>'
            "</inertial></link></robot>",
            "KF103",
            "Expected a number",
        ),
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


FULL_INERTIAL = """<robot name="r"><link name="base"><inertial>
  <origin xyz="0.1 0.2 0.3" rpy="0.4 0.5 0.6"/>
  <mass value="5.5"/>
  <inertia ixx="2" ixy="0.1" ixz="-0.2" iyy="3" iyz="0.3" izz="4"/>
</inertial></link></robot>"""


def test_complete_inertial_is_preserved(tmp_path: Path) -> None:
    source = tmp_path / "complete.urdf"
    source.write_text(FULL_INERTIAL, encoding="utf-8")
    result = read_urdf(source)
    body = result.model.bodies["base"]
    assert body.mass == 5.5
    assert body.inertial == Inertial(
        mass=5.5,
        ixx=2,
        iyy=3,
        izz=4,
        ixy=0.1,
        ixz=-0.2,
        iyz=0.3,
        com=Pose(xyz=(0.1, 0.2, 0.3), rpy=(0.4, 0.5, 0.6)),
    )
    assert not result.coverage


def test_invalid_tensor_reports_its_xml_location(tmp_path: Path) -> None:
    source = tmp_path / "invalid.urdf"
    source.write_text(FULL_INERTIAL.replace('izz="4"', 'izz="10"'), encoding="utf-8")
    with pytest.raises(SchemaValidationError, match="triangle inequalities") as caught:
        read_urdf(source)
    (diagnostic,) = caught.value.diagnostics
    assert (diagnostic.code, diagnostic.pointer) == (
        "KF103",
        "/robot/link[1]/inertial/inertia",
    )


def test_mass_without_tensor_is_retained_with_warning(tmp_path: Path) -> None:
    source = tmp_path / "partial.urdf"
    source.write_text(
        '<robot name="r"><link name="base"><inertial><mass value="2"/></inertial></link></robot>',
        encoding="utf-8",
    )
    result = read_urdf(source)
    body = result.model.bodies["base"]
    assert body.mass == 2
    assert body.inertial is None
    (warning,) = result.coverage
    assert (warning.code, warning.severity, warning.pointer) == (
        "KF104",
        "warning",
        "/robot/link[1]/inertial",
    )


TWO_ROOTS = '<robot name="two"><link name="b"/><link name="a"/></robot>'


def test_multiple_roots_raise_unless_partial_is_allowed(tmp_path: Path) -> None:
    source = tmp_path / "two.urdf"
    source.write_text(TWO_ROOTS, encoding="utf-8")
    with pytest.raises(SchemaValidationError) as caught:
        read_urdf(source)
    (issue,) = caught.value.diagnostics
    assert (issue.code, issue.severity, issue.pointer) == ("KF104", "error", "/robot")
    assert "['a', 'b']" in issue.message and "allow_partial" in issue.message

    result = read_urdf(source, allow_partial=True)
    (warning,) = result.coverage
    assert (warning.code, warning.severity) == ("KF104", "warning")
    assert "['a', 'b']" in warning.message
    assert result.model.instances["two"].root_body == "a"


def test_import_is_frozen_and_hashes_the_source(tmp_path: Path) -> None:
    source = tmp_path / "one.urdf"
    data = b'<robot name="one"><link name="a"/></robot>'
    source.write_bytes(data)
    result = read_urdf(source)
    assert result.source_sha256 == hashlib.sha256(data).hexdigest()
    assert result.diagnostics == result.coverage == ()
    with pytest.raises(AttributeError):
        result.source_sha256 = "x"  # type: ignore[misc]


def test_slash_qualified_names_stay_readable(tmp_path: Path) -> None:
    # Kinforge's own URDF export qualifies instance members with "/".
    source = tmp_path / "slash.urdf"
    source.write_text(
        '<robot name="r"><link name="r1/base"/></robot>', encoding="utf-8"
    )
    assert "r1/base" in read_urdf(source).model.bodies


@pytest.mark.parametrize(
    "text,mass", [("1e3", 1000.0), ("-.5e1", -5.0), ("+2.", 2.0), ("3E-2", 0.03)]
)
def test_number_syntax_accepted(tmp_path: Path, text: str, mass: float) -> None:
    source = tmp_path / "num.urdf"
    source.write_text(
        '<robot name="n"><link name="a"><inertial><mass value="'
        + text
        + '"/></inertial></link></robot>',
        encoding="utf-8",
    )
    try:
        body = read_urdf(source).model.bodies["a"]
    except SchemaValidationError as exc:  # a negative mass is the model's call
        assert mass < 0 and "Expected a number" not in str(exc)
    else:
        assert body.mass == mass


def test_geometry_origins_are_read_and_the_rule_is_not_stored(tmp_path: Path) -> None:
    urdf = tmp_path / "cyl.urdf"
    urdf.write_text(
        """<robot name="r">
  <link name="a"><inertial><mass value="1"/>
      <inertia ixx="0.01" ixy="0" ixz="0" iyy="0.01" iyz="0" izz="0.01"/></inertial>
    <visual><origin xyz="0 0 0.2" rpy="0 0 0"/>
      <geometry><cylinder radius="0.1" length="0.4"/></geometry></visual>
    <collision><origin xyz="0 0 0.3"/>
      <geometry><cylinder radius="0.1" length="0.4"/></geometry></collision>
  </link>
</robot>""",
        encoding="utf-8",
    )
    result = read_urdf(urdf, allow_partial=True)
    body = result.model.bodies["a"]
    # The visual origin is the rule, so nothing is stored; the collision origin
    # is not, so it is kept. Neither is a coverage gap.
    assert body.visual.origin is None
    assert body.collision.origin == Pose(xyz=(0.0, 0.0, 0.3), rpy=None)
    assert not [d for d in result.coverage if "origin" in d.pointer]
