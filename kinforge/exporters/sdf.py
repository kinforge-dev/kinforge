from typing import Optional, cast
from xml.etree.ElementTree import Element, ElementTree, SubElement  # nosec B405

from kinforge.compiler.compiled import CompiledInstance, CompiledModel
from kinforge.errors import ExportError
from kinforge.model.body import Body, Geometry
from kinforge.model.frame import Frame
from kinforge.model.joint import Joint
from kinforge.utils.ordering import sorted_items, stable_sort
from kinforge.utils.transforms import rpy_str, xyz_str

# ============================================================
# Public API
# ============================================================


def export_sdf(model: CompiledModel, out_path: str) -> None:
    instances = list(model.instances.values())
    if not instances:
        raise ExportError("CompiledModel has no instances to export")

    sdf = Element("sdf", version="1.8")

    if len(instances) == 1:
        _export_instance_model(sdf, model, instances[0])
    else:
        world = SubElement(sdf, "world", name="generated")
        for inst in stable_sort(
            instances, key=lambda i: cast(CompiledInstance, i).name
        ):
            _export_instance_model(world, model, cast(CompiledInstance, inst))

    ElementTree(sdf).write(out_path, encoding="utf-8", xml_declaration=True)


# ============================================================
# Instance → <model>
# ============================================================


def _export_instance_model(
    parent: Element,
    model: CompiledModel,
    inst: CompiledInstance,
) -> None:
    sdf_model = SubElement(parent, "model", name=inst.name)
    SubElement(sdf_model, "static").text = "false"

    if inst.pose:
        SubElement(sdf_model, "pose").text = (
            f"{xyz_str(inst.pose.xyz)} {rpy_str(inst.pose.rpy)}"
        )
    else:
        SubElement(sdf_model, "pose").text = "0 0 0 0 0 0"

    # ----------------
    # Links (bodies)
    # ----------------
    for body_name, body in sorted_items(dict(model.bodies)):
        link_name = _ns(inst, body_name)
        _emit_link(sdf_model, link_name, cast(Body, body))

    # ----------------
    # Frames (as fixed links)
    # ----------------
    _emit_frames_as_links(sdf_model, model, inst)

    # ----------------
    # Joints
    # ----------------
    for joint_name, joint in sorted_items(dict(model.joints)):
        _emit_joint(
            sdf_model,
            _ns(inst, joint_name),
            cast(Joint, joint),
            inst,
        )


# ============================================================
# Namespace
# ============================================================


def _ns(inst: CompiledInstance, name: str) -> str:
    if inst.namespace:
        return f"{inst.namespace}/{name}"
    return name


# ============================================================
# Links / Joints
# ============================================================


def _emit_link(sdf_model: Element, name: str, body: Body) -> None:
    link = SubElement(sdf_model, "link", name=name)
    _emit_inertial(link, body)

    is_base = name.endswith("/base") or name.endswith("base")

    if body.visual:
        visual = SubElement(link, "visual", name="visual")
        _emit_geometry_block(visual, body.visual, is_base=is_base)

    if body.collision:
        collision = SubElement(link, "collision", name="collision")
        _emit_geometry_block(collision, body.collision, is_base=is_base)


def _emit_joint(
    sdf_model: Element,
    name: str,
    joint: Joint,
    inst: CompiledInstance,
) -> None:
    j = SubElement(sdf_model, "joint", name=name, type=joint.type)

    SubElement(j, "parent").text = _ns(inst, joint.parent)
    SubElement(j, "child").text = _ns(inst, joint.child)

    if joint.origin:
        SubElement(j, "pose").text = (
            f"{xyz_str(joint.origin.xyz)} {rpy_str(joint.origin.rpy)}"
        )

    if joint.axis:
        axis = SubElement(j, "axis")
        SubElement(axis, "xyz").text = xyz_str(joint.axis)

        if joint.limits:
            lim = SubElement(axis, "limit")
            if joint.limits.lower is not None:
                SubElement(lim, "lower").text = str(joint.limits.lower)
            if joint.limits.upper is not None:
                SubElement(lim, "upper").text = str(joint.limits.upper)


# ============================================================
# Frames as fixed links
# ============================================================


def _emit_frames_as_links(
    sdf_model: Element,
    model: CompiledModel,
    inst: CompiledInstance,
) -> None:
    for frame_name, frame in sorted_items(dict(model.frames)):
        fname = _ns(inst, frame_name)

        link = SubElement(sdf_model, "link", name=fname)
        inertial = SubElement(link, "inertial")
        SubElement(inertial, "mass").text = "0.001"

        j = SubElement(
            sdf_model,
            "joint",
            name=f"{fname}__fixed",
            type="fixed",
        )
        SubElement(j, "parent").text = _ns(inst, cast(Frame, frame).attached_to)
        SubElement(j, "child").text = fname
        frame = cast(Frame, frame)
        if frame.pose is not None:
            SubElement(j, "pose").text = (
                f"{xyz_str(frame.pose.xyz)} {rpy_str(frame.pose.rpy)}"
            )


# ============================================================
# Inertial
# ============================================================


def _emit_inertial(link: Element, body: Body) -> None:
    inertial = SubElement(link, "inertial")
    mass = body.mass if body.mass is not None else 1.0
    SubElement(inertial, "mass").text = str(mass)


# ============================================================
# Geometry
# ============================================================


def _emit_geometry_block(parent: Element, geom: Geometry, *, is_base: bool) -> None:
    pose = _geometry_pose(geom, is_base=is_base)
    if pose:
        SubElement(parent, "pose").text = pose

    geometry = SubElement(parent, "geometry")
    _emit_geometry(geometry, geom)


def _geometry_pose(geom: Geometry, *, is_base: bool) -> Optional[str]:
    if geom.length is None or geom.size is None:
        return None
    if geom.type == "cylinder":
        return f"0 0 {geom.length / 2} 0 0 0"
    if geom.type == "box" and is_base:
        return f"0 0 {geom.size[2] / 2} 0 0 0"
    return None


def _emit_geometry(geometry_el: Element, geom: Geometry) -> None:
    if geom.type == "box":
        box = SubElement(geometry_el, "box")
        SubElement(box, "size").text = xyz_str(geom.size)

    elif geom.type == "cylinder":
        cyl = SubElement(geometry_el, "cylinder")
        SubElement(cyl, "radius").text = str(geom.radius)
        SubElement(cyl, "length").text = str(geom.length)

    elif geom.type == "sphere":
        sph = SubElement(geometry_el, "sphere")
        SubElement(sph, "radius").text = str(geom.radius)

    elif geom.type == "mesh":
        mesh = SubElement(geometry_el, "mesh")
        SubElement(mesh, "uri").text = geom.uri
        if geom.scale:
            SubElement(mesh, "scale").text = xyz_str(geom.scale)

    else:
        raise ExportError(f"Unsupported geometry type: {geom.type}")
