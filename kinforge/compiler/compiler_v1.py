from __future__ import annotations

from dataclasses import replace
from typing import Callable, Optional, Union

from pydantic import ValidationError

from kinforge.compiler.attachments import attachment_issues, resolve_attachments
from kinforge.compiler.compiled import CompiledModel, ExternalModel
from kinforge.compiler.compiler_v0 import _compile
from kinforge.compiler.components import (
    LoweredComponent,
    geometry_origins,
    lower_placements,
    synthetic_key,
)
from kinforge.compiler.repeat import Placement, expand_placements, remap_pointer
from kinforge.errors import CompileError, Diagnostic, pointer
from kinforge.limits import DEFAULT_LIMITS, Limits
from kinforge.model.inertia import Inertial, InertialRequest, derive_for
from kinforge.model.joint import JointLimits
from kinforge.model.pose import Pose
from kinforge.parser import models_v0
from kinforge.parser.diagnostics import validation_diagnostics
from kinforge.parser.models_v0 import DocumentV0
from kinforge.parser.models_v1 import DocumentV1
from kinforge.parser.models_v1_1 import DocumentV11, InstanceV11


def compile_v1(
    doc: Union[DocumentV1, DocumentV11], limits: Limits = DEFAULT_LIMITS
) -> CompiledModel:
    """Compile a 1.0 or 1.1 document (1.1 only adds fields that lower afterwards)."""
    # Compile using v0 logic by converting doc shape:
    # (The ModelDef/Assembly/Joint/Body are identical. Only Instance differs.)
    v0_like = doc.model_dump()
    v0_like["version"] = "0.1"
    v0_like.pop("components", None)  # read at load time, lowered per placement below
    v0_like.pop("external_models", None)  # placed as includes, lowered below
    # strip the fields v0 does not know; 1.0 and 1.1 fields lower below
    for body in v0_like["model"]["bodies"]:
        body.pop("inertial", None)
        for role in ("visual", "collision"):
            if body.get(role):
                body[role].pop("origin", None)
    for joint in v0_like["model"].get("joints", []):
        for name in ("effort", "velocity"):
            (joint.get("limits") or {}).pop(name, None)
    # Component placements are lowered separately and never reach the v0 copy.
    v0_like["instances"] = [
        inst for inst in v0_like.get("instances", []) if inst.get("component") is None
    ]
    for inst in v0_like["instances"]:
        for key in (
            "initial_joints",
            "static",
            "component",
            "parameters",
            "repeat",
            "attach",
        ):
            inst.pop(key, None)

    try:
        validated = DocumentV0.model_validate(v0_like)
    except ValidationError as e:
        raise CompileError(diagnostics=validation_diagnostics(e)) from e
    lowered: dict[str, LoweredComponent] = {}
    placements = None
    placed: list[Placement] = []
    if isinstance(doc, DocumentV11) and any(i.component for i in doc.instances):
        lowered = lower_placements(doc)
    if isinstance(doc, DocumentV11) and any(
        i.component or i.repeat or i.attach for i in doc.instances
    ):
        placed = expand_placements(doc, _sizer(doc, lowered))
        problems = attachment_issues(placed)
        if problems:
            raise CompileError(diagnostics=tuple(problems))
        placements = [
            models_v0.Instance(
                name=item.instance.name,
                assembly=(
                    synthetic_key(item.authored)
                    if item.authored.component
                    else str(item.authored.assembly)
                ),
                namespace=item.instance.namespace,
                pose=item.instance.pose,
            )
            for item in placed
        ]
        states = {item.instance.name: item.instance.initial_joints for item in placed}
    else:
        states = {inst.name: inst.initial_joints for inst in doc.instances}
    only_externals = (
        isinstance(doc, DocumentV11)
        and bool(doc.external_models)
        and not doc.model.bodies
        and not doc.instances
    )
    try:
        if only_externals:  # a world made of existing SDF models alone
            compiled = CompiledModel({}, {}, {}, {})
        else:
            compiled = _compile(validated, states, placements, lowered, limits)
    except CompileError as exc:
        if not any(item.repeat_index is not None for item in placed):
            raise
        raise CompileError(
            diagnostics=tuple(
                replace(
                    d,
                    pointer=remap_pointer(d.pointer, placed),
                    related=tuple(remap_pointer(r, placed) for r in d.related),
                )
                for d in exc.diagnostics
            )
        ) from exc
    if isinstance(doc, DocumentV11):
        compiled.version = doc.version
        _lower_externals(compiled, doc)
        _lower_v11(compiled, doc, lowered, placed)
        resolve_attachments(
            compiled,
            placed,
            {
                item.instance.name: lowered[synthetic_key(item.authored)].ports
                for item in placed
                if item.authored.component
            },
        )
    return compiled


def _sizer(
    doc: DocumentV11, lowered: dict[str, LoweredComponent]
) -> Callable[[InstanceV11], int]:
    """Bodies one copy of a placement adds (1 when its assembly is unknown)."""
    assemblies = {a.name: len(a.bodies) for a in doc.assemblies}

    def size(inst: InstanceV11) -> int:
        if inst.component:
            return len(lowered[synthetic_key(inst)].assembly.bodies)
        return assemblies.get(str(inst.assembly), 1)

    return size


def _lower_externals(compiled: CompiledModel, doc: DocumentV11) -> None:
    """Record each external model, refusing a name an expanded placement already has."""
    issues = []
    for index, spec in enumerate(doc.external_models):
        info = doc.loaded_externals[spec.name]
        if spec.name in compiled.instances:
            issues.append(
                Diagnostic(
                    pointer("external_models", index, "name"),
                    "KF301",
                    f"Duplicate placement name {spec.name!r}",
                    remedy="Give each placement and external model a distinct name.",
                )
            )
            continue
        compiled.externals[spec.name] = ExternalModel(
            name=spec.name,
            uri=spec.uri,
            path=info.file,
            pose=_pose(spec.pose),
            anchors=tuple(sorted(spec.anchors)),
            model_name=info.name,
            canonical_link=info.canonical_link,
            links=info.links,
            joints=info.joints,
            frames=info.frames,
            files=tuple((f.path, f.sha256) for f in info.files),
            uninspected=tuple((u.kind, u.path, u.detail) for u in info.uninspected),
            source=pointer("external_models", index),
        )
    if issues:
        raise CompileError(diagnostics=tuple(issues))


def _pose(pose: Optional[models_v0.Pose]) -> Optional[Pose]:
    if pose is None:
        return None
    return Pose(
        xyz=tuple(pose.xyz) if pose.xyz is not None else None,  # type: ignore[arg-type]
        rpy=tuple(pose.rpy) if pose.rpy is not None else None,  # type: ignore[arg-type]
    )


def _lower_v11(
    compiled: CompiledModel,
    doc: DocumentV11,
    lowered: dict[str, LoweredComponent],
    placed: list[Placement],
) -> None:
    """Attach ``inertial``, geometry origins, joint effort and velocity limits, and ``static``."""
    dynamics = {
        joint.name: (joint.limits.effort, joint.limits.velocity)
        for joint in doc.model.joints
        if joint.limits is not None
        and (joint.limits.effort is not None or joint.limits.velocity is not None)
    }

    def add_dynamics(key: str, local: str) -> None:
        if local in dynamics:
            effort, velocity = dynamics[local]
            joint = compiled.joints[key]
            compiled.joints[key] = replace(
                joint,
                limits=replace(
                    joint.limits or JointLimits(), effort=effort, velocity=velocity
                ),
            )

    inertials = {
        body.name: body.inertial.to_model()
        for body in doc.model.bodies
        if body.inertial is not None
    }
    origins = geometry_origins(doc.model.bodies)

    def attach(
        key: str,
        inertial: Optional[Inertial | InertialRequest],
        placed: dict[str, Pose],
        where: str,
    ) -> None:
        body = compiled.bodies[key]
        for role, pose in placed.items():
            body = replace(body, **{role: replace(getattr(body, role), origin=pose)})
        if isinstance(inertial, InertialRequest):  # derived from the primitive
            try:
                inertial = derive_for(body, inertial.role, inertial.mass)
            except ValueError as exc:
                raise CompileError(
                    diagnostics=(
                        Diagnostic(
                            f"{where}/inertial/from",
                            "KF312",
                            f"cannot derive the inertia of body {key!r}: {exc}",
                            remedy="Write ixx, iyy and izz, or name a box, sphere "
                            "or cylinder with a mass.",
                        ),
                    )
                ) from exc
        if inertial is not None:
            body = replace(body, inertial=inertial)
        compiled.bodies[key] = body

    if not compiled.instances:  # an implicit model keeps the local names
        index = {b.name: i for i, b in enumerate(doc.model.bodies)}
        for local in {*inertials, *origins}:
            attach(
                local,
                inertials.get(local),
                origins.get(local, {}),
                pointer("model", "bodies", index[local]),
            )
        for joint in doc.model.joints:
            add_dynamics(joint.name, joint.name)
        return
    items = placed or [
        Placement(inst, i, inst, None) for i, inst in enumerate(doc.instances)
    ]
    for item in items:
        inst, authored = item.instance, item.authored
        current = replace(compiled.instances[inst.name], static=inst.static)
        if item.repeat_index is not None:
            current = replace(
                current,
                source=pointer("instances", item.source),
                repeat_index=item.repeat_index,
            )
        compiled.instances[inst.name] = current
        own = lowered[synthetic_key(authored)] if authored.component else None
        own_inertials = own.inertials if own else inertials
        own_origins = own.origins if own else origins
        if not authored.component:  # a component's joints come from its own file
            for local, key in compiled.members_for(inst.name).joints.items():
                add_dynamics(key, local)
        for local, key in compiled.members_for(inst.name).bodies.items():
            where = (compiled.instances[inst.name].sources or {}).get(
                f"bodies/{key}", pointer("model", "bodies")
            )
            attach(key, own_inertials.get(local), own_origins.get(local, {}), where)
