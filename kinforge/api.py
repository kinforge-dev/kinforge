"""Load, compile, and export Kinforge models without using the CLI."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from os import PathLike
from pathlib import Path
from typing import Any, Literal, overload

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
from kinforge.exporters.capabilities import preflight, violations
from kinforge.exporters.sdf import render_sdf
from kinforge.exporters.urdf import _in_scope as _urdf_in_scope
from kinforge.exporters.urdf import render_urdf, select_robot
from kinforge.parser.loader import (
    DocumentAny,
    load_document,
    object_from_bytes,
    object_from_text,
    parse_object,
)
from kinforge.parser.models_v0 import DocumentV0
from kinforge.parser.models_v1 import DocumentV1
from kinforge.parser.models_v1_1 import DocumentV11

__all__ = [
    "BuildResult",
    "CompileError",
    "Diagnostic",
    "ExportError",
    "KinforgeError",
    "SchemaValidationError",
    "build",
    "compile",
    "load",
    "render",
]

Source = str | bytes | PathLike[str] | Mapping[str, Any]


def load(
    source: Source,
    *,
    base_dir: str | PathLike[str] | None = None,
) -> DocumentAny:
    """Validate a version 0.1, 1.0 or 1.1 document from a path, JSON text or a mapping.

    * A ``Path`` or other path-like object, or a ``str`` that does not start with
      ``{``, is a file path.
    * A ``str`` that starts with ``{`` (after whitespace) is JSON text, and
      ``bytes`` are UTF-8 JSON text.
    * A ``Mapping`` is an already decoded document; it is not changed.

    Text and mappings are held to the same size, depth, duplicate-key and schema
    checks as a file, and raise the same ``SchemaValidationError`` diagnostics.
    ``base_dir`` is the folder that the ``components`` paths of a 1.1 document are
    relative to; a file uses its own folder, and text or a mapping with components
    must pass it.
    """
    if isinstance(source, Mapping):
        return parse_object(dict(source), base_dir=base_dir)
    if isinstance(source, bytes):
        return parse_object(object_from_bytes(source), base_dir=base_dir)
    if isinstance(source, str) and source.lstrip().startswith("{"):
        return parse_object(object_from_text(source), base_dir=base_dir)
    return load_document(Path(source))


def compile(document: DocumentAny) -> CompiledModel:
    """Compile a validated document with the compiler for its schema version."""
    if isinstance(document, DocumentV0):
        return compile_v0(document)
    return compile_v1(document)


@overload
def render(
    model: CompiledModel,
    target: Literal["sdf"] = "sdf",
    *,
    world_name: str | None = None,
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
) -> bytes:
    """Render UTF-8 XML bytes with the naming option for the chosen target.

    URDF describes one robot: ``instance`` selects it and is required when the
    model has several instances.
    """
    if target == "sdf":
        if robot_name is not None:
            raise TypeError("robot_name is only supported for URDF")
        if instance is not None:
            raise TypeError("instance is only supported for URDF")
        return render_sdf(model, world_name=world_name)
    if target == "urdf":
        if world_name is not None:
            raise TypeError("world_name is only supported for SDF")
        if robot_name is None:
            return render_urdf(model, instance=instance)
        return render_urdf(model, robot_name=robot_name, instance=instance)
    raise ExportError(f"Unknown output format {target!r}")


@dataclass(frozen=True)
class BuildResult:
    """What ``build`` produced, whether or not it was written.

    ``xml`` is the SDF or URDF document. ``joint_states`` maps an instance name to
    the bytes of its ``joint_states.json`` sidecar, for each instance in the output
    that has initial joint positions. ``diagnostics`` are the capability findings
    for this target (what the format cannot carry over exactly), in a stable
    order. ``instance`` is the instance a URDF robot was built from, else ``None``.
    """

    target: Literal["sdf", "urdf"]
    xml: bytes
    joint_states: Mapping[str, bytes] = field(default_factory=dict)
    diagnostics: tuple[Diagnostic, ...] = ()
    instance: str | None = None
    model: CompiledModel | None = field(default=None, compare=False, repr=False)

    def files(self, out: str | PathLike[str]) -> dict[Path, bytes]:
        """The files ``build`` writes for ``out``: the sidecars first, then ``out``."""
        path = Path(out)
        files = {
            path.with_suffix(f".{name}.joint_states.json"): data
            for name, data in sorted(self.joint_states.items())
        }
        files[path] = self.xml
        return files


def _model(
    source: Source | DocumentAny | CompiledModel, base_dir: Any
) -> CompiledModel:
    if isinstance(source, CompiledModel):
        return source
    if isinstance(source, (DocumentV0, DocumentV1, DocumentV11)):
        return compile(source)
    return compile(load(source, base_dir=base_dir))


def build(
    source: Source | DocumentAny | CompiledModel,
    out: str | PathLike[str] | None = None,
    *,
    target: Literal["sdf", "urdf"] | None = None,
    instance: str | None = None,
    robot_name: str | None = None,
    world_name: str | None = None,
    base_dir: str | PathLike[str] | None = None,
    strict: bool = False,
    allow: Iterable[str] = (),
) -> BuildResult:
    """Build SDF or URDF and return a ``BuildResult``; write files when ``out`` is given.

    ``source`` is anything ``load`` accepts, a loaded document or a compiled
    model. The format is ``target``, or the ``.sdf`` or ``.urdf`` suffix of
    ``out``; with neither it is an error. With ``out``, the XML and any
    ``<stem>.<instance>.joint_states.json`` sidecars are written together and
    atomically, as ``kinforge build`` does. Without ``out`` nothing touches the
    disk and ``robot_name`` defaults to ``"robot"``.

    ``strict`` raises ``ExportError`` before anything is written when the
    capability findings include one that ``allow`` (feature names, see
    ``kinforge check``) does not cover. ``instance`` selects the robot a URDF
    holds and is an error for SDF.
    """
    output = Path(out) if out is not None else None
    suffix = output.suffix.lstrip(".").lower() if output is not None else None
    chosen = target or suffix
    if chosen not in ("sdf", "urdf"):
        raise ExportError(f"Unknown output format {chosen!r}")
    if target is not None and suffix in ("sdf", "urdf") and suffix != target:
        raise ExportError(
            f"Output {output} is {suffix.upper()} but target is {target!r}"
        )
    model = _model(source, base_dir)
    selection = None
    if chosen == "sdf":
        if instance is not None:
            raise TypeError("instance is only supported for URDF")
        if robot_name is not None:
            raise TypeError("robot_name is only supported for URDF")
    else:
        if world_name is not None:
            raise TypeError("world_name is only supported for SDF")
        selection = select_robot(model, instance)
    findings = preflight(model, chosen)  # type: ignore[arg-type]
    if selection is not None:
        findings = _urdf_in_scope(findings, model, selection)
    if strict:
        blocked = violations(findings, allow)
        if blocked:
            raise ExportError(diagnostics=tuple(blocked))
    if selection is None:
        xml = render_sdf(model, world_name=world_name)
    else:
        name = robot_name or (output.stem if output is not None else "robot")
        xml = render_urdf(model, robot_name=name, instance=selection.instance)
    chosen_instance = selection.instance if selection is not None else None
    states = {
        name: state_bytes(inst.initial_joints)
        for name, inst in sorted(model.instances.items())
        if inst.initial_joints and (chosen_instance is None or name == chosen_instance)
    }
    result = BuildResult(
        chosen,  # type: ignore[arg-type]
        xml,
        states,
        tuple(findings),
        chosen_instance,
        model,
    )
    if output is not None:
        guard = (
            Path(source)
            if isinstance(source, (str, PathLike)) and _is_path(source)
            else None
        )
        write_artifacts(result.files(output), source=guard)
    return result


def _is_path(source: object) -> bool:
    return not (isinstance(source, str) and source.lstrip().startswith("{"))
