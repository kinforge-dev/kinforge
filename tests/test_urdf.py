"""Tests for URDF exporter."""

from pathlib import Path

import pytest
from defusedxml.ElementTree import fromstring

from kinforge.cli import main
from kinforge.compiler.compiled import CompiledInstance, CompiledModel
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.errors import ExportError
from kinforge.exporters.urdf import export_urdf, render_urdf, select_robot
from kinforge.model.body import Body, Geometry
from kinforge.model.frame import Frame, Pose
from kinforge.model.inertia import Inertial
from kinforge.model.joint import Joint, JointLimits
from kinforge.model.pose import Transform
from kinforge.parser.loader import load_document


class TestExportURDF:
    """Tests for URDF export functionality."""

    def test_simple_robot(self, tmp_path):
        """Test export of simple robot."""
        out_path = tmp_path / "robot.urdf"
        body = Body(name="base", inertial=Inertial(1.0, 0.1, 0.1, 0.1))
        instance = CompiledInstance(name="robot", namespace=None, root_body="base")
        model = CompiledModel(
            bodies={"base": body},
            joints={},
            frames={},
            instances={"robot": instance},
        )
        export_urdf(model, str(out_path), robot_name="test_robot")
        assert out_path.exists()
        content = out_path.read_text()
        assert '<robot name="test_robot">' in content
        assert '<link name="base">' in content

    def test_robot_with_joint(self, tmp_path):
        """Test export with joint."""
        out_path = tmp_path / "robot.urdf"
        bodies = {
            "base": Body(name="base", mass=1.0),
            "link1": Body(name="link1", mass=1.0),
        }
        joint = Joint(
            name="j1",
            type="revolute",
            parent="base",
            child="link1",
            axis=(0.0, 0.0, 1.0),
        )
        instance = CompiledInstance(name="robot", namespace=None, root_body="base")
        model = CompiledModel(
            bodies=bodies,
            joints={"j1": joint},
            frames={},
            instances={"robot": instance},
        )
        export_urdf(model, str(out_path))
        content = out_path.read_text()
        assert '<joint name="j1" type="revolute">' in content
        assert '<parent link="base" />' in content
        assert '<child link="link1" />' in content

    def test_joint_with_origin(self, tmp_path):
        """Test joint with origin pose."""
        out_path = tmp_path / "robot.urdf"
        bodies = {
            "base": Body(name="base", mass=1.0),
            "link1": Body(name="link1", mass=1.0),
        }
        joint = Joint(
            name="j1",
            type="revolute",
            parent="base",
            child="link1",
            axis=(0.0, 0.0, 1.0),
            origin=Pose(xyz=(1.0, 2.0, 3.0), rpy=(0.0, 0.0, 1.57)),
        )
        instance = CompiledInstance(name="robot", namespace=None, root_body="base")
        model = CompiledModel(
            bodies=bodies,
            joints={"j1": joint},
            frames={},
            instances={"robot": instance},
        )
        export_urdf(model, str(out_path))
        content = out_path.read_text()
        assert 'xyz="1.0 2.0 3.0"' in content
        assert 'rpy="0.0 0.0 1.57"' in content

    def test_joint_with_limits(self, tmp_path):
        """Test joint with limits."""
        out_path = tmp_path / "robot.urdf"
        bodies = {
            "base": Body(name="base", mass=1.0),
            "link1": Body(name="link1", mass=1.0),
        }
        limits = JointLimits(lower=-1.57, upper=1.57)
        joint = Joint(
            name="j1",
            type="revolute",
            parent="base",
            child="link1",
            axis=(0.0, 0.0, 1.0),
            limits=limits,
        )
        instance = CompiledInstance(name="robot", namespace=None, root_body="base")
        model = CompiledModel(
            bodies=bodies,
            joints={"j1": joint},
            frames={},
            instances={"robot": instance},
        )
        export_urdf(model, str(out_path))
        content = out_path.read_text()
        assert '<limit lower="-1.57" upper="1.57"' in content
        assert 'effort="1.0"' in content
        assert 'velocity="1.0"' in content

    def test_joint_with_partial_limits(self, tmp_path):
        """Test joint with only lower or upper limit."""
        out_path = tmp_path / "robot.urdf"
        bodies = {
            "base": Body(name="base", mass=1.0),
            "link1": Body(name="link1", mass=1.0),
        }
        limits = JointLimits(lower=-1.57)
        joint = Joint(
            name="j1",
            type="revolute",
            parent="base",
            child="link1",
            axis=(0.0, 0.0, 1.0),
            limits=limits,
        )
        instance = CompiledInstance(name="robot", namespace=None, root_body="base")
        model = CompiledModel(
            bodies=bodies,
            joints={"j1": joint},
            frames={},
            instances={"robot": instance},
        )
        export_urdf(model, str(out_path))
        content = out_path.read_text()
        assert 'lower="-1.57"' in content

    def test_prismatic_joint_with_limits(self, tmp_path):
        """Test prismatic joint with limits."""
        out_path = tmp_path / "robot.urdf"
        bodies = {
            "base": Body(name="base", mass=1.0),
            "link1": Body(name="link1", mass=1.0),
        }
        limits = JointLimits(lower=0.0, upper=1.0)
        joint = Joint(
            name="j1",
            type="prismatic",
            parent="base",
            child="link1",
            axis=(1.0, 0.0, 0.0),
            limits=limits,
        )
        instance = CompiledInstance(name="robot", namespace=None, root_body="base")
        model = CompiledModel(
            bodies=bodies,
            joints={"j1": joint},
            frames={},
            instances={"robot": instance},
        )
        export_urdf(model, str(out_path))
        content = out_path.read_text()
        assert '<joint name="j1" type="prismatic">' in content
        assert "<limit" in content

    def test_fixed_joint_no_limits(self, tmp_path):
        """Test that fixed joints don't get limits."""
        out_path = tmp_path / "robot.urdf"
        bodies = {
            "base": Body(name="base", mass=1.0),
            "link1": Body(name="link1", mass=1.0),
        }
        joint = Joint(
            name="j1",
            type="fixed",
            parent="base",
            child="link1",
        )
        instance = CompiledInstance(name="robot", namespace=None, root_body="base")
        model = CompiledModel(
            bodies=bodies,
            joints={"j1": joint},
            frames={},
            instances={"robot": instance},
        )
        export_urdf(model, str(out_path))
        content = out_path.read_text()
        assert '<joint name="j1" type="fixed">' in content
        # Fixed joints shouldn't have limits
        assert "<limit" not in content

    def test_frame_export(self, tmp_path):
        """Test that frames are exported."""
        out_path = tmp_path / "robot.urdf"
        body = Body(name="base", mass=1.0)
        frame_pose = Pose(xyz=(0.1, 0.0, 0.0))
        frame = Frame(name="tool0", attached_to="base", pose=frame_pose)
        instance = CompiledInstance(name="robot", namespace=None, root_body="base")
        model = CompiledModel(
            bodies={"base": body},
            joints={},
            frames={"tool0": frame},
            instances={"robot": instance},
        )
        export_urdf(model, str(out_path))
        content = out_path.read_text()
        assert '<link name="tool0" />' in content or '<link name="tool0">' in content
        assert '<joint name="tool0__fixed" type="fixed">' in content
        assert '<parent link="base" />' in content
        assert '<child link="tool0" />' in content

    def test_geometry_types(self, tmp_path):
        """Test all geometry types."""
        out_path = tmp_path / "robot.urdf"

        bodies = {
            "box_body": Body(
                name="box_body",
                mass=1.0,
                visual=Geometry(type="box", size=(1.0, 2.0, 3.0)),
            ),
            "sphere_body": Body(
                name="sphere_body", mass=1.0, visual=Geometry(type="sphere", radius=0.5)
            ),
            "cylinder_body": Body(
                name="cylinder_body",
                mass=1.0,
                visual=Geometry(type="cylinder", radius=0.3, length=1.5),
            ),
            "mesh_body": Body(
                name="mesh_body",
                mass=1.0,
                visual=Geometry(type="mesh", uri="file://model.stl"),
            ),
        }
        instance = CompiledInstance(name="robot", namespace=None, root_body="box_body")
        model = CompiledModel(
            bodies=bodies, joints={}, frames={}, instances={"robot": instance}
        )
        export_urdf(model, str(out_path))
        content = out_path.read_text()
        assert "<box size=" in content
        assert (
            '<sphere radius="0.5" />' in content or '<sphere radius="0.5"/>' in content
        )
        assert (
            '<cylinder radius="0.3" length="1.5" />' in content
            or '<cylinder radius="0.3" length="1.5"/>' in content
        )
        assert (
            '<mesh filename="file://model.stl" />' in content
            or '<mesh filename="file://model.stl"/>' in content
        )

    def test_mesh_with_scale(self, tmp_path):
        """Test mesh geometry with scale."""
        out_path = tmp_path / "robot.urdf"
        body = Body(
            name="base",
            mass=1.0,
            visual=Geometry(type="mesh", uri="file://model.stl", scale=(2.0, 2.0, 2.0)),
        )
        instance = CompiledInstance(name="robot", namespace=None, root_body="base")
        model = CompiledModel(
            bodies={"base": body},
            joints={},
            frames={},
            instances={"robot": instance},
        )
        export_urdf(model, str(out_path))
        content = out_path.read_text()
        assert 'scale="2.0 2.0 2.0"' in content

    def test_collision_geometry(self, tmp_path):
        """Test collision geometry."""
        out_path = tmp_path / "robot.urdf"
        body = Body(
            name="base",
            mass=1.0,
            visual=Geometry(type="box", size=(1.0, 1.0, 1.0)),
            collision=Geometry(type="sphere", radius=0.5),
        )
        instance = CompiledInstance(name="robot", namespace=None, root_body="base")
        model = CompiledModel(
            bodies={"base": body},
            joints={},
            frames={},
            instances={"robot": instance},
        )
        export_urdf(model, str(out_path))
        content = out_path.read_text()
        assert "<visual>" in content
        assert "<collision>" in content
        assert "<box" in content
        assert "<sphere" in content

    def test_body_without_mass(self, tmp_path):
        """Test body without mass."""
        out_path = tmp_path / "robot.urdf"
        body = Body(name="base", mass=None)
        instance = CompiledInstance(name="robot", namespace=None, root_body="base")
        model = CompiledModel(
            bodies={"base": body},
            joints={},
            frames={},
            instances={"robot": instance},
        )
        export_urdf(model, str(out_path))
        content = out_path.read_text()
        assert '<link name="base"' in content
        # Should not have inertial if no mass
        assert "<inertial>" not in content

    def test_mesh_without_uri_raises_error(self, tmp_path):
        """Test that mesh without URI raises error."""
        out_path = tmp_path / "robot.urdf"
        body = Body(name="base", mass=1.0, visual=Geometry(type="mesh"))
        instance = CompiledInstance(name="robot", namespace=None, root_body="base")
        model = CompiledModel(
            bodies={"base": body},
            joints={},
            frames={},
            instances={"robot": instance},
        )
        with pytest.raises(ValueError, match="Mesh geometry requires uri"):
            export_urdf(model, str(out_path))

    def test_unsupported_geometry_raises_error(self, tmp_path):
        """Test that unsupported geometry type raises error."""
        out_path = tmp_path / "robot.urdf"
        # Create a geometry with invalid type by directly constructing it
        geom = Geometry(type="invalid")  # type: ignore[assignment]
        body = Body(name="base", mass=1.0, visual=geom)
        instance = CompiledInstance(name="robot", namespace=None, root_body="base")
        model = CompiledModel(
            bodies={"base": body},
            joints={},
            frames={},
            instances={"robot": instance},
        )
        with pytest.raises(ValueError, match="Unsupported geometry type"):
            export_urdf(model, str(out_path))


# --- robot selection and conversion losses (#36) -------------------------------


REPO = Path(__file__).resolve().parents[1]
TWO_ARMS = REPO / "tests/fixtures/two_arms.json"
DUAL_ARM = REPO / "examples/dual_arm.json"


def two_arms():
    return compile_v0(load_document(TWO_ARMS))


def roots(urdf_bytes):
    robot = fromstring(urdf_bytes)
    children = {j.find("child").get("link") for j in robot.findall("joint")}
    return [
        link.get("name")
        for link in robot.findall("link")
        if link.get("name") not in children
    ]


def test_several_instances_without_selection_is_diagnosed_and_writes_nothing(
    tmp_path, capsys
):
    out = tmp_path / "arms.urdf"
    assert main(["build", str(TWO_ARMS), "--out", str(out)]) == 1
    assert list(tmp_path.iterdir()) == []
    err = capsys.readouterr().err
    assert "KF402" in err and "arm1, arm2" in err and "--instance" in err
    with pytest.raises(ExportError) as raised:
        render_urdf(two_arms())
    assert raised.value.diagnostics[0].code == "KF402"


def test_instance_selection_is_one_connected_tree(tmp_path):
    out = tmp_path / "arm.urdf"
    assert main(["build", str(TWO_ARMS), "--out", str(out), "--instance", "arm2"]) == 0
    robot = fromstring(out.read_bytes())
    assert roots(out.read_bytes()) == ["arm2/arm_base"]
    assert [link.get("name") for link in robot.findall("link")] == [
        "arm2/arm_base",
        "arm2/arm_link",
        "arm2/tool0",
    ]
    assert len(robot.findall("joint")) == 2
    assert sorted(p.name for p in tmp_path.iterdir()) == ["arm.urdf"]


def test_selected_tool_transform_matches_forward_kinematics():
    model = two_arms()
    robot = fromstring(render_urdf(model, instance="arm2"))
    joints = {j.find("child").get("link"): j for j in robot.findall("joint")}
    path = Transform()
    link = "arm2/tool0"
    chain = []
    while link in joints:
        chain.append(joints[link])
        link = joints[link].find("parent").get("link")
    for joint in reversed(chain):
        origin = joint.find("origin")
        xyz = tuple(float(v) for v in origin.get("xyz").split())
        rpy = tuple(float(v) for v in origin.get("rpy").split())
        path = path.compose(Transform.from_pose(Pose(xyz, rpy)))
    want = forward_kinematics(model, mode="zero").relative(
        "arm2/tool0", "arm2/arm_base"
    )
    assert path.translation == pytest.approx(want.translation, abs=1e-9)


def test_unknown_instance_lists_choices():
    with pytest.raises(ExportError) as raised:
        select_robot(two_arms(), "nope")
    assert raised.value.diagnostics[0].code == "KF412"
    assert "arm1, arm2" in raised.value.diagnostics[0].remedy


def test_single_instance_needs_no_selection():
    model = compile_v0(load_document(REPO / "examples/simple_arm.json"))
    assert select_robot(model).instance == "arm1"


def test_selection_drops_resolved_findings_but_keeps_own_pose(tmp_path, caplog):
    out = tmp_path / "right.urdf"
    args = ["build", str(DUAL_ARM), "--out", str(out), "--instance", "right"]
    with caplog.at_level("WARNING", logger="kinforge.exporters.capabilities"):
        assert main(args) == 0
    text = caplog.text
    assert "KF403" in text and "'right'" in text  # placement is a stated loss
    assert "instances/left_arm/pose" not in text  # another placement is not
    assert "KF402" not in text and "KF404" not in text
    assert "KF409" in text  # effort and velocity placeholders
    assert "2.0 0.0 0.0" not in out.read_text()
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "right.right.joint_states.json",
        "right.urdf",
    ]


def test_instance_option_rejected_for_sdf(tmp_path, capsys):
    out = tmp_path / "cell.sdf"
    assert main(["build", str(DUAL_ARM), "--out", str(out), "--instance", "right"]) == 2
    assert "only to URDF" in capsys.readouterr().err
    assert not out.exists()


def test_implicit_model_still_exports_whole_tree(tmp_path):
    out = tmp_path / "implicit.urdf"
    assert (
        main(["build", str(REPO / "tests/fixtures/implicit.json"), "--out", str(out)])
        == 0
    )
    assert len(roots(out.read_bytes())) == 1


def test_findings_for_unselected_instances_are_not_logged(tmp_path, caplog):
    out = tmp_path / "arm1.urdf"
    with caplog.at_level("WARNING", logger="kinforge.exporters.capabilities"):
        assert (
            main(["build", str(TWO_ARMS), "--out", str(out), "--instance", "arm1"]) == 0
        )
    assert "arm1/" in caplog.text
    assert "arm2/" not in caplog.text


def test_dual_arm_selection_logs_nothing_about_the_other_instance(tmp_path, caplog):
    out = tmp_path / "right.urdf"
    with caplog.at_level("WARNING", logger="kinforge.exporters.capabilities"):
        assert (
            main(["build", str(DUAL_ARM), "--out", str(out), "--instance", "right"])
            == 0
        )
    assert "left_arm" not in caplog.text
    assert "left/" not in caplog.text
    assert "/instances/right/initial_joints" in caplog.text
    assert "/instances/right/pose" in caplog.text
