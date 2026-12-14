from dataclasses import dataclass
from pathlib import Path
from typing import Optional, cast
from xml.etree.ElementTree import Element, SubElement  # nosec B405

from kinforge.compiler.compiled import CompiledModel
from kinforge.errors import Diagnostic, ExportError
from kinforge.exporters.artifacts import write_artifacts, xml_bytes
from kinforge.exporters.capabilities import feature_code, log_findings, preflight
from kinforge.exporters.naming import check_frame_joint_names
from kinforge.model.body import Body, Geometry, geometry_origin, geometry_placement
from kinforge.model.frame import Frame
from kinforge.model.inertia import derive_uniform
from kinforge.model.joint import Joint
from kinforge.utils.names import frame_joint_name
from kinforge.utils.ordering import sorted_items
from kinforge.utils.transforms import number_str, rpy_str, xyz_str


@dataclass(frozen=True)
class RobotSelection:
    """Flattened-model keys that make up one URDF robot."""

    instance: Optional[str]
    bodies: frozenset[str]
    joints: frozenset[str]
    frames: frozenset[str]


def select_robot(
    model: CompiledModel, instance: Optional[str] = None
) -> RobotSelection:
    """Choose the single connected tree that one URDF file describes.

    URDF has no world link, so several instances are never merged into one
    file. With no instances the whole model must be one tree.
    """
    names = sorted(model.instances)
    if instance is None and len(names) > 1:
        issue = Diagnostic(
            "/instances",
            "KF402",
            f"URDF describes one robot but the model has {len(names)} "
            f"instances: {', '.join(names)}",
            remedy="Select one with --instance NAME, or export SDF for the whole cell.",
        )
        raise ExportError(diagnostics=(issue,))
    if instance is not None and instance not in model.instances:
        issue = Diagnostic(
            "/instances",
            "KF412",
            f"Unknown instance {instance!r}",
            remedy=f"Choose one of: {', '.join(names) or '(none declared)'}.",
        )
        raise ExportError(diagnostics=(issue,))
    if instance is None and names:
        instance = names[0]
    if instance is None:
        try:
            model.graph().require_single_root()
        except ValueError as exc:
            issue = Diagnostic(
                "/bodies",
                "KF404",
                str(exc),
                remedy="Declare an assembly and instance for each robot.",
            )
            raise ExportError(diagnostics=(issue,)) from exc
        return RobotSelection(
            None,
            frozenset(model.bodies),
            frozenset(model.joints),
            frozenset(model.frames),
        )
    members = model.members_for(instance)
    selection = RobotSelection(
        instance,
        frozenset(members.bodies.values()),
        frozenset(members.joints.values()),
        frozenset(members.frames.values()),
    )
    return selection


def _in_scope(
    findings: list[Diagnostic], model: CompiledModel, selection: RobotSelection
) -> list[Diagnostic]:
    """Keep only preflight findings about the robot that is being exported."""
    if selection.instance is None:
        return findings
    resolved = {feature_code("several-instances"), feature_code("several-roots")}
    members = {
        "bodies": selection.bodies,
        "joints": selection.joints,
        "frames": selection.frames,
    }
    return [
        f
        for f in findings
        if f.code not in resolved and _owned(f.pointer, selection.instance, members)
    ]


def _unescape(segment: str) -> str:
    return segment.replace("~1", "/").replace("~0", "~")


def _owned(
    pointer_text: str, instance: str, members: dict[str, frozenset[str]]
) -> bool:
    """Whether a finding is about the selected robot.

    A pointer into ``/instances/<name>/...`` belongs to the instance it names,
    and one into ``/bodies``, ``/joints`` or ``/frames`` to the element key.
    Anything else concerns the whole model.
    """
    parts = pointer_text.split("/")
    if len(parts) < 3:
        return True
    if parts[1] == "instances":
        return _unescape(parts[2]) == instance
    if parts[1] not in members:
        return True
    return _unescape(parts[2]) in members[parts[1]]


_LIMITED = ("revolute", "prismatic")


def _emit_geometry_origin(parent: Element, geom: Geometry) -> None:
    if geom.origin is not None:
        xyz, rpy = geometry_placement(geom)
        SubElement(parent, "origin", xyz=xyz_str(xyz), rpy=rpy_str(rpy))
        return
    offset = geometry_origin(geom)
    if offset is not None:
        SubElement(parent, "origin", xyz=f"0 0 {number_str(offset[2])}", rpy="0 0 0")


def _emit_link(robot: Element, name: str, body: Body) -> None:
    link = SubElement(robot, "link", name=name)

    # urdfdom rejects an <inertial> without <inertia>. A mass alone therefore
    # becomes a uniform-density tensor of the body's single primitive geometry,
    # or no element at all; capabilities.preflight reports both (KF414).
    spec = body.inertial
    if spec is None:
        derived = derive_uniform(body)
        spec = derived[0] if derived else None
    if spec is not None:
        inertial = SubElement(link, "inertial")
        pose = spec.com
        SubElement(
            inertial,
            "origin",
            xyz=xyz_str(pose.xyz if pose else None),
            rpy=rpy_str(pose.rpy if pose else None),
        )
        SubElement(inertial, "mass", value=number_str(spec.mass))
        SubElement(
            inertial,
            "inertia",
            ixx=number_str(spec.ixx),
            ixy=number_str(spec.ixy),
            ixz=number_str(spec.ixz),
            iyy=number_str(spec.iyy),
            iyz=number_str(spec.iyz),
            izz=number_str(spec.izz),
        )

    if body.visual:
        vis = SubElement(link, "visual")
        _emit_geometry_origin(vis, body.visual)
        geom = SubElement(vis, "geometry")
        _emit_urdf_geometry(geom, body.visual)

    if body.collision:
        col = SubElement(link, "collision")
        _emit_geometry_origin(col, body.collision)
        geom = SubElement(col, "geometry")
        _emit_urdf_geometry(geom, body.collision)


def _emit_joint(robot: Element, name: str, joint: Joint) -> None:
    j = SubElement(robot, "joint", name=name, type=joint.type)
    SubElement(j, "parent", link=joint.parent)
    SubElement(j, "child", link=joint.child)

    if joint.origin:
        SubElement(
            j,
            "origin",
            xyz=xyz_str(joint.origin.xyz),
            rpy=rpy_str(joint.origin.rpy),
        )

    if joint.axis:
        SubElement(j, "axis", xyz=xyz_str(joint.axis))

    if joint.limits and joint.type in _LIMITED:
        attrs: dict[str, str] = {}
        if joint.limits.lower is not None:
            attrs["lower"] = number_str(joint.limits.lower)
        if joint.limits.upper is not None:
            attrs["upper"] = number_str(joint.limits.upper)
        # urdfdom requires both, so a limit the source lacks is written as 1.0
        # and reported (KF409).
        effort, velocity = joint.limits.effort, joint.limits.velocity
        attrs["effort"] = number_str(effort) if effort is not None else "1.0"
        attrs["velocity"] = number_str(velocity) if velocity is not None else "1.0"
        SubElement(j, "limit", attrib=attrs)


def _emit_frame(robot: Element, fname: str, fr: Frame) -> None:
    SubElement(robot, "link", name=fname)
    j = SubElement(robot, "joint", name=frame_joint_name(fname), type="fixed")
    SubElement(j, "parent", link=fr.attached_to)
    SubElement(j, "child", link=fname)
    if fr.pose:
        SubElement(j, "origin", xyz=xyz_str(fr.pose.xyz), rpy=rpy_str(fr.pose.rpy))


def export_urdf(
    model: CompiledModel,
    out_path: str,
    robot_name: str = "robot",
    instance: Optional[str] = None,
) -> None:
    write_artifacts({Path(out_path): render_urdf(model, robot_name, instance)})


def render_urdf(
    model: CompiledModel,
    robot_name: str = "robot",
    instance: Optional[str] = None,
) -> bytes:
    model.validate()
    selection = select_robot(model, instance)
    check_frame_joint_names(
        selection.frames, selection.bodies | selection.frames | selection.joints
    )
    log_findings(_in_scope(preflight(model, "urdf"), model, selection))
    robot = Element("robot", name=robot_name)

    for name, body in sorted_items(dict(model.bodies)):
        if name in selection.bodies:
            _emit_link(robot, name, cast(Body, body))

    for name, joint in sorted_items(dict(model.joints)):
        if name in selection.joints:
            _emit_joint(robot, name, cast(Joint, joint))

    for fname, fr in sorted_items(dict(model.frames)):
        if fname in selection.frames:
            _emit_frame(robot, fname, cast(Frame, fr))

    return xml_bytes(robot)


def _emit_urdf_geometry(parent: Element, geom: Geometry) -> None:
    if geom.type == "box":
        SubElement(parent, "box", size=xyz_str(geom.size))
    elif geom.type == "sphere":
        if geom.radius is None:
            raise ValueError("Geometry(sphere) requires radius")
        SubElement(parent, "sphere", radius=number_str(geom.radius))
    elif geom.type == "cylinder":
        if geom.radius is None or geom.length is None:
            raise ValueError("Geometry(cylinder) requires radius and length")
        SubElement(
            parent,
            "cylinder",
            radius=number_str(geom.radius),
            length=number_str(geom.length),
        )
    elif geom.type == "mesh":
        if geom.uri is None:
            raise ValueError("Mesh geometry requires uri")
        attrs: dict[str, str] = {"filename": geom.uri}
        if geom.scale:
            attrs["scale"] = xyz_str(geom.scale)
        SubElement(parent, "mesh", attrib=attrs)
    else:
        raise ValueError(f"Unsupported geometry type: {geom.type}")
