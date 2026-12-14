"""Experimental MJCF renderer for fixed-base primitive kinematics."""

from collections.abc import Iterable
from math import hypot, sqrt
from xml.etree.ElementTree import Element, SubElement  # nosec B405

from kinforge.compiler.compiled import CompiledModel
from kinforge.errors import ExportError
from kinforge.exporters.artifacts import xml_bytes
from kinforge.model.body import Body, Geometry
from kinforge.model.frame import Frame
from kinforge.model.joint import Joint
from kinforge.model.pose import Matrix3, Pose, Transform
from kinforge.utils.transforms import number_str, xyz_str


def _numbers(values: Iterable[float]) -> str:
    return " ".join(map(number_str, values))


def _quaternion(rotation: Matrix3) -> tuple[float, float, float, float]:
    """Convert a rotation to scalar-first form using its largest component."""
    (a, b, c), (d, e, f), (g, h, i) = rotation
    squares = (1 + a + e + i, 1 + a - e - i, 1 - a + e - i, 1 - a - e + i)
    largest = max(range(4), key=squares.__getitem__)
    scale = 2 * sqrt(squares[largest])
    component = scale / 4
    if largest == 0:
        return component, (h - f) / scale, (c - g) / scale, (d - b) / scale
    if largest == 1:
        return (h - f) / scale, component, (b + d) / scale, (g + c) / scale
    if largest == 2:
        return (c - g) / scale, (b + d) / scale, component, (f + h) / scale
    return (d - b) / scale, (g + c) / scale, (f + h) / scale, component


def _pose_attrs(pose: Pose | None) -> dict[str, str]:
    transform = Transform.from_pose(pose)
    return {
        "pos": xyz_str(transform.translation),
        "quat": _numbers(_quaternion(transform.rotation)),
    }


def _size(geometry: Geometry) -> str:
    if geometry.type == "box" and geometry.size is not None:
        return _numbers(side / 2 for side in geometry.size)
    if (
        geometry.type == "cylinder"
        and geometry.radius is not None
        and geometry.length is not None
    ):
        return _numbers((geometry.radius, geometry.length / 2))
    if geometry.type == "sphere" and geometry.radius is not None:
        return number_str(geometry.radius)
    raise ExportError(f"MJCF does not support geometry {geometry.type!r}")


def _emit_geom(element: Element, name: str, body: Body) -> None:
    if body.mass is None or body.mass <= 0:
        raise ExportError(f"MJCF body {name!r} requires a positive mass")
    if any(
        geom is not None and geom.type == "mesh"
        for geom in (body.visual, body.collision)
    ):
        raise ExportError(f"MJCF body {name!r} uses unsupported mesh geometry")
    if any(
        geom is not None and geom.origin is not None
        for geom in (body.visual, body.collision)
    ):
        raise ExportError(f"MJCF body {name!r} places its geometry with an origin")
    if body.visual and body.collision and body.visual != body.collision:
        raise ExportError(
            f"MJCF body {name!r} has different visual and collision geometry"
        )
    geometry = body.collision or body.visual
    if geometry is None:
        raise ExportError(f"MJCF body {name!r} requires primitive geometry")

    attrs = {
        "type": geometry.type,
        "mass": number_str(body.mass),
        "size": _size(geometry),
    }
    if body.collision is None:
        attrs.update(contype="0", conaffinity="0")
    SubElement(element, "geom", attrs)


def _emit_joint(element: Element, name: str, joint: Joint) -> None:
    if joint.type == "fixed":
        return
    if joint.type not in ("revolute", "prismatic") or joint.axis is None:
        raise ExportError(
            f"MJCF cannot represent joint {name!r} of type {joint.type!r}"
        )
    norm = hypot(*joint.axis)
    attrs = {
        "name": name,
        "type": "hinge" if joint.type == "revolute" else "slide",
        "axis": _numbers(component / norm for component in joint.axis),
        "limited": "false",
    }
    if joint.limits is not None:
        lower, upper = joint.limits.lower, joint.limits.upper
        if lower is not None or upper is not None:
            if lower is None or upper is None or lower >= upper:
                raise ExportError(
                    f"MJCF joint {name!r} requires two increasing range bounds"
                )
            attrs.update(limited="true", range=_numbers((lower, upper)))
    SubElement(element, "joint", attrs)


def _root_poses(model: CompiledModel) -> dict[str, Pose | None]:
    roots = sorted(model.graph().roots())
    if not model.instances:
        return dict.fromkeys(roots)
    poses = {inst.root_body: inst.pose for inst in model.instances.values()}
    if len(poses) != len(model.instances) or poses.keys() != set(roots):
        raise ExportError("MJCF requires one instance placement per root body")
    return {name: poses[name] for name in roots}


def render_mjcf(model: CompiledModel) -> bytes:
    """Render the documented MJCF subset at the zero joint configuration."""
    try:
        model.validate()
    except ValueError as exc:
        raise ExportError(f"Invalid model for MJCF: {exc}") from exc
    root_poses = _root_poses(model)
    children: dict[str, list[tuple[str, Joint]]] = {}
    for name, joint in sorted(model.joints.items()):
        children.setdefault(joint.parent, []).append((name, joint))
    sites: dict[str, list[tuple[str, Frame]]] = {}
    for name, frame in sorted(model.frames.items()):
        sites.setdefault(frame.attached_to, []).append((name, frame))

    root = Element("mujoco", model="kinforge")
    SubElement(root, "compiler", angle="radian")
    world = SubElement(root, "worldbody")
    pending: list[tuple[Element, str, Pose | None, tuple[str, Joint] | None]] = [
        (world, name, pose, None) for name, pose in reversed(root_poses.items())
    ]
    while pending:
        parent, name, pose, incoming = pending.pop()
        element = SubElement(parent, "body", {"name": name, **_pose_attrs(pose)})
        if incoming is not None:
            _emit_joint(element, *incoming)
        _emit_geom(element, name, model.bodies[name])
        for site_name, frame in sites.get(name, []):
            SubElement(element, "site", {"name": site_name, **_pose_attrs(frame.pose)})
        pending.extend(
            (element, joint.child, joint.origin, (joint_name, joint))
            for joint_name, joint in reversed(children.get(name, []))
        )

    return xml_bytes(root)
