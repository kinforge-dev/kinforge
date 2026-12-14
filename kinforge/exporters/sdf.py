"""SDF export functionality for Kinforge models."""

import os
import posixpath
from pathlib import Path
from typing import Optional
from xml.etree.ElementTree import Element, SubElement  # nosec B405

from kinforge.compiler.compiled import (
    CompiledInstance,
    CompiledModel,
    ExternalModel,
    InstanceMembers,
)
from kinforge.errors import ExportError
from kinforge.exporters.artifacts import write_artifacts, xml_bytes
from kinforge.exporters.capabilities import blocking, log_findings, preflight
from kinforge.exporters.naming import check_frame_joint_names
from kinforge.model.body import Body, Geometry, geometry_origin, geometry_placement
from kinforge.model.joint import Joint
from kinforge.model.pose import Pose
from kinforge.utils.names import frame_joint_name, ns_join, validate_sdf_name
from kinforge.utils.ordering import stable_sort
from kinforge.utils.transforms import number_str, rpy_str, xyz_str

# Constants for configurable defaults
DEFAULT_FRAME_MASS = 0.001
DEFAULT_WORLD_NAME = "generated"

# ============================================================
# Public API
# ============================================================


def export_sdf(
    model: CompiledModel,
    out_path: str,
    world_name: Optional[str] = None,
) -> None:
    """
    Export a compiled model to SDF format.

    Args:
        model: The compiled model to export
        out_path: Path where the SDF file will be written
        world_name: Name for the world element (only used for multi-instance models).
                   Defaults to "generated".

    Raises:
        ExportError: If the model is invalid or export fails
    """
    write_artifacts({Path(out_path): render_sdf(model, world_name)})


def render_sdf(
    model: CompiledModel,
    world_name: Optional[str] = None,
    *,
    external_base: str = "",
) -> bytes:
    """Render the model as SDF 1.8: one model, or a world when there is more than one.

    External models (schema 1.1) are written as ``<include>`` elements in the world,
    sorted by name with the instance models. ``external_base`` is the path from the
    output file's directory to the document's directory, which their URIs are
    relative to; ``build`` fills it in when the two differ.
    """
    _validate_model(model)
    log_findings(preflight(model, "sdf"))
    instances = list(model.instances.values())

    sdf = Element("sdf", version="1.8")

    if len(instances) == 1 and not model.externals:
        _export_instance_model(sdf, model, instances[0])
    else:
        # Use provided world name or default
        final_world_name = world_name if world_name is not None else DEFAULT_WORLD_NAME
        validate_sdf_name(final_world_name, "world name")
        world = SubElement(sdf, "world", name=final_world_name)

        # Sort placements by name for deterministic output
        placements: list[CompiledInstance | ExternalModel] = [
            *instances,
            *model.externals.values(),
        ]
        for item in stable_sort(placements, key=lambda p: p.name):
            if isinstance(item, ExternalModel):
                _export_external(world, item, external_base)
            else:
                _export_instance_model(world, model, item)

    return xml_bytes(sdf)


def external_base_for(source: Path, out: Path) -> str:
    """Path from ``out``'s directory to ``source``'s, for the URIs of external models.

    Empty when they are the same directory, so URIs stay as the document wrote them.
    """
    here = os.path.relpath(source.resolve().parent, out.resolve().parent)
    return "" if here == "." else Path(here).as_posix()


def _export_external(world: Element, external: ExternalModel, base: str) -> None:
    """An existing SDF model placed as ``<include>``; its inside is not written."""
    validate_sdf_name(external.name, "external model name")
    include = SubElement(world, "include")
    path = (
        posixpath.normpath(posixpath.join(base, external.path))
        if base
        else external.path
    )
    SubElement(include, "uri").text = path
    SubElement(include, "name").text = external.name
    if external.pose:
        SubElement(include, "pose").text = (
            f"{xyz_str(external.pose.xyz)} {rpy_str(external.pose.rpy)}"
        )


# ============================================================
# Validation
# ============================================================


def _validate_model(model: CompiledModel) -> None:  # noqa: C901
    """Validate model before export."""
    if not model.bodies and not model.externals:
        raise ExportError("CompiledModel has no bodies")

    findings = blocking(model, "sdf")
    if findings:
        raise ExportError(diagnostics=tuple(findings))

    try:
        model.validate()
    except ValueError as exc:
        raise ExportError(str(exc)) from exc

    # Validate instance names
    for inst_name, inst in model.instances.items():
        validate_sdf_name(inst_name, "instance name")
        if inst.namespace is not None and inst.namespace != "":
            validate_sdf_name(inst.namespace, f"namespace for instance {inst_name!r}")

    for body_name in model.bodies:
        validate_sdf_name(body_name, "body name")
    for joint_name in model.joints:
        validate_sdf_name(joint_name, "joint name")
    for frame_name in model.frames:
        validate_sdf_name(frame_name, "frame name")


# ============================================================
# Instance → <model>
# ============================================================


def _export_instance_model(
    parent: Element,
    model: CompiledModel,
    inst: CompiledInstance,
) -> None:
    sdf_model = SubElement(parent, "model", name=inst.name)
    members = model.members_for(inst.name)
    # A static model cannot move at all, which would freeze its articulated
    # links. A static placement with a movable joint is anchored by a fixed
    # joint from the world to its root link instead, so the children stay free.
    anchored = inst.static and any(
        model.joints[key].type != "fixed" for key in members.joints.values()
    )
    SubElement(sdf_model, "static").text = (
        "true" if inst.static and not anchored else "false"
    )

    if inst.pose:
        SubElement(sdf_model, "pose").text = (
            f"{xyz_str(inst.pose.xyz)} {rpy_str(inst.pose.rpy)}"
        )
    else:
        SubElement(sdf_model, "pose").text = "0 0 0 0 0 0"

    links = {
        key: ns_join(inst.namespace, local)
        for local, key in sorted(members.bodies.items())
    }
    # Child body key -> SDF name of the joint that places it (roots have none).
    parent_joint = {
        model.joints[key].child: ns_join(inst.namespace, local)
        for local, key in members.joints.items()
    }
    for key, target in links.items():
        _emit_link(sdf_model, target, model.bodies[key], parent_joint.get(key))

    _emit_frames_as_links(sdf_model, model, inst, members, links)

    for local, key in sorted(members.joints.items()):
        _emit_joint(sdf_model, ns_join(inst.namespace, local), model.joints[key], links)

    if anchored:
        # The root link keeps its model-frame pose, so the joint needs none.
        anchor = SubElement(
            sdf_model,
            "joint",
            name=frame_joint_name(links[inst.root_body]),
            type="fixed",
        )
        SubElement(anchor, "parent").text = "world"
        SubElement(anchor, "child").text = links[inst.root_body]


# ============================================================
# Links / Joints
# ============================================================


def _emit_link(
    sdf_model: Element,
    name: str,
    body: Body,
    parent_joint: Optional[str] = None,
) -> None:
    """Emit a link element for a body.

    A link without a pose sits at the model frame, so only the instance root
    may omit it. Every other link is placed at its parent joint frame, which
    is where the URDF-style joint origin puts the child at zero joint state.
    """
    link = SubElement(sdf_model, "link", name=name)
    if parent_joint is not None:
        SubElement(link, "pose", relative_to=parent_joint).text = "0 0 0 0 0 0"
    _emit_inertial(link, body)

    if body.visual:
        visual = SubElement(link, "visual", name="visual")
        _emit_geometry_block(visual, body.visual, body_name=name)

    if body.collision:
        collision = SubElement(link, "collision", name="collision")
        _emit_geometry_block(collision, body.collision, body_name=name)


def _emit_joint(
    sdf_model: Element,
    name: str,
    joint: Joint,
    links: dict[str, str],
) -> None:
    """Emit a joint element."""
    j = SubElement(sdf_model, "joint", name=name, type=joint.type)

    SubElement(j, "parent").text = links[joint.parent]
    SubElement(j, "child").text = links[joint.child]

    # SDF reads a joint pose in the child frame by default. Kinforge origins
    # are expressed in the parent link, so say so explicitly. The pose is
    # always written because the child link is placed relative to this joint.
    origin = joint.origin
    SubElement(j, "pose", relative_to=links[joint.parent]).text = (
        f"{xyz_str(origin.xyz)} {rpy_str(origin.rpy)}" if origin else "0 0 0 0 0 0"
    )

    if joint.axis:
        axis = SubElement(j, "axis")
        SubElement(axis, "xyz").text = xyz_str(joint.axis)

        if joint.limits:
            # Only export limits if at least one value is set
            lims = joint.limits
            if any(v is not None for v in (lims.lower, lims.upper)) or any(
                v is not None for v in (lims.effort, lims.velocity)
            ):
                lim = SubElement(axis, "limit")
                for tag in ("lower", "upper", "effort", "velocity"):
                    value = getattr(lims, tag)
                    if value is not None:
                        SubElement(lim, tag).text = number_str(value)


# ============================================================
# Frames as fixed links
# ============================================================


def _emit_frames_as_links(
    sdf_model: Element,
    model: CompiledModel,
    inst: CompiledInstance,
    members: InstanceMembers,
    links: dict[str, str],
) -> None:
    """Emit this instance's frames as links with fixed joints."""
    taken = [
        ns_join(inst.namespace, local)
        for group in (members.bodies, members.frames, members.joints)
        for local in group
    ]
    check_frame_joint_names(
        [ns_join(inst.namespace, local) for local in members.frames], taken
    )
    for local, key in sorted(members.frames.items()):
        frame = model.frames[key]
        fname = ns_join(inst.namespace, local)

        link = SubElement(sdf_model, "link", name=fname)
        # Place the frame link directly: its fixed joint name contains the SDF
        # scope delimiter, so it cannot be used as a relative_to target.
        pose = frame.pose or Pose()
        SubElement(link, "pose", relative_to=links[frame.attached_to]).text = (
            f"{xyz_str(pose.xyz)} {rpy_str(pose.rpy)}"
        )
        inertial = SubElement(link, "inertial")
        SubElement(inertial, "mass").text = number_str(DEFAULT_FRAME_MASS)

        # Create a fixed joint to attach the frame
        # Use unique separator to avoid collision with user names
        # "::" is the SDF scope delimiter and libsdformat rejects it in names
        # from SDF 1.8, so use the same suffix as the URDF exporter.
        joint_name = frame_joint_name(fname)
        j = SubElement(sdf_model, "joint", name=joint_name, type="fixed")
        SubElement(j, "parent").text = links[frame.attached_to]
        SubElement(j, "child").text = fname


# ============================================================
# Inertial
# ============================================================


def _emit_inertial(link: Element, body: Body) -> None:
    """Emit inertial properties for a link.

    A body with an ``inertial`` gets its centre-of-mass ``<pose>``, ``<mass>``
    and ``<inertia>``. The tensor is in the axes of that pose, as SDF expects.
    A mass-only body keeps the legacy ``<mass>`` alone, and a body without a
    mass gets 1.0 kg; capabilities.preflight reports both.
    """
    inertial = SubElement(link, "inertial")
    spec = body.inertial
    if spec is None:
        mass = body.mass if body.mass is not None else 1.0
        SubElement(inertial, "mass").text = number_str(mass)
        return

    pose = spec.com
    SubElement(inertial, "pose").text = (
        f"{xyz_str(pose.xyz if pose else None)} {rpy_str(pose.rpy if pose else None)}"
    )
    SubElement(inertial, "mass").text = number_str(spec.mass)
    inertia = SubElement(inertial, "inertia")
    for tag, value in (
        ("ixx", spec.ixx),
        ("ixy", spec.ixy),
        ("ixz", spec.ixz),
        ("iyy", spec.iyy),
        ("iyz", spec.iyz),
        ("izz", spec.izz),
    ):
        SubElement(inertia, tag).text = number_str(value)


# ============================================================
# Geometry
# ============================================================


def _emit_geometry_block(
    parent: Element,
    geom: Geometry,
    *,
    body_name: str,
) -> None:
    """Emit geometry block with pose and geometry element."""
    # Validate geometry before exporting
    try:
        geom.validate()
    except ValueError as e:
        raise ExportError(f"Invalid geometry for body {body_name!r}: {e}") from e

    if geom.origin is not None:
        xyz, rpy = geometry_placement(geom)
        SubElement(parent, "pose").text = f"{xyz_str(xyz)} {rpy_str(rpy)}"
    else:
        offset = geometry_origin(geom)
        if offset is not None:
            SubElement(parent, "pose").text = f"0 0 {number_str(offset[2])} 0 0 0"

    geometry = SubElement(parent, "geometry")
    _emit_geometry(geometry, geom, body_name=body_name)


def _emit_geometry(geometry_el: Element, geom: Geometry, *, body_name: str) -> None:
    """Emit the actual geometry element based on type."""
    if geom.type == "box":
        if geom.size is None:
            raise ExportError(f"Box geometry for body {body_name!r} missing size")
        box = SubElement(geometry_el, "box")
        SubElement(box, "size").text = xyz_str(geom.size)

    elif geom.type == "cylinder":
        if geom.radius is None or geom.length is None:
            raise ExportError(
                f"Cylinder geometry for body {body_name!r} missing radius or length"
            )
        cyl = SubElement(geometry_el, "cylinder")
        SubElement(cyl, "radius").text = number_str(geom.radius)
        SubElement(cyl, "length").text = number_str(geom.length)

    elif geom.type == "sphere":
        if geom.radius is None:
            raise ExportError(f"Sphere geometry for body {body_name!r} missing radius")
        sph = SubElement(geometry_el, "sphere")
        SubElement(sph, "radius").text = number_str(geom.radius)

    elif geom.type == "mesh":
        if not geom.uri:
            raise ExportError(f"Mesh geometry for body {body_name!r} missing URI")
        mesh = SubElement(geometry_el, "mesh")
        SubElement(mesh, "uri").text = geom.uri
        if geom.scale:
            SubElement(mesh, "scale").text = xyz_str(geom.scale)

    else:
        raise ExportError(
            f"Unsupported geometry type {geom.type!r} for body {body_name!r}"
        )
