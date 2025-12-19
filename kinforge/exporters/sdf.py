from typing import cast
from xml.etree.ElementTree import Element, ElementTree, SubElement  # nosec B405

import defusedxml

defusedxml.defuse_stdlib()  # type: ignore[attr-defined]

# Import after defuse_stdlib() to use patched safe version

from kinforge.compiler.compiled import CompiledModel  # noqa: E402
from kinforge.errors import ExportError  # noqa: E402
from kinforge.model.body import Body, Geometry  # noqa: E402
from kinforge.model.joint import Joint  # noqa: E402
from kinforge.utils.ordering import sorted_items  # noqa: E402
from kinforge.utils.transforms import rpy_str, xyz_str  # noqa: E402


def export_sdf(model: CompiledModel, out_path: str) -> None:
    sdf = Element("sdf", version="1.8")

    # One model per instance (v0 rule)
    if model.instances:
        for inst in model.instances.values():
            _emit_model(sdf, model, inst)
    else:
        # implicit single model
        _emit_model(sdf, model, None)

    ElementTree(sdf).write(out_path, encoding="utf-8", xml_declaration=True)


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
        body = cast(Body, body)
        _emit_inertial(link, body)

        if body.visual:
            vis = SubElement(link, "visual", name="visual")
            geom = SubElement(vis, "geometry")
            _emit_geometry(geom, body.visual)

        if body.collision:
            col = SubElement(link, "collision", name="collision")
            geom = SubElement(col, "geometry")
            _emit_geometry(geom, body.collision)

    # Joints
    for name, joint in sorted_items(dict(model.joints)):
        joint = cast(Joint, joint)
        j = SubElement(
            sdf_model,
            "joint",
            name=name,
            type=joint.type,
        )
        SubElement(j, "parent").text = joint.parent
        SubElement(j, "child").text = joint.child

        if joint.origin:
            pose = SubElement(j, "pose")
            pose.text = f"{xyz_str(joint.origin.xyz)} {rpy_str(joint.origin.rpy)}"

        if joint.axis:
            axis = SubElement(j, "axis")
            SubElement(axis, "xyz").text = xyz_str(joint.axis)


def _emit_inertial(link: Element, body: Body):
    inertial = SubElement(link, "inertial")
    mass = body.mass if body.mass is not None else 1.0
    SubElement(inertial, "mass").text = str(mass)


def _emit_geometry(parent: Element, geom: Geometry) -> None:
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
