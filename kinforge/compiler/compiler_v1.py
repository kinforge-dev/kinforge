from __future__ import annotations

from dataclasses import replace
from typing import Optional, Union

from pydantic import ValidationError

from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.compiler_v0 import _compile
from kinforge.errors import CompileError
from kinforge.model.pose import Pose
from kinforge.parser.diagnostics import validation_diagnostics
from kinforge.parser.models_v0 import DocumentV0
from kinforge.parser.models_v0 import Pose as InputPose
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
        for role in ("visual", "collision"):
            if body.get(role):
                body[role].pop("origin", None)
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


def _model_pose(pose: Optional[InputPose]) -> Optional[Pose]:
    if pose is None:
        return None
    return Pose(
        xyz=tuple(pose.xyz) if pose.xyz is not None else None,  # type: ignore[arg-type]
        rpy=tuple(pose.rpy) if pose.rpy is not None else None,  # type: ignore[arg-type]
    )


def _lower_v11(compiled: CompiledModel, doc: DocumentV11) -> None:
    """Attach ``inertial`` and geometry origins to bodies and ``static`` to instances."""
    inertials = {
        body.name: body.inertial.to_model()
        for body in doc.model.bodies
        if body.inertial is not None
    }
    origins = {
        body.name: {
            role: _model_pose(getattr(body, role).origin)
            for role in ("visual", "collision")
            if getattr(body, role) is not None
            and getattr(body, role).origin is not None
        }
        for body in doc.model.bodies
    }
    origins = {name: roles for name, roles in origins.items() if roles}

    def attach(key: str, local: str) -> None:
        body = compiled.bodies[key]
        if local in inertials:
            body = replace(body, inertial=inertials[local])
        for role, pose in origins.get(local, {}).items():
            body = replace(body, **{role: replace(getattr(body, role), origin=pose)})
        compiled.bodies[key] = body

    if not compiled.instances:  # an implicit model keeps the local names
        for local in {*inertials, *origins}:
            attach(local, local)
        return
    for inst in doc.instances:
        compiled.instances[inst.name] = replace(
            compiled.instances[inst.name], static=inst.static
        )
        for local, key in compiled.members_for(inst.name).bodies.items():
            attach(key, local)
