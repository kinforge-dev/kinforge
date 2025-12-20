from typing import Dict, Optional, cast
from xml.etree.ElementTree import Element, ElementTree, SubElement  # nosec B405

from kinforge.compiler.compiled import CompiledModel
from kinforge.errors import ExportError
from kinforge.model.body import Body, Geometry
from kinforge.model.frame import Frame
from kinforge.model.instance import Instance
from kinforge.model.joint import Joint
from kinforge.utils.ordering import sorted_items
from kinforge.utils.transforms import rpy_str, xyz_str

# import defusedxml

# defusedxml.defuse_stdlib()  # type: ignore[no-untyped-call]


def export_sdf(model: CompiledModel, out_path: str) -> None:
    sdf = Element("sdf", version="1.8")

    # v0/v1 rule: one <model> per instance
    if model.instances:
        for inst in cast(Dict[str, Instance], model.instances).values():
            _emit_model(sdf, model, cast(Instance, inst))
    else:
        _emit_model(sdf, model, None)

    ElementTree(sdf).write(out_path, encoding="utf-8", xml_declaration=True)


# -------------------------------------------------
# Model
# -------------------------------------------------


def _emit_link(sdf_model, name: str, body: Body) -> None:
    link = SubElement(sdf_model, "link", name=name)
    _emit_inertial(link, body)

    is_base = name.endswith("/base")
    if body.visual:
        visual = SubElement(link, "visual", name="visual")
        _emit_geometry_block(visual, body.visual, is_base=is_base)

    if body.collision:
        collision = SubElement(link, "collision", name="collision")
        _emit_geometry_block(collision, body.collision, is_base=is_base)


def _emit_joint(sdf_model, name: str, joint: Joint) -> None:
    j = SubElement(sdf_model, "joint", name=name, type=joint.type)
    SubElement(j, "parent").text = joint.parent
    SubElement(j, "child").text = joint.child

    if joint.origin:
        pose = SubElement(j, "pose")
        pose.text = f"{xyz_str(joint.origin.xyz)} {rpy_str(joint.origin.rpy)}"

    if joint.axis:
        axis = SubElement(j, "axis")
        SubElement(axis, "xyz").text = xyz_str(joint.axis)

        # ---------
        # Limits
        # ---------
        if joint.limits and (
            joint.limits.lower is not None or joint.limits.upper is not None
        ):
            lim = SubElement(axis, "limit")
            if joint.limits.lower is not None:
                SubElement(lim, "lower").text = str(joint.limits.lower)
            if joint.limits.upper is not None:
                SubElement(lim, "upper").text = str(joint.limits.upper)


def _emit_model(sdf: Element, model: CompiledModel, inst: Optional[Instance]) -> None:
    model_name = inst.name if inst else "model"
    sdf_model = SubElement(sdf, "model", name=model_name)

    SubElement(sdf_model, "static").text = "false"

    if inst and inst.pose:
        pose = SubElement(sdf_model, "pose")
        pose.text = f"{xyz_str(inst.pose.xyz)} {rpy_str(inst.pose.rpy)}"

    # ----------------
    # Bodies (base, arm, etc.)
    # ----------------
    for name, body in sorted_items(dict(model.bodies)):
        _emit_link(sdf_model, name, cast(Body, body))

    # ----------------
    # Frames (tool0, etc.)
    # → Exported as fixed links
    # ----------------
    _emit_frames_as_links(sdf_model, model)

    # ----------------
    # Joints (shoulder, etc.)
    # ----------------
    for name, joint in sorted_items(dict(model.joints)):
        _emit_joint(sdf_model, name, cast(Joint, joint))


# ============================================================
# Inertial
# ============================================================


def _emit_inertial(link: Element, body: Body) -> None:
    inertial = SubElement(link, "inertial")
    mass = body.mass if body.mass is not None else 1.0
    SubElement(inertial, "mass").text = str(mass)
    # v0/v1: inertia tensor intentionally omitted


# ============================================================
# Geometry (visual + collision)
# ============================================================


def _emit_geometry_block(parent: Element, geom: Geometry, *, is_base: bool) -> None:
    pose = _geometry_pose(geom, is_base=is_base)
    if pose:
        pose_el = SubElement(parent, "pose")
        pose_el.text = pose

    geometry = SubElement(parent, "geometry")
    _emit_geometry(geometry, geom)


def _geometry_pose(geom, *, is_base: bool) -> Optional[str]:
    """
    Kinforge canonical geometry rules:
    - Cylinders extend along +Z → offset by length/2
    - Base boxes lifted by half height
    """
    if geom.type == "cylinder":
        return f"0 0 {geom.length / 2} 0 0 0"

    if geom.type == "box" and is_base:
        return f"0 0 {geom.size[2] / 2} 0 0 0"

    return None


def _emit_geometry(parent: Element, geom: Geometry):
    if geom.type == "box":
        box = SubElement(parent, "box")
        SubElement(box, "size").text = xyz_str(geom.size)

    elif geom.type == "sphere":
        sphere = SubElement(parent, "sphere")
        SubElement(sphere, "radius").text = str(geom.radius)

    elif geom.type == "cylinder":
        cyl = SubElement(parent, "cylinder")
        SubElement(cyl, "radius").text = str(geom.radius)
        SubElement(cyl, "length").text = str(geom.length)

    elif geom.type == "mesh":
        mesh = SubElement(parent, "mesh")
        SubElement(mesh, "uri").text = geom.uri
        if geom.scale:
            SubElement(mesh, "scale").text = xyz_str(geom.scale)

    else:
        raise ExportError(f"Unsupported geometry type: {geom.type}")


# ============================================================
# Frames as fixed links
# ============================================================


def _emit_frames_as_links(sdf_model, model: CompiledModel):
    """
    Export each Frame as:
      - a massless link
      - a fixed joint to its attached_to body

    This is robust across Gazebo, URDF, ROS, etc.
    """
    for fname, fr in sorted_items(dict(model.frames)):
        fr = cast(Frame, fr)
        frame_link = SubElement(sdf_model, "link", name=fname)
        inertial = SubElement(frame_link, "inertial")
        SubElement(inertial, "mass").text = "0.001"

        j = SubElement(
            sdf_model,
            "joint",
            name=f"{fname}__fixed",
            type="fixed",
        )
        SubElement(j, "parent").text = fr.attached_to
        SubElement(j, "child").text = fname

        if fr.pose:
            pose = SubElement(j, "pose")
            pose.text = f"{xyz_str(fr.pose.xyz)} {rpy_str(fr.pose.rpy)}"
