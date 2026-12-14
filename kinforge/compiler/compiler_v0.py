from __future__ import annotations

from collections import Counter
from dataclasses import replace
from typing import Any, Dict, List, Mapping, Optional, Tuple

from kinforge.compiler.assemblies import resolve_assemblies
from kinforge.compiler.compiled import CompiledInstance, CompiledModel, InstanceMembers
from kinforge.errors import CompileError, Diagnostic, pointer
from kinforge.limits import DEFAULT_LIMITS, Limits
from kinforge.model.assembly import Assembly
from kinforge.model.body import Body, Geometry
from kinforge.model.frame import Frame
from kinforge.model.instance import Instance
from kinforge.model.joint import Joint, JointLimits
from kinforge.model.pose import Pose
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
            origin=_pose_from_input(j.origin) if j.origin else None,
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
            pose=_pose_from_input(f.pose) if f.pose else None,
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
            pose=_pose_from_input(inst.pose) if inst.pose else None,
        )
    return instances


def _instantiate_assembly(
    inst: Instance,
    asm: Assembly,
    body_templates: Dict[str, Body],
    joint_templates: Dict[str, Joint],
    frame_templates: Dict[str, Frame],
    out_bodies: Dict[str, Body],
    out_joints: Dict[str, Joint],
    out_frames: Dict[str, Frame],
    sources: Optional[Dict[str, str]] = None,
) -> CompiledInstance:
    namespace = inst.namespace or inst.name
    body_names = {name: _ns_name(namespace, name) for name in asm.bodies}
    joint_names = {name: _ns_name(namespace, name) for name in asm.joints}
    frame_names = {
        name: _ns_name(namespace, name)
        for name, frame in frame_templates.items()
        if frame.attached_to in body_names
    }
    for local, key in body_names.items():
        out_bodies[key] = replace(body_templates[local], name=key)
    for local, key in joint_names.items():
        joint = joint_templates[local]
        out_joints[key] = replace(
            joint,
            name=key,
            parent=body_names[joint.parent],
            child=body_names[joint.child],
        )
    for local, key in frame_names.items():
        frame = frame_templates[local]
        out_frames[key] = replace(
            frame, name=key, attached_to=body_names[frame.attached_to]
        )

    return CompiledInstance(
        name=inst.name,
        namespace=namespace,
        root_body=body_names[asm.root],
        pose=inst.pose,
        members=InstanceMembers(body_names, joint_names, frame_names),
        assembly=inst.assembly,
        sources=_member_sources(sources or {}, body_names, joint_names, frame_names),
    )


def _member_sources(
    templates: Dict[str, str],
    bodies: Dict[str, str],
    joints: Dict[str, str],
    frames: Dict[str, str],
) -> Dict[str, str]:
    found = {"instance": templates["instance"]} if "instance" in templates else {}
    for kind, names in (("bodies", bodies), ("joints", joints), ("frames", frames)):
        for local, key in names.items():
            if f"{kind}/{local}" in templates:
                found[f"{kind}/{key}"] = templates[f"{kind}/{local}"]
    return found


def compile_v0(doc: DocumentV0, limits: Limits = DEFAULT_LIMITS) -> CompiledModel:
    """
    Compile a v0 input document into a flattened canonical model.

    ``limits`` bounds the number of placements and of expanded entities (KF313).
    """
    return _compile(doc, limits=limits)


def _compile(
    doc: DocumentV0,
    states: dict[str, dict[str, float]] | None = None,
    placements: List[models_v0.Instance] | None = None,
    lowered: Mapping[str, Any] | None = None,
    limits: Limits = DEFAULT_LIMITS,
) -> CompiledModel:
    try:
        # Check source references before filtering frames by assembly membership.
        doc.validate_body_references()
        model = _expand(doc, placements, lowered, limits)
        if states is not None:
            model.version = "1.0"
            for name, inst in model.instances.items():
                model.instances[name] = replace(inst, initial_joints=states[name])
        model.validate()
    except CompileError:
        raise
    except ReferenceIssues as exc:
        raise CompileError(diagnostics=tuple(exc.issues)) from exc
    except ValueError as exc:
        issue = Diagnostic("/model", "KF307", str(exc))
        raise CompileError(diagnostics=(issue,)) from exc
    return model


def _check_budget(
    instances: Mapping[str, Instance],
    assemblies: Mapping[str, Assembly],
    lowered: Mapping[str, Any],
    shared: tuple[Mapping[str, Any], Mapping[str, Any], Mapping[str, Any]],
    limits: Limits,
) -> None:
    """Refuse a model that would expand past ``limits`` before building any of it.

    Counts the bodies, joints and attached frames of each assembly once and
    multiplies by its placements, so the check is linear in the assemblies plus
    the placements and nothing has been allocated yet.
    """
    if len(instances) > limits.max_instances:
        raise _over_budget(
            f"the document places {len(instances)} instances, more than the "
            f"maximum ({limits.max_instances})"
        )
    total = 0
    sizes: dict[str, int] = {}  # entities of one placement of each assembly
    shared_frames = Counter(getattr(f, "attached_to", None) for f in shared[2].values())
    for inst in instances.values():
        size = sizes.get(inst.assembly)
        if size is None:
            asm = assemblies[inst.assembly]
            own = lowered.get(inst.assembly)
            frames = (
                Counter(getattr(f, "attached_to", None) for f in own.frames.values())
                if own
                else shared_frames
            )
            size = len(asm.bodies) + len(asm.joints)
            size += sum(frames[body] for body in set(asm.bodies))
            sizes[inst.assembly] = size
        total += size
        if total > limits.max_entities:
            raise _over_budget(
                f"the instances expand to more than {limits.max_entities} bodies, "
                f"joints and frames (counted up to instance {inst.name!r})"
            )


def _over_budget(message: str) -> CompileError:
    return CompileError(
        diagnostics=(
            Diagnostic(
                "/instances",
                "KF313",
                message,
                remedy="Split the model, or pass larger kinforge.limits.Limits "
                "if the input is trusted.",
            ),
        )
    )


def _expand(
    doc: DocumentV0,
    placements_in: List[models_v0.Instance] | None = None,
    lowered: Mapping[str, Any] | None = None,
    limits: Limits = DEFAULT_LIMITS,
) -> CompiledModel:
    """Expand placements into one flat model.

    ``placements_in`` replaces ``doc.instances`` when the caller lowered some
    placements itself, and ``lowered`` maps their synthetic assembly names to
    per-placement templates (schema 1.1 components).
    """
    # Callers can modify the validated lists before invoking the public compiler.
    issues = declaration_issues(doc.model, doc.assemblies)
    if issues:
        raise CompileError(diagnostics=tuple(issues))
    body_templates = _build_body_templates(doc.model.bodies)
    joint_templates = _build_joint_templates(doc.model.joints)
    frame_templates = _build_frame_templates(doc.model.frames)
    assemblies = resolve_assemblies(doc)
    lowered = lowered or {}
    assemblies = {**assemblies, **{key: item.assembly for key, item in lowered.items()}}
    placed = placements_in if placements_in is not None else doc.instances
    instances_in = _build_instances(placed, assemblies)

    _check_budget(
        instances_in,
        assemblies,
        lowered,
        (body_templates, joint_templates, frame_templates),
        limits,
    )
    if not instances_in:
        return _compile_implicit(body_templates, joint_templates, frame_templates)

    out_bodies: Dict[str, Body] = {}
    out_joints: Dict[str, Joint] = {}
    out_frames: Dict[str, Frame] = {}
    out_instances: Dict[str, CompiledInstance] = {}

    template_sources = {
        f"{kind}/{item.name}": pointer("model", kind, i)
        for kind in ("bodies", "joints", "frames")
        for i, item in enumerate(getattr(doc.model, kind))
    }
    placements = {item.name: i for i, item in enumerate(placed)}
    for inst in instances_in.values():
        asm = assemblies[inst.assembly]
        own = lowered.get(inst.assembly)
        compiled_instance = _instantiate_assembly(
            inst,
            asm,
            own.bodies if own else body_templates,
            own.joints if own else joint_templates,
            own.frames if own else frame_templates,
            out_bodies,
            out_joints,
            out_frames,
            {
                **(own.sources if own else template_sources),
                "instance": pointer("instances", placements[inst.name]),
            },
        )
        if own:
            compiled_instance = replace(
                compiled_instance,
                assembly=None,
                component=own.key,
                parameters=own.values,
            )
        out_instances[inst.name] = compiled_instance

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


def _pose_from_input(p: models_v0.Pose) -> Pose:
    return Pose(xyz=_vec3(p.xyz), rpy=_vec3(p.rpy))


def _limits_from_input(limits: Optional[InputJointLimits]) -> Optional[JointLimits]:
    if limits is None:
        return None
    return JointLimits(lower=limits.lower, upper=limits.upper)
