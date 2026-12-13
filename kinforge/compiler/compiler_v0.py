from __future__ import annotations

from dataclasses import replace
from typing import Dict, List, Optional, Tuple

from kinforge.compiler.assemblies import resolve_assemblies
from kinforge.compiler.compiled import CompiledInstance, CompiledModel
from kinforge.errors import CompileError, Diagnostic, pointer
from kinforge.model.assembly import Assembly
from kinforge.model.body import Body, Geometry
from kinforge.model.frame import Frame
from kinforge.model.frame import Pose as FramePose
from kinforge.model.instance import Instance
from kinforge.model.instance import Pose as InstancePose
from kinforge.model.joint import Joint, JointLimits
from kinforge.model.joint import Pose as JointPose
from kinforge.parser import models_v0
from kinforge.parser.diagnostics import ReferenceIssues
from kinforge.parser.identities import declaration_issues, invalid_segment
from kinforge.parser.models_v0 import DocumentV0
from kinforge.parser.models_v0 import JointLimits as InputJointLimits


def _ns_name(namespace: str, name: str) -> str:
    # v0: simple prefix. Later we can allow custom naming policies.
    return f"{namespace}/{name}" if namespace else name


def _build_body_templates(bodies: List[models_v0.Body]) -> Dict[str, Body]:
    body_templates: Dict[str, Body] = {}
    for b in bodies:
        body_templates[b.name] = Body(
            name=b.name,
            mass=b.mass,
            visual=_geom_from_input(b.visual) if b.visual else None,
            collision=_geom_from_input(b.collision) if b.collision else None,
        )
    return body_templates


def _build_joint_templates(joints: List[models_v0.Joint]) -> Dict[str, Joint]:
    joint_templates: Dict[str, Joint] = {}
    for j in joints:
        joint_templates[j.name] = Joint(
            name=j.name,
            type=j.type,
            parent=j.parent,
            child=j.child,
            origin=_joint_pose_from_input(j.origin) if j.origin else None,
            axis=_vec3(j.axis),
            limits=_limits_from_input(j.limits) if j.limits else None,
        )
    return joint_templates


def _build_frame_templates(frames: List[models_v0.Frame]) -> Dict[str, Frame]:
    frame_templates: Dict[str, Frame] = {}
    for f in frames:
        frame_templates[f.name] = Frame(
            name=f.name,
            attached_to=f.attached_to,
            pose=_frame_pose_from_input(f.pose) if f.pose else None,
        )
    return frame_templates


def _reserve_names(
    inst: models_v0.Instance,
    index: int,
    assembly: Assembly,
    expanded: dict[tuple[str, str], str],
) -> None:
    namespace = inst.namespace or inst.name
    path = pointer("instances", index, "namespace" if inst.namespace else "name")
    if any(invalid_segment(part) for part in namespace.split("/")):
        issue = Diagnostic(path, "KF204", f"Invalid namespace {namespace!r}")
        raise CompileError(diagnostics=(issue,))

    # Frame templates belong to one body. A repeated frame would also
    # repeat that body, so it is enough to reserve bodies and joints here.
    for kind, members in (("body", assembly.bodies), ("joint", assembly.joints)):
        for member in members:
            qualified = _ns_name(namespace, member)
            key = (kind, qualified)
            if key in expanded:
                issue = Diagnostic(
                    path,
                    "KF303",
                    f"Duplicate instantiated {kind} name {qualified!r}",
                    related=(expanded[key],),
                    remedy="Choose a distinct namespace.",
                )
                raise CompileError(diagnostics=(issue,))
            expanded[key] = path


def _build_instances(
    instances_in: List[models_v0.Instance], assemblies: Dict[str, Assembly]
) -> Dict[str, Instance]:
    instances: Dict[str, Instance] = {}
    first: dict[str, int] = {}
    expanded: dict[tuple[str, str], str] = {}
    for i, inst in enumerate(instances_in):
        if invalid_segment(inst.name):
            issue = Diagnostic(
                pointer("instances", i, "name"),
                "KF204",
                f"Invalid instance name {inst.name!r}",
            )
            raise CompileError(diagnostics=(issue,))
        if inst.name in first:
            issue = Diagnostic(
                pointer("instances", i, "name"),
                "KF301",
                f"Duplicate instance name {inst.name!r}",
                related=(pointer("instances", first[inst.name], "name"),),
                remedy="Give each placement a distinct name.",
            )
            raise CompileError(diagnostics=(issue,))
        if inst.assembly not in assemblies:
            issue = Diagnostic(
                pointer("instances", i, "assembly"),
                "KF302",
                f"Instance {inst.name!r} references unknown assembly {inst.assembly!r}",
            )
            raise CompileError(diagnostics=(issue,))
        _reserve_names(inst, i, assemblies[inst.assembly], expanded)
        first[inst.name] = i
        instances[inst.name] = Instance(
            name=inst.name,
            assembly=inst.assembly,
            namespace=inst.namespace,
            pose=_instance_pose_from_input(inst.pose) if inst.pose else None,
        )
    return instances


def _instantiate_bodies(
    asm_bodies: List[str],
    body_templates: Dict[str, Body],
    namespace: str,
    out_bodies: Dict[str, Body],
) -> None:
    for body_name in asm_bodies:
        template_body = body_templates[body_name]
        new_name = _ns_name(namespace, body_name)
        out_bodies[new_name] = replace(template_body, name=new_name)


def _instantiate_joints(
    asm_joints: List[str],
    joint_templates: Dict[str, Joint],
    namespace: str,
    out_joints: Dict[str, Joint],
) -> None:
    for joint_name in asm_joints:
        template_joint = joint_templates[joint_name]
        new_joint_name = _ns_name(namespace, joint_name)

        parent = _ns_name(namespace, template_joint.parent)
        child = _ns_name(namespace, template_joint.child)

        out_joints[new_joint_name] = replace(
            template_joint,
            name=new_joint_name,
            parent=parent,
            child=child,
        )


def _instantiate_frames(
    asm_bodies: List[str],
    frame_templates: Dict[str, Frame],
    namespace: str,
    out_frames: Dict[str, Frame],
) -> None:
    asm_body_set = set(asm_bodies)
    for frame_name, template_frame in frame_templates.items():
        if template_frame.attached_to not in asm_body_set:
            continue
        new_frame_name = _ns_name(namespace, frame_name)

        attached_to = _ns_name(namespace, template_frame.attached_to)
        out_frames[new_frame_name] = replace(
            template_frame,
            name=new_frame_name,
            attached_to=attached_to,
        )


def _instantiate_assembly(
    inst: Instance,
    asm: Assembly,
    body_templates: Dict[str, Body],
    joint_templates: Dict[str, Joint],
    frame_templates: Dict[str, Frame],
    out_bodies: Dict[str, Body],
    out_joints: Dict[str, Joint],
    out_frames: Dict[str, Frame],
) -> CompiledInstance:
    namespace = inst.namespace or inst.name
    root_body_namespaced = _ns_name(namespace, asm.root)

    _instantiate_bodies(asm.bodies, body_templates, namespace, out_bodies)
    _instantiate_joints(asm.joints, joint_templates, namespace, out_joints)
    _instantiate_frames(asm.bodies, frame_templates, namespace, out_frames)

    return CompiledInstance(
        name=inst.name,
        namespace=namespace,
        root_body=root_body_namespaced,
        pose=inst.pose,
    )


def compile_v0(doc: DocumentV0) -> CompiledModel:
    """
    Compile a v0 input document into a flattened canonical model.
    """
    return _compile(doc)


def _compile(
    doc: DocumentV0, states: dict[str, dict[str, float]] | None = None
) -> CompiledModel:
    try:
        # Check source references before filtering frames by assembly membership.
        doc.validate_body_references()
        model = _expand(doc)
        if states is not None:
            for name, inst in model.instances.items():
                model.instances[name] = replace(inst, initial_joints=dict(states[name]))
        model.validate()
    except CompileError:
        raise
    except ReferenceIssues as exc:
        raise CompileError(diagnostics=tuple(exc.issues)) from exc
    except ValueError as exc:
        issue = Diagnostic("/model", "KF307", str(exc))
        raise CompileError(diagnostics=(issue,)) from exc
    return model


def _expand(doc: DocumentV0) -> CompiledModel:
    # Callers can modify the validated lists before invoking the public compiler.
    issues = declaration_issues(doc.model, doc.assemblies)
    if issues:
        raise CompileError(diagnostics=tuple(issues))
    body_templates = _build_body_templates(doc.model.bodies)
    joint_templates = _build_joint_templates(doc.model.joints)
    frame_templates = _build_frame_templates(doc.model.frames)
    assemblies = resolve_assemblies(doc)
    instances_in = _build_instances(doc.instances, assemblies)

    if not instances_in:
        return _compile_implicit(body_templates, joint_templates, frame_templates)

    out_bodies: Dict[str, Body] = {}
    out_joints: Dict[str, Joint] = {}
    out_frames: Dict[str, Frame] = {}
    out_instances: Dict[str, CompiledInstance] = {}

    for inst in instances_in.values():
        asm = assemblies[inst.assembly]
        out_instances[inst.name] = _instantiate_assembly(
            inst,
            asm,
            body_templates,
            joint_templates,
            frame_templates,
            out_bodies,
            out_joints,
            out_frames,
        )

    return CompiledModel(
        bodies=out_bodies,
        joints=out_joints,
        frames=out_frames,
        instances=out_instances,
    )


def _compile_implicit(
    bodies: Dict[str, Body],
    joints: Dict[str, Joint],
    frames: Dict[str, Frame],
) -> CompiledModel:
    # No namespace prefix, just flatten as-is.
    out_bodies = dict(bodies)
    out_joints = dict(joints)
    out_frames = dict(frames)

    return CompiledModel(
        bodies=out_bodies,
        joints=out_joints,
        frames=out_frames,
        instances={},
    )


# --------------------------
# Conversions from input types
# --------------------------


def _vec3(values: Optional[List[float]]) -> Optional[Tuple[float, float, float]]:
    if values is None:
        return None
    x, y, z = values
    return x, y, z


def _geom_from_input(g: models_v0.Geometry) -> Geometry:
    # input Geometry is pydantic model with list vectors
    return Geometry(
        type=g.type,
        size=_vec3(g.size),
        radius=g.radius,
        length=g.length,
        uri=g.uri,
        scale=_vec3(g.scale),
    )


def _joint_pose_from_input(p: models_v0.Pose) -> JointPose:
    return JointPose(
        xyz=_vec3(p.xyz),
        rpy=_vec3(p.rpy),
    )


def _frame_pose_from_input(p: models_v0.Pose) -> FramePose:
    return FramePose(
        xyz=_vec3(p.xyz),
        rpy=_vec3(p.rpy),
    )


def _instance_pose_from_input(p: models_v0.Pose) -> InstancePose:
    return InstancePose(
        xyz=_vec3(p.xyz),
        rpy=_vec3(p.rpy),
    )


def _limits_from_input(limits: Optional[InputJointLimits]) -> Optional[JointLimits]:
    if limits is None:
        return None
    return JointLimits(lower=limits.lower, upper=limits.upper)
