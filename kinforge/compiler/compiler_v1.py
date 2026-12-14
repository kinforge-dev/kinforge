from __future__ import annotations

from dataclasses import replace
from typing import Callable, Union

from pydantic import ValidationError

from kinforge.compiler.attachments import attachment_issues, resolve_attachments
from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.compiler_v0 import _compile
from kinforge.compiler.components import (
    LoweredComponent,
    lower_placements,
    synthetic_key,
)
from kinforge.compiler.repeat import Placement, expand_placements, remap_pointer
from kinforge.errors import CompileError, pointer
from kinforge.parser import models_v0
from kinforge.parser.diagnostics import validation_diagnostics
from kinforge.parser.models_v0 import DocumentV0
from kinforge.parser.models_v1 import DocumentV1
from kinforge.parser.models_v1_1 import DocumentV11, InstanceV11


def compile_v1(doc: Union[DocumentV1, DocumentV11]) -> CompiledModel:
    """Compile a 1.0 or 1.1 document (1.1 only adds fields that lower afterwards)."""
    # Compile using v0 logic by converting doc shape:
    # (The ModelDef/Assembly/Joint/Body are identical. Only Instance differs.)
    v0_like = doc.model_dump()
    v0_like["version"] = "0.1"
    v0_like.pop("components", None)  # read at load time, lowered per placement below
    # strip the fields v0 does not know; 1.0 and 1.1 fields lower below
    for body in v0_like["model"]["bodies"]:
        body.pop("inertial", None)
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
    try:
        compiled = _compile(validated, states, placements, lowered)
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


def _lower_v11(
    compiled: CompiledModel,
    doc: DocumentV11,
    lowered: dict[str, LoweredComponent],
    placed: list[Placement],
) -> None:
    """Attach ``inertial`` to every instantiated body and ``static`` to instances."""
    inertials = {
        body.name: body.inertial.to_model()
        for body in doc.model.bodies
        if body.inertial is not None
    }
    if not compiled.instances:  # an implicit model keeps the local names
        for local, inertial in inertials.items():
            compiled.bodies[local] = replace(compiled.bodies[local], inertial=inertial)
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
        own = (
            lowered[synthetic_key(authored)].inertials
            if authored.component
            else inertials
        )
        for local, key in compiled.members_for(inst.name).bodies.items():
            if local in own:
                compiled.bodies[key] = replace(
                    compiled.bodies[key], inertial=own[local]
                )
