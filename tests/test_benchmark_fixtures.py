"""Verify native SDFormat 1.8 and Xacro workcell fixtures against reference poses."""

from __future__ import annotations

from collections.abc import Mapping
from math import cos, hypot, pi, sin
from pathlib import Path
from xml.etree.ElementTree import Element  # nosec B405

import pytest
from defusedxml.ElementTree import fromstring, parse

from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.compiler.kinematics import StateMode, forward_kinematics
from kinforge.model.pose import Pose, Transform, Vec3
from kinforge.parser.loader import load_document

ROOT = Path(__file__).parents[1]
KINFORGE_DUAL_ARM = ROOT / "examples/dual_arm.json"
NATIVE_SDF = ROOT / "benchmarks/workcell/native/dual_arm.sdf"
XACRO_FILE = ROOT / "benchmarks/workcell/xacro/dual_arm.urdf.xacro"
XACRO_NS = "http://www.ros.org/wiki/xacro"

TOL = 1e-9
DEFAULT_JOINTS: dict[str, float] = {
    "left/shoulder": pi / 2,
    "right/shoulder": -pi / 2,
}


def _parse_pose_numbers(text: str | None) -> Transform:
    if text is None or not text.strip():
        return Transform()
    vals = tuple(float(part) for part in text.split())
    if len(vals) != 6:
        raise ValueError(f"Expected 6 pose numbers, got {len(vals)}")
    xyz: Vec3 = (vals[0], vals[1], vals[2])
    rpy: Vec3 = (vals[3], vals[4], vals[5])
    return Transform.from_pose(Pose(xyz=xyz, rpy=rpy))


def _parse_sdf_pose(parent: Element, default_ref: str) -> tuple[Transform, str]:
    pose_el = parent.find("pose")
    if pose_el is None:
        return Transform(), default_ref
    if pose_el.get("degrees", "false").lower() == "true":
        raise ValueError("Degree poses are not supported in this fixture check")
    ref = pose_el.get("relative_to") or default_ref
    return _parse_pose_numbers(pose_el.text), ref


def _resolve_graph(
    entries: Mapping[str, tuple[Transform, str]], anchor: str
) -> dict[str, Transform]:
    resolved: dict[str, Transform] = {anchor: Transform()}
    visiting: set[str] = set()

    def visit(name: str) -> Transform:
        if name in resolved:
            return resolved[name]
        if name in visiting or name not in entries:
            raise ValueError(f"Unresolvable or cyclic relative_to frame {name!r}")
        visiting.add(name)
        local, ref = entries[name]
        resolved[name] = visit(ref).compose(local)
        visiting.remove(name)
        return resolved[name]

    for key in entries:
        visit(key)
    return resolved


def _axis_motion(joint_type: str, axis: Vec3, position: float) -> Transform:
    if joint_type == "fixed":
        return Transform()
    norm = hypot(*axis)
    x, y, z = axis[0] / norm, axis[1] / norm, axis[2] / norm
    if joint_type == "prismatic":
        return Transform(translation=(x * position, y * position, z * position))
    c, s = cos(position), sin(position)
    t = 1.0 - c
    return Transform(
        rotation=(
            (c + x * x * t, x * y * t - z * s, x * z * t + y * s),
            (y * x * t + z * s, c + y * y * t, y * z * t - x * s),
            (z * x * t - y * s, z * y * t + x * s, c + z * z * t),
        )
    )


def _model_zero_frames(model_el: Element) -> dict[str, Transform]:
    entries: dict[str, tuple[Transform, str]] = {}
    for link_el in model_el.findall("link"):
        name = link_el.attrib["name"]
        entries[name] = _parse_sdf_pose(link_el, "__model__")
    for joint_el in model_el.findall("joint"):
        name = joint_el.attrib["name"]
        child = (joint_el.findtext("child") or "").strip()
        entries[name] = _parse_sdf_pose(joint_el, child)
    for frame_el in model_el.findall("frame"):
        name = frame_el.attrib["name"]
        attached = frame_el.get("attached_to") or "__model__"
        entries[name] = _parse_sdf_pose(frame_el, attached)
    return _resolve_graph(entries, "__model__")


def _joint_axis_in_joint(
    joint_el: Element, joint_name: str, zero: Mapping[str, Transform]
) -> Vec3:
    xyz_el = joint_el.find("axis/xyz")
    if xyz_el is None or not xyz_el.text:
        return (0.0, 0.0, 1.0)
    parts = tuple(float(v) for v in xyz_el.text.split())
    raw: Vec3 = (parts[0], parts[1], parts[2])
    expressed_in = xyz_el.get("expressed_in")
    if not expressed_in:
        return raw
    to_joint = zero[joint_name].inverse().compose(zero[expressed_in])
    return to_joint.apply_direction(raw)


def _articulate_sdf_model(
    model_el: Element,
    world_from_model: Transform,
    joint_angles: Mapping[str, float],
) -> dict[str, Transform]:
    model_name = model_el.attrib["name"]
    zero = _model_zero_frames(model_el)
    links = [el.attrib["name"] for el in model_el.findall("link")]
    joints = model_el.findall("joint")
    child_set = {(j.findtext("child") or "").strip() for j in joints}

    world_local: dict[str, Transform] = {"__model__": world_from_model}
    pending = [name for name in links if name not in child_set]
    for root_link in pending:
        world_local[root_link] = world_from_model.compose(zero[root_link])

    by_parent: dict[str, list[Element]] = {}
    for joint_el in joints:
        parent = (joint_el.findtext("parent") or "").strip()
        by_parent.setdefault(parent, []).append(joint_el)

    queue = list(pending)
    while queue:
        parent = queue.pop()
        for joint_el in by_parent.get(parent, []):
            jname = joint_el.attrib["name"]
            child = (joint_el.findtext("child") or "").strip()
            jtype = joint_el.attrib["type"]
            parent_to_joint = zero[parent].inverse().compose(zero[jname])
            child_to_joint = zero[child].inverse().compose(zero[jname])
            axis = _joint_axis_in_joint(joint_el, jname, zero)
            angle = joint_angles.get(f"{model_name}/{jname}", 0.0)
            motion = _axis_motion(jtype, axis, angle)
            world_local[child] = (
                world_local[parent]
                .compose(parent_to_joint)
                .compose(motion)
                .compose(child_to_joint.inverse())
            )
            queue.append(child)

    attachments = {
        el.attrib["name"]: el.get("attached_to") or "__model__"
        for el in model_el.findall("frame")
    }
    for fname in attachments:
        owner = attachments[fname]
        while owner in attachments:
            owner = attachments[owner]
        owner_to_frame = zero[owner].inverse().compose(zero[fname])
        world_local[fname] = world_local[owner].compose(owner_to_frame)

    return {
        f"{model_name}/{name}": pose
        for name, pose in world_local.items()
        if name != "__model__"
    }


def resolve_sdf18_world(
    root: Element, joint_angles: Mapping[str, float] | None = None
) -> dict[str, Transform]:
    """Compose world poses for all model links and frames under SDF 1.8 rules."""
    assert root.tag == "sdf"
    assert root.get("version") == "1.8"
    world_el = root.find("world")
    assert world_el is not None

    models = world_el.findall("model")
    model_entries = {m.attrib["name"]: _parse_sdf_pose(m, "__world__") for m in models}
    world_models = _resolve_graph(model_entries, "__world__")

    angles = joint_angles or {}
    poses: dict[str, Transform] = {}
    for model_el in models:
        mname = model_el.attrib["name"]
        poses.update(_articulate_sdf_model(model_el, world_models[mname], angles))
    return poses


def _relative(
    world: Mapping[str, Transform], target: str, reference: str | None = None
) -> Transform:
    if reference is None:
        return world[target]
    return world[reference].inverse().compose(world[target])


def _assert_reference_table(
    world: Mapping[str, Transform], *, mode: StateMode, right_x: float = 2.0
) -> None:
    left_marker = _relative(world, "left/marker")
    assert left_marker.translation == pytest.approx((0.4, 0.0, 0.0), abs=TOL)
    assert left_marker.to_rpy()[2] == pytest.approx(0.0, abs=TOL)

    right_base = _relative(world, "right/base")
    assert right_base.translation == pytest.approx((right_x, 0.0, 0.0), abs=TOL)
    assert right_base.to_rpy()[2] == pytest.approx(pi / 2, abs=TOL)

    right_marker = _relative(world, "right/marker")
    assert right_marker.translation == pytest.approx((right_x, 0.4, 0.0), abs=TOL)
    assert right_marker.to_rpy()[2] == pytest.approx(pi / 2, abs=TOL)

    in_right_base = _relative(world, "right/marker", "right/base")
    assert in_right_base.translation == pytest.approx((0.4, 0.0, 0.0), abs=TOL)
    assert in_right_base.to_rpy()[2] == pytest.approx(0.0, abs=TOL)

    in_left_marker = _relative(world, "right/marker", "left/marker")
    assert in_left_marker.translation == pytest.approx(
        (right_x - 0.4, 0.4, 0.0), abs=TOL
    )
    assert in_left_marker.to_rpy()[2] == pytest.approx(pi / 2, abs=TOL)

    left_tool = _relative(world, "left/tool0")
    assert left_tool.translation == pytest.approx((0.0, 0.0, 0.25), abs=TOL)
    left_facing = (0.0, 1.0, 0.0) if mode == "default" else (1.0, 0.0, 0.0)
    assert left_tool.apply_direction((1.0, 0.0, 0.0)) == pytest.approx(
        left_facing, abs=TOL
    )

    right_tool = _relative(world, "right/tool0")
    assert right_tool.translation == pytest.approx((right_x, 0.0, 0.25), abs=TOL)
    right_facing = (1.0, 0.0, 0.0) if mode == "default" else (0.0, 1.0, 0.0)
    assert right_tool.apply_direction((1.0, 0.0, 0.0)) == pytest.approx(
        right_facing, abs=TOL
    )


def test_native_sdf_uses_handwritten_sdf18_constructs() -> None:
    root = parse(NATIVE_SDF).getroot()
    assert root.get("version") == "1.8"
    models = root.findall("world/model")
    assert [m.get("name") for m in models] == ["left", "right"]
    for model_el in models:
        assert [el.get("name") for el in model_el.findall("link")] == [
            "base",
            "arm_link",
        ]
        assert [el.get("name") for el in model_el.findall("frame")] == [
            "tool0",
            "marker",
        ]
        arm_pose = model_el.findtext("link[@name='arm_link']/pose")
        joint_pose = model_el.findtext("joint[@name='shoulder']/pose")
        assert arm_pose == "0 0 0.05 0 0 0"
        assert joint_pose == "0 0 0 0 0 0"


@pytest.mark.parametrize("mode", ["zero", "default"])
def test_native_sdf_matches_reference_table_and_kinforge(mode: StateMode) -> None:
    root = parse(NATIVE_SDF).getroot()
    angles = DEFAULT_JOINTS if mode == "default" else {}
    sdf_world = resolve_sdf18_world(root, angles)
    _assert_reference_table(sdf_world, mode=mode, right_x=2.0)

    compiled = compile_v1(load_document(KINFORGE_DUAL_ARM))
    kf_state = forward_kinematics(compiled, mode=mode)
    for key, kf_pose in kf_state.world.items():
        assert sdf_world[key].translation == pytest.approx(kf_pose.translation, abs=TOL)
        for sdf_row, kf_row in zip(
            sdf_world[key].rotation, kf_pose.rotation, strict=True
        ):
            assert sdf_row == pytest.approx(kf_row, abs=TOL)


@pytest.mark.parametrize("mode", ["zero", "default"])
def test_native_sdf_moved_right_base_matches_reference_table(mode: StateMode) -> None:
    root = parse(NATIVE_SDF).getroot()
    right_pose = root.find("world/model[@name='right']/pose")
    assert right_pose is not None
    right_pose.text = "2.25 0 0 0 0 1.5707963267948966"
    angles = DEFAULT_JOINTS if mode == "default" else {}
    sdf_world = resolve_sdf18_world(root, angles)
    _assert_reference_table(sdf_world, mode=mode, right_x=2.25)


def test_xacro_file_declares_single_arm_macro_called_twice() -> None:
    root = parse(XACRO_FILE).getroot()
    macros = root.findall(f"{{{XACRO_NS}}}macro")
    assert len(macros) == 1
    assert macros[0].get("name") == "arm"
    calls = root.findall(f"{{{XACRO_NS}}}arm")
    assert [c.get("prefix") for c in calls] == ["left", "right"]


def _resolve_urdf_world(
    robot_el: Element, joint_angles: Mapping[str, float]
) -> dict[str, Transform]:
    world: dict[str, Transform] = {"world": Transform()}
    by_parent: dict[str, list[Element]] = {}
    for joint_el in robot_el.findall("joint"):
        parent_el = joint_el.find("parent")
        assert parent_el is not None
        by_parent.setdefault(parent_el.attrib["link"], []).append(joint_el)

    pending = ["world"]
    while pending:
        parent = pending.pop()
        for joint_el in by_parent.get(parent, []):
            jname = joint_el.attrib["name"]
            jtype = joint_el.attrib["type"]
            child_el = joint_el.find("child")
            assert child_el is not None
            child = child_el.attrib["link"]
            origin_el = joint_el.find("origin")
            xyz_vals = (
                tuple(float(v) for v in origin_el.get("xyz", "0 0 0").split())
                if origin_el is not None
                else (0.0, 0.0, 0.0)
            )
            rpy_vals = (
                tuple(float(v) for v in origin_el.get("rpy", "0 0 0").split())
                if origin_el is not None
                else (0.0, 0.0, 0.0)
            )
            origin = Transform.from_pose(
                Pose(
                    xyz=(xyz_vals[0], xyz_vals[1], xyz_vals[2]),
                    rpy=(rpy_vals[0], rpy_vals[1], rpy_vals[2]),
                )
            )
            axis_el = joint_el.find("axis")
            axis_parts = (
                tuple(float(v) for v in axis_el.get("xyz", "0 0 1").split())
                if axis_el is not None
                else (0.0, 0.0, 1.0)
            )
            motion = _axis_motion(
                jtype,
                (axis_parts[0], axis_parts[1], axis_parts[2]),
                joint_angles.get(jname, 0.0),
            )
            world[child] = world[parent].compose(origin).compose(motion)
            pending.append(child)
    return world


@pytest.mark.parametrize("mode", ["zero", "default"])
def test_xacro_expansion_matches_reference_table(mode: StateMode) -> None:
    xacro = pytest.importorskip("xacro", reason="xacro package is not installed")
    doc = xacro.process_file(str(XACRO_FILE))
    robot_el = fromstring(doc.toxml())
    angles = DEFAULT_JOINTS if mode == "default" else {}
    urdf_world = _resolve_urdf_world(robot_el, angles)
    _assert_reference_table(urdf_world, mode=mode, right_x=2.0)
