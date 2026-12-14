"""Load, compile, and export Kinforge models without using the CLI."""

from os import PathLike
from pathlib import Path
from typing import Literal, overload

from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.errors import (
    CompileError,
    Diagnostic,
    ExportError,
    KinforgeError,
    SchemaValidationError,
)
from kinforge.exporters.artifacts import state_bytes, write_artifacts
from kinforge.exporters.sdf import external_base_for, render_sdf
from kinforge.exporters.urdf import render_urdf, select_robot
from kinforge.limits import DEFAULT_LIMITS, Limits
from kinforge.parser.loader import DocumentAny, load_document
from kinforge.parser.models_v0 import DocumentV0

__all__ = [
    "CompileError",
    "Diagnostic",
    "ExportError",
    "KinforgeError",
    "Limits",
    "SchemaValidationError",
    "build",
    "compile",
    "load",
    "render",
]


def load(path: str | PathLike[str], *, limits: Limits = DEFAULT_LIMITS) -> DocumentAny:
    """Read and validate a version 0.1, 1.0 or 1.1 JSON document.

    ``limits`` bounds the file size, nesting, integer and array sizes
    (see docs/limits.md).
    """
    return load_document(Path(path), limits)


def compile(document: DocumentAny, *, limits: Limits = DEFAULT_LIMITS) -> CompiledModel:
    """Compile a validated document with the compiler for its schema version.

    ``limits`` bounds the number of placements and expanded entities.
    """
    if isinstance(document, DocumentV0):
        return compile_v0(document, limits)
    return compile_v1(document, limits)


@overload
def render(
    model: CompiledModel,
    target: Literal["sdf"] = "sdf",
    *,
    world_name: str | None = None,
    external_base: str = "",
) -> bytes:
    """Render an SDF model or world."""
    ...


@overload
def render(
    model: CompiledModel,
    target: Literal["urdf"],
    *,
    robot_name: str = "robot",
    instance: str | None = None,
) -> bytes:
    """Render a URDF robot."""
    ...


def render(
    model: CompiledModel,
    target: Literal["sdf", "urdf"] = "sdf",
    *,
    world_name: str | None = None,
    robot_name: str | None = None,
    instance: str | None = None,
    external_base: str = "",
) -> bytes:
    """Render UTF-8 XML bytes with the naming option for the chosen target.

    ``external_base`` (SDF only) is the path from the output file's directory to the
    document's, which the URIs of external models are relative to.

    URDF describes one robot: ``instance`` selects it and is required when the
    model has several instances.
    """
    if target == "sdf":
        if robot_name is not None:
            raise TypeError("robot_name is only supported for URDF")
        if instance is not None:
            raise TypeError("instance is only supported for URDF")
        return render_sdf(model, world_name=world_name, external_base=external_base)
    if target == "urdf":
        if world_name is not None:
            raise TypeError("world_name is only supported for SDF")
        if external_base:
            raise TypeError("external_base is only supported for SDF")
        if robot_name is None:
            return render_urdf(model, instance=instance)
        return render_urdf(model, robot_name=robot_name, instance=instance)
    raise ExportError(f"Unknown output format {target!r}")


def build(
    path: str | PathLike[str],
    out: str | PathLike[str],
    *,
    instance: str | None = None,
) -> None:
    """Build to an SDF or URDF path and write any joint-state sidecars."""
    source, output = Path(path), Path(out)
    model = compile(load(source))
    target = output.suffix.lstrip(".").lower()
    if target == "sdf":
        if instance is not None:
            raise TypeError("instance is only supported for URDF")
        xml = render(model, "sdf", external_base=external_base_for(source, output))
    elif target == "urdf":
        selection = select_robot(model, instance)
        instance = selection.instance
        xml = render(model, "urdf", robot_name=output.stem, instance=instance)
    else:
        raise ExportError(f"Unknown output format {target!r}")

    files = {
        output.with_suffix(f".{name}.joint_states.json"): state_bytes(
            inst.initial_joints
        )
        for name, inst in sorted(model.instances.items())
        if inst.initial_joints and (instance is None or name == instance)
    }
    files[output] = xml
    write_artifacts(files, source=source)
