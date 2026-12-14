"""Load, compile, and export Kinforge models without using the CLI."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from logging import getLogger
from os import PathLike
from os.path import relpath
from pathlib import Path
from typing import Any, Literal, overload

from kinforge.assets import bundle_assets, resolve_assets
from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.errors import (
    CompileError,
    Diagnostic,
    ExportError,
    KinforgeError,
    SchemaValidationError,
    render_text,
)
from kinforge.exporters.artifacts import state_bytes, write_artifacts
from kinforge.exporters.capabilities import preflight, violations
from kinforge.exporters.sdf import external_base_for, render_sdf
from kinforge.exporters.urdf import _in_scope as _urdf_in_scope
from kinforge.exporters.urdf import render_urdf, select_robot
from kinforge.limits import DEFAULT_LIMITS, Limits
from kinforge.model.body import Geometry
from kinforge.parser.loader import (
    DocumentAny,
    check_object,
    load_document,
    object_from_bytes,
    object_from_text,
    parse_object,
)
from kinforge.parser.models_v0 import DocumentV0
from kinforge.parser.models_v1 import DocumentV1
from kinforge.parser.models_v1_1 import DocumentV11

logger = getLogger(__name__)

__all__ = [
    "BuildResult",
    "CompileError",
    "Diagnostic",
    "ExportError",
    "KinforgeError",
    "Limits",
    "SchemaValidationError",
    "build",
    "compile",
    "load",
    "loads",
    "render",
]

Source = str | PathLike[str] | Mapping[str, Any]


def load(
    source: Source,
    *,
    base_dir: str | PathLike[str] | None = None,
    limits: Limits = DEFAULT_LIMITS,
) -> DocumentAny:
    """Validate a version 0.1, 1.0 or 1.1 document from a file or a mapping.

    * A ``str`` or path-like object is **always a file path**, whatever its
      characters (a file named ``{arm}.json`` is a path). Use ``loads`` for JSON
      text, as with ``json.load`` and ``json.loads``.
    * A ``Mapping`` is an already decoded document; it is not changed.

    A mapping is validated like a file: the same schema checks and the same
    ``SchemaValidationError`` diagnostics. ``base_dir`` is the folder that the
    ``components`` paths of a 1.1 document are relative to. A file uses its own
    folder, so passing ``base_dir`` with a path is a ``TypeError``; a mapping that
    declares components must pass it. ``limits`` bounds the file size, nesting,
    integer and array sizes (see docs/limits.md); a mapping is held to the array
    bound only, since depth, digits and size belong to text.
    """
    if isinstance(source, Mapping):
        data = dict(source)
        check_object(data, "<mapping>", limits)
        return parse_object(data, base_dir=base_dir, limits=limits)
    if base_dir is not None:
        raise TypeError(
            "base_dir applies to a mapping or text; a file uses its own folder"
        )
    return load_document(Path(source), limits)


def loads(
    text: str | bytes,
    *,
    base_dir: str | PathLike[str] | None = None,
    limits: Limits = DEFAULT_LIMITS,
) -> DocumentAny:
    """Validate a document from JSON text (``str``, or UTF-8 ``bytes``).

    The text gets the same size, nesting, duplicate-key and schema checks as a
    file and raises the same diagnostics, which name their source as ``<text>``
    (or ``<bytes>``) where a file's name would be. ``base_dir`` is the folder that
    the ``components`` paths of a 1.1 document are relative to; text that declares
    components must pass it. ``limits`` is as for ``load``.
    """
    data = (
        object_from_bytes(text, "<bytes>", limits)
        if isinstance(text, bytes)
        else object_from_text(text, "<text>", limits)
    )
    return parse_object(data, base_dir=base_dir, limits=limits)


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


@dataclass(frozen=True)
class BuildResult:
    """What ``build`` produced, whether or not it was written.

    ``xml`` is the SDF or URDF document. ``joint_states`` maps an instance name to
    the bytes of its ``joint_states.json`` sidecar, for each instance in the output
    that has initial joint positions. ``diagnostics`` are the capability findings
    for this target (what the format cannot carry over exactly), in a stable
    order. ``instance`` is the instance a URDF robot was built from, else ``None``.
    ``model`` is the compiled model; it is left out of ``==`` and ``repr`` so that
    two results compare by what they contain (the bytes), not by object identity.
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
    source: Source | DocumentAny | CompiledModel, base_dir: Any, limits: Limits
) -> CompiledModel:
    if isinstance(source, CompiledModel):
        return source
    if isinstance(source, (DocumentV0, DocumentV1, DocumentV11)):
        return compile(source, limits=limits)
    return compile(load(source, base_dir=base_dir, limits=limits), limits=limits)


def _rewrite_meshes(model: CompiledModel, rewrites: Mapping[str, str]) -> CompiledModel:
    def rewritten(geometry: Geometry | None) -> Geometry | None:
        if (
            geometry is not None
            and geometry.type == "mesh"
            and geometry.uri is not None
            and geometry.uri in rewrites
        ):
            return replace(geometry, uri=rewrites[geometry.uri])
        return geometry

    return replace(
        model,
        bodies={
            name: replace(
                body, visual=rewritten(body.visual), collision=rewritten(body.collision)
            )
            for name, body in model.bodies.items()
        },
    )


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
    limits: Limits = DEFAULT_LIMITS,
    bundle: str | PathLike[str] | None = None,
    packages: Mapping[str, Path] | None = None,
) -> BuildResult:
    """Build SDF or URDF and return a ``BuildResult``; write files when ``out`` is given.

    ``source`` is a file path, a decoded mapping, a loaded document or a compiled
    model (for JSON text, pass ``loads(text)``). The format is ``target``, or the
    ``.sdf`` or ``.urdf`` suffix of ``out``; with neither it is an error. With ``out``, the XML and any
    ``<stem>.<instance>.joint_states.json`` sidecars are written together and
    atomically, as ``kinforge build`` does. Without ``out`` nothing touches the
    disk and ``robot_name`` defaults to ``"robot"``.

    ``strict`` raises ``ExportError`` before anything is written when the
    capability findings include one that ``allow`` (feature names, see
    ``kinforge check``) does not cover. ``instance`` selects the robot a URDF
    holds and is an error for SDF. ``limits`` is passed to loading and compiling.
    For file inputs with an output path, mesh findings warn unless strict.
    ``packages`` maps package names to explicit roots. ``bundle`` stages local
    meshes and a manifest with the XML and requires both input and output paths.
    """
    # Load and compile first, so a bad source is reported before a bad format,
    # as it always was.
    model = _model(source, base_dir, limits)
    output = Path(out) if out is not None else None
    suffix = output.suffix.lstrip(".").lower() if output is not None else None
    chosen = target or suffix
    if chosen not in ("sdf", "urdf"):
        raise ExportError(f"Unknown output format {chosen!r}")
    if target is not None and suffix in ("sdf", "urdf") and suffix != target:
        raise ExportError(
            f"Output {output} is {suffix.upper()} but target is {target!r}"
        )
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
    source_path = Path(source) if isinstance(source, (str, PathLike)) else None
    if bundle is not None and (source_path is None or output is None):
        raise ExportError("Bundling requires input and output paths")
    artifacts: dict[Path, bytes] = {}
    render_model = model
    if source_path is not None and output is not None:
        records, diagnostics = resolve_assets(model, source_path, packages=packages)
        if strict and diagnostics:
            raise ExportError(diagnostics=diagnostics)
        if bundle is not None:
            invalid = tuple(
                item for item in diagnostics if item.code in ("KF106", "KF107", "KF108")
            )
            if invalid:
                raise ExportError(diagnostics=invalid)
            bundle_path = Path(bundle)
            paths = bundle_assets(records, bundle_path, artifacts=artifacts)
            rewrites = {
                uri: Path(
                    relpath((bundle_path / path).resolve(), output.parent.resolve())
                ).as_posix()
                for uri, path in paths.items()
            }
            if rewrites:
                render_model = _rewrite_meshes(model, rewrites)
        for diagnostic in diagnostics:
            logger.warning("%s", render_text(replace(diagnostic, severity="warning")))
    findings = preflight(render_model, chosen)  # type: ignore[arg-type]
    if selection is not None:
        findings = _urdf_in_scope(findings, model, selection)
    if strict:
        blocked = violations(findings, allow)
        if blocked:
            raise ExportError(diagnostics=tuple(blocked))
    if selection is None:
        base = ""
        if output is not None and isinstance(source, (str, PathLike)):
            base = external_base_for(Path(source), output)
        xml = render_sdf(render_model, world_name=world_name, external_base=base)
    else:
        name = robot_name or (output.stem if output is not None else "robot")
        xml = render_urdf(render_model, robot_name=name, instance=selection.instance)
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
        outputs = result.files(output)
        if artifacts.keys() & outputs.keys():
            raise ExportError("Build output conflicts with a bundled asset or manifest")
        artifacts.update(outputs)
        write_artifacts(
            artifacts, source=source_path, multiple_directories=bundle is not None
        )
    return result
