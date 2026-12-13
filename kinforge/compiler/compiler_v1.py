from __future__ import annotations

from dataclasses import replace
from typing import Union

from pydantic import ValidationError

from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.compiler_v0 import _compile
from kinforge.errors import CompileError
from kinforge.model.joint import JointLimits
from kinforge.parser.diagnostics import validation_diagnostics
from kinforge.parser.models_v0 import DocumentV0
from kinforge.parser.models_v1 import DocumentV1
from kinforge.parser.models_v1_1 import DocumentV11


def compile_v1(doc: Union[DocumentV1, DocumentV11]) -> CompiledModel:
    """Compile a 1.0 or 1.1 document (1.1 only adds fields that lower afterwards)."""
    # Compile using v0 logic by converting doc shape:
    # (The ModelDef/Assembly/Joint/Body are identical. Only Instance differs.)
    v0_like = doc.model_dump()
    v0_like["version"] = "0.1"
    # strip the fields v0 does not know; 1.0 and 1.1 fields lower below
    for body in v0_like["model"]["bodies"]:
        body.pop("inertial", None)
    for joint in v0_like["model"].get("joints", []):
        for name in ("effort", "velocity"):
            (joint.get("limits") or {}).pop(name, None)
    for inst in v0_like.get("instances", []):
        inst.pop("initial_joints", None)
        inst.pop("static", None)

    try:
        validated = DocumentV0.model_validate(v0_like)
    except ValidationError as e:
        raise CompileError(diagnostics=validation_diagnostics(e)) from e
    compiled = _compile(
        validated, {inst.name: inst.initial_joints for inst in doc.instances}
    )
    if isinstance(doc, DocumentV11):
        compiled.version = doc.version
        _lower_v11(compiled, doc)
    return compiled


def _lower_v11(compiled: CompiledModel, doc: DocumentV11) -> None:
    """Attach ``inertial``, joint effort and velocity limits, and ``static``."""
    inertials = {
        body.name: body.inertial.to_model()
        for body in doc.model.bodies
        if body.inertial is not None
    }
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

    if not compiled.instances:  # an implicit model keeps the local names
        for local, inertial in inertials.items():
            compiled.bodies[local] = replace(compiled.bodies[local], inertial=inertial)
        for local in doc.model.joints:
            add_dynamics(local.name, local.name)
        return
    for inst in doc.instances:
        compiled.instances[inst.name] = replace(
            compiled.instances[inst.name], static=inst.static
        )
        for local, key in compiled.members_for(inst.name).joints.items():
            add_dynamics(key, local)
        for local, key in compiled.members_for(inst.name).bodies.items():
            if local in inertials:
                compiled.bodies[key] = replace(
                    compiled.bodies[key], inertial=inertials[local]
                )
