from __future__ import annotations

from pydantic import ValidationError

from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.compiler_v0 import _compile
from kinforge.errors import CompileError
from kinforge.parser.diagnostics import validation_diagnostics
from kinforge.parser.models_v0 import DocumentV0
from kinforge.parser.models_v1 import DocumentV1


def compile_v1(doc: DocumentV1) -> CompiledModel:
    # Compile using v0 logic by converting doc shape:
    # (The ModelDef/Assembly/Joint/Body are identical. Only Instance differs.)
    v0_like = doc.model_dump()
    v0_like["version"] = "0.1"
    # strip initial_joints for v0 parser compatibility
    for inst in v0_like.get("instances", []):
        inst.pop("initial_joints", None)

    try:
        validated = DocumentV0.model_validate(v0_like)
    except ValidationError as e:
        raise CompileError(diagnostics=validation_diagnostics(e)) from e
    return _compile(
        validated, {inst.name: inst.initial_joints for inst in doc.instances}
    )
