from typing import cast
from xml.etree.ElementTree import Element, ElementTree, SubElement  # nosec B405

from kinforge.compiler.compiled import CompiledModel
from kinforge.errors import ExportError
from kinforge.model.body import Body, Geometry
from kinforge.model.joint import Joint
from kinforge.utils.ordering import sorted_items
from kinforge.utils.transforms import rpy_str, xyz_str


def export_sdf(model: CompiledModel, out_path: str) -> None:
    sdf = Element("sdf", version="1.8")

    if model.instances:
        for inst in model.instances.values():
            _emit_model(sdf, model, inst)
    else:
        _emit_model(sdf, model, None)

    ElementTree(sdf).write(out_path, encoding="utf-8", xml_declaration=True)


# -------------------------------------------------
# Model
# -------------------------------------------------


def _emit_model(sdf, model: CompiledModel, inst):
    model_name = inst.name if inst else "model"
    sdf_model = SubElement(sdf, "model", name=model_name)

    SubElement(sdf_model, "static").text = "false"

    if inst and inst.pose:
        pose = SubElement(sdf_model, "pose")
        pose.text = f"{xyz_str(inst.pose.xyz)} {rpy_str(inst.pose.rpy)}"

    # Links
    for name, body in sorted_items(dict(model.bodies)):
        link = SubElement(sdf_model, "link", name=name)

        _emit_inertial(link, body)
        body = cast(Body, body)
        if body.visual:
            visual = SubElement(link, "visual", name="visual")
            _emit_geometry_block(
                visual,
                body.visual,
                is_base=(name.endswith("/base")),
            )

        if body.collision:
            collision = SubElement(link, "collision", name="collision")
            _emit_geometry_block(
                collision,
                body.collision,
                is_base=(name.endswith("/base")),
            )

    # Joints
    for name, joint in sorted_items(dict(model.joints)):
        joint = cast(Joint, joint)
        j = SubElement(sdf_model, "joint", name=name, type=joint.type)

        SubElement(j, "parent").text = joint.parent
        SubElement(j, "child").text = joint.child

        if joint.origin:
            pose = SubElement(j, "pose")
            pose.text = f"{xyz_str(joint.origin.xyz)} {rpy_str(joint.origin.rpy)}"

        if joint.axis:
            axis = SubElement(j, "axis")
            SubElement(axis, "xyz").text = xyz_str(joint.axis)


# -------------------------------------------------
# Inertial
# -------------------------------------------------


def _emit_inertial(link, body):
    inertial = SubElement(link, "inertial")
    mass = body.mass if body.mass is not None else 1.0
    SubElement(inertial, "mass").text = str(mass)


# -------------------------------------------------
# Geometry (visual + collision)
# -------------------------------------------------


def _emit_geometry_block(parent, geom, *, is_base: bool):
    pose = _geometry_pose(geom, is_base=is_base)
    if pose:
        pose_el = SubElement(parent, "pose")
        pose_el.text = pose

    geometry = SubElement(parent, "geometry")
    _emit_geometry(geometry, geom)


def _geometry_pose(geom, *, is_base: bool):
    """
    Kinforge v0 geometry rules:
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
