"""Local component files: strict definitions, typed parameters, numeric references.

A component is a named, versioned template in its own JSON file. Its model may
hold ``{"param": name, "scale": s, "offset": o}`` in numeric positions; binding
(``kinforge.compiler.components``) replaces them with numbers before the model
is validated. Everything here is data: no expressions, no code, no network.
See docs/design/components.md.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Literal, Mapping, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from kinforge.errors import Diagnostic, SchemaValidationError, pointer
from kinforge.limits import DEFAULT_LIMITS, Limits
from kinforge.parser import expressions
from kinforge.parser.diagnostics import ReferenceIssues, validation_diagnostics

FORMAT = "kinforge.component/1"
NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
VERSION = re.compile(r"^[0-9]+(\.[0-9]+)*$")
PARAMETER_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
PARAMETER_TYPES = ("length", "angle", "integer", "mass", "density", "boolean")
UNITS = {"length": "m", "angle": "rad", "mass": "kg", "density": "kg/m^3"}
_MODEL_KEYS = ("bodies", "joints", "frames")


def file_pointer(file: str, ptr: str) -> str:
    """A pointer into a component file, as ``<relative path>#<RFC 6901 pointer>``."""
    return f"{file}#{ptr}"


def is_number(value: object) -> bool:
    """A finite JSON number; a boolean is never a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def is_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def type_matches(kind: str, value: object) -> bool:
    if kind in ("length", "angle", "mass", "density"):
        return is_number(value)
    if kind == "integer":
        return is_integer(value)
    return isinstance(value, bool)


class ParameterDef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Checked in ComponentFile so an unknown type is reported as KF216.
    type: str
    unit: Optional[str] = None
    default: Optional[Any] = None
    minimum: Optional[Any] = None
    maximum: Optional[Any] = None

    @property
    def has_default(self) -> bool:
        return "default" in self.model_fields_set


class ModelShape(BaseModel):
    """The component's model; field values are validated after substitution."""

    model_config = ConfigDict(extra="forbid")

    bodies: List[Dict[str, Any]] = Field(default_factory=list)
    joints: List[Dict[str, Any]] = Field(default_factory=list)
    frames: List[Dict[str, Any]] = Field(default_factory=list)


class RepeatGroup(BaseModel):
    """Members repeated ``count`` times; ``{index}`` in a name becomes ``0000``.

    ``count`` is an integer or a reference to an ``integer`` parameter and
    ``spacing`` three lengths (numbers or references), all resolved at lowering.
    """

    model_config = ConfigDict(extra="forbid")

    index: str = "i"
    count: Any
    spacing: List[Any] = Field(min_length=3, max_length=3)
    bodies: List[Dict[str, Any]] = Field(default_factory=list)
    joints: List[Dict[str, Any]] = Field(default_factory=list)
    frames: List[Dict[str, Any]] = Field(default_factory=list)

    @property
    def placeholder(self) -> str:
        return "{" + self.index + "}"


# Fields whose text may hold the index placeholder, by member kind.
NAME_FIELDS = {
    "bodies": ("name",),
    "joints": ("name", "parent", "child"),
    "frames": ("name", "attached_to"),
}


class Constraint(BaseModel):
    """A requirement on the bound parameters, checked when a placement binds.

    ``require`` is ``{"op": "ge"|"gt"|"le"|"lt", "args": [a, b]}`` over expressions
    of the same kind; ``message`` says what a violation means for the author.
    """

    model_config = ConfigDict(extra="forbid")

    require: Dict[str, Any]
    message: Optional[str] = None


class ComponentAssembly(BaseModel):
    model_config = ConfigDict(extra="forbid")

    root: str
    bodies: Optional[List[str]] = None
    joints: Optional[List[str]] = None


class ComponentFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["kinforge.component/1"]
    name: str
    version: str
    parameters: Dict[str, ParameterDef] = Field(default_factory=dict)
    model: ModelShape
    repeats: List[RepeatGroup] = Field(default_factory=list)
    constraints: List[Constraint] = Field(default_factory=list)
    assembly: ComponentAssembly
    ports: Dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check(self) -> "ComponentFile":
        issues: list[Diagnostic] = []
        if not NAME.match(self.name):
            issues.append(
                Diagnostic(
                    pointer("name"), "KF103", f"Invalid component name {self.name!r}"
                )
            )
        if not VERSION.match(self.version):
            issues.append(
                Diagnostic(
                    pointer("version"),
                    "KF103",
                    f"Invalid component version {self.version!r}",
                    remedy="Use digits separated by dots, such as '1' or '2.1'.",
                )
            )
        for name, spec in self.parameters.items():
            issues.extend(_declaration_issues(name, spec))
        frames = {f.get("name") for f in self.model.frames}
        patterns = [
            re.compile(
                re.escape(str(f.get("name"))).replace(
                    re.escape(group.placeholder), "[0-9]{4}"
                )
                + "$"
            )
            for group in self.repeats
            for f in group.frames
        ]
        for port, frame in self.ports.items():
            if frame not in frames and not any(p.match(str(frame)) for p in patterns):
                issues.append(
                    Diagnostic(
                        pointer("ports", port),
                        "KF201",
                        f"port {port!r} names unknown frame {frame!r}",
                        related=(pointer("model", "frames"),),
                    )
                )
        issues.extend(_reference_issues(self))
        issues.extend(_repeat_issues(self))
        issues.extend(_constraint_shape_issues(self))
        if issues:
            raise ReferenceIssues(issues)
        return self


def _declaration_issues(name: str, spec: ParameterDef) -> list[Diagnostic]:
    base = ("parameters", name)
    here = pointer(*base)
    issues: list[Diagnostic] = []
    if spec.type not in PARAMETER_TYPES:
        return [
            Diagnostic(
                pointer(*base, "type"),
                "KF216",
                f"parameter {name!r} has unknown type {spec.type!r}",
                remedy=f"Use one of: {', '.join(PARAMETER_TYPES)}.",
            )
        ]
    if not PARAMETER_NAME.match(name):
        issues.append(Diagnostic(here, "KF216", f"Invalid parameter name {name!r}"))
    expected = UNITS.get(spec.type)
    if spec.unit != expected:
        want = f"unit {expected!r}" if expected else "no unit"
        issues.append(
            Diagnostic(
                pointer(*base, "unit"),
                "KF216",
                f"parameter {name!r} of type {spec.type!r} needs {want}, "
                f"got {spec.unit!r}",
                remedy="Parameters use SI units: m, rad, kg and kg/m^3.",
            )
        )
    for field in ("default", "minimum", "maximum"):
        if field not in spec.model_fields_set:
            continue
        value = getattr(spec, field)
        bad_bound = field != "default" and spec.type == "boolean"
        if bad_bound or not type_matches(spec.type, value):
            issues.append(
                Diagnostic(
                    pointer(*base, field),
                    "KF216",
                    f"parameter {name!r} {field} {value!r} is not a valid "
                    f"{spec.type} value",
                )
            )
    low = spec.minimum if "minimum" in spec.model_fields_set else None
    high = spec.maximum if "maximum" in spec.model_fields_set else None
    if (
        low is not None
        and high is not None
        and type_matches(spec.type, low)
        and type_matches(spec.type, high)
        and spec.type != "boolean"
        and low > high
    ):
        issues.append(
            Diagnostic(
                pointer(*base, "minimum"),
                "KF216",
                f"parameter {name!r} minimum {low} exceeds maximum {high}",
                related=(pointer(*base, "maximum"),),
            )
        )
    elif spec.has_default and type_matches(spec.type, spec.default):
        if spec.type != "boolean" and not within(spec, spec.default):
            issues.append(
                Diagnostic(
                    pointer(*base, "default"),
                    "KF214",
                    f"parameter {name!r} default {spec.default} is outside "
                    f"[{low}, {high}]",
                    related=(pointer(*base, "minimum"), pointer(*base, "maximum")),
                )
            )
    return issues


def within(spec: ParameterDef, value: Any) -> bool:
    low = spec.minimum if "minimum" in spec.model_fields_set else None
    high = spec.maximum if "maximum" in spec.model_fields_set else None
    if low is not None and type_matches(spec.type, low) and value < low:
        return False
    if high is not None and type_matches(spec.type, high) and value > high:
        return False
    return True


# --- numeric references -----------------------------------------------------------

_REFERENCE_KEYS = {"param", "scale", "offset"}


def is_reference_candidate(node: object) -> bool:
    """A parameter reference or an expression: anything evaluated at binding."""
    return isinstance(node, dict) and ("param" in node or "op" in node)


_TENSOR = ("ixx", "iyy", "izz", "ixy", "ixz", "iyz")


def position_kind(path: Sequence[str | int], model: Mapping[str, Any]) -> str | None:
    """The kind of a number position (``length``, ``angle``, ``mass`` or ``inertia``).

    ``path`` is relative to the component ``model`` object.
    """

    def pose(rest: Sequence[str | int]) -> str | None:
        if len(rest) >= 1 and rest[0] == "xyz":
            return "length"
        if len(rest) >= 1 and rest[0] == "rpy":
            return "angle"
        return None

    if len(path) < 3 or not isinstance(path[1], int):
        return None
    head, index, rest = path[0], path[1], path[2:]
    if head == "bodies":
        if rest[0] == "mass" and len(rest) == 1:
            return "mass"
        if rest[0] in ("visual", "collision") and len(rest) >= 2:
            return "length" if rest[1] in ("size", "radius", "length") else None
        if rest[0] == "inertial" and len(rest) == 2:
            if rest[1] == "mass":
                return "mass"
            if rest[1] in _TENSOR:
                return "inertia"
        if rest[0] == "inertial" and len(rest) >= 3 and rest[1] == "pose":
            return pose(rest[2:])
        return None
    if head == "joints":
        if rest[0] == "origin":
            return pose(rest[1:])
        if rest[0] == "limits" and len(rest) == 2 and rest[1] in ("lower", "upper"):
            joints = model.get("joints", [])
            kind = joints[index].get("type") if index < len(joints) else None
            return {"prismatic": "length", "revolute": "angle"}.get(str(kind))
        return None
    if head == "frames" and rest[0] == "pose":
        return pose(rest[1:])
    return None


def walk_references(
    model: Mapping[str, Any],
) -> list[tuple[tuple[str | int, ...], Any]]:
    """Every dict with a ``param`` key, in document order, with its model path."""
    found: list[tuple[tuple[str | int, ...], Any]] = []
    stack: list[tuple[tuple[str | int, ...], Any]] = [((), dict(model))]
    while stack:
        path, node = stack.pop()
        if is_reference_candidate(node):
            found.append((path, node))
            continue
        if isinstance(node, dict):
            children = list(node.items())
        elif isinstance(node, list):
            children = list(enumerate(node))
        else:
            continue
        stack.extend(((*path, k), v) for k, v in reversed(children))
    return found


def _reference_issues(comp: ComponentFile) -> list[Diagnostic]:
    model = comp.model.model_dump()
    issues: list[Diagnostic] = []
    for path, node in walk_references(model):
        here = pointer("model", *path)
        problem = reference_problem(node, path, model, comp.parameters)
        if problem:
            issues.append(
                Diagnostic(
                    here,
                    "KF216",
                    problem,
                    related=tuple(
                        pointer("parameters", name)
                        for name in expressions.parameters_in(node)
                        if name in comp.parameters
                    ),
                )
            )
    return issues


def reference_problem(
    node: Mapping[str, Any],
    path: Sequence[str | int],
    model: Mapping[str, Any],
    parameters: Mapping[str, ParameterDef],
) -> str | None:
    kind = position_kind(path, model)
    return _reference_problem(node, kind, "/".join(str(p) for p in path), parameters)


def _reference_problem(
    node: Mapping[str, Any],
    kind: str | None,
    where: str,
    parameters: Mapping[str, ParameterDef],
) -> str | None:
    if expressions.is_expression(node):
        if kind is None:
            return f"an expression is not allowed at this position ({where})"
        return expressions.problem(node, parameters, kind)
    extra = set(node) - _REFERENCE_KEYS
    if extra:
        return (
            f"a parameter reference allows param, scale and offset, not {sorted(extra)}"
        )
    name = node["param"]
    if not isinstance(name, str) or name not in parameters:
        return f"reference to undeclared parameter {name!r}"
    for key in ("scale", "offset"):
        if key in node and not is_number(node[key]):
            return f"reference {key} must be a finite number, got {node[key]!r}"
    declared = parameters[name].type
    if kind is None:
        return f"a parameter reference is not allowed at this position ({where})"
    if declared != kind:
        return (
            f"parameter {name!r} is a {declared} but this position takes "
            f"{expressions.describe(expressions.KINDS[kind])}"
        )
    return None


def _constraint_shape_issues(comp: ComponentFile) -> list[Diagnostic]:
    """A constraint compares two expressions of one kind (KF216 otherwise)."""
    issues: list[Diagnostic] = []
    for i, item in enumerate(comp.constraints):
        here = pointer("constraints", i, "require")
        req = item.require
        message = None
        if set(req) != {"op", "args"} or req.get("op") not in expressions.COMPARISONS:
            message = (
                "a constraint is {'op': one of "
                f"{', '.join(sorted(expressions.COMPARISONS))}, 'args': [a, b]}}"
            )
        elif not isinstance(req["args"], list) or len(req["args"]) != 2:
            message = "a constraint compares exactly two expressions"
        else:
            try:
                kinds = [
                    expressions.result_kind(arg, comp.parameters) for arg in req["args"]
                ]
            except ValueError as exc:
                message = str(exc)
            else:
                if not expressions.compatible(*kinds):
                    message = (
                        f"cannot compare {expressions.describe(kinds[0])} with "
                        f"{expressions.describe(kinds[1])}"
                    )
        if message:
            issues.append(Diagnostic(here, "KF216", message))
    return issues


def _repeat_issues(comp: ComponentFile) -> list[Diagnostic]:
    """Shape of the repeat groups; everything else is checked after expansion."""
    issues: list[Diagnostic] = []

    def bad(ptr: str, message: str, code: str = "KF103") -> None:
        issues.append(Diagnostic(ptr, code, message))

    for n, group in enumerate(comp.repeats):
        here = ("repeats", n)
        if not PARAMETER_NAME.match(group.index):
            bad(pointer(*here, "index"), f"invalid index name {group.index!r}")
        count = group.count
        if isinstance(count, dict):
            if expressions.is_expression(count):
                problem = _reference_problem(count, "integer", "count", comp.parameters)
            else:
                problem = (
                    "a repeat count takes a bare reference, not scale or offset"
                    if set(count) - {"param"}
                    else (
                        _reference_problem(count, "integer", "count", comp.parameters)
                        if "param" in count
                        else "a count is an integer, a {'param': ...} reference or "
                        "an expression"
                    )
                )
            if problem:
                bad(pointer(*here, "count"), problem, "KF216")
        elif not is_integer(count):
            pass  # a literal count is range-checked, with its limit, at lowering
        for axis, item in enumerate(group.spacing):
            if is_reference_candidate(item):
                problem = _reference_problem(item, "length", "spacing", comp.parameters)
                if problem:
                    bad(pointer(*here, "spacing", axis), problem, "KF216")
            elif not is_number(item):
                bad(pointer(*here, "spacing", axis), "spacing must be three numbers")
        pseudo = {k: getattr(group, k) for k in _MODEL_KEYS}
        for path, node in walk_references(pseudo):
            problem = reference_problem(node, path, pseudo, comp.parameters)
            if problem:
                bad(pointer(*here, *path), problem, "KF216")
        for kind in _MODEL_KEYS:
            for m, member in enumerate(getattr(group, kind)):
                for field in NAME_FIELDS[kind]:
                    value = member.get(field)
                    if isinstance(value, str):
                        used = value.count(group.placeholder)
                        if field == "name" and used != 1:
                            bad(
                                pointer(*here, kind, m, field),
                                f"a repeated member's name must contain "
                                f"{group.placeholder} exactly once",
                            )
                    elif field == "name":
                        bad(pointer(*here, kind, m, field), "name must be a string")
    return issues


class SubstitutionError(Exception):
    """An expression failed to evaluate; ``path`` locates it in the model."""

    def __init__(self, path: tuple[str | int, ...], error: expressions.ExprError):
        super().__init__(error.message)
        self.path = path
        self.message = error.message
        self.params = error.params


def substitute(
    model: Mapping[str, Any], values: Mapping[str, float | int | bool]
) -> dict[str, Any]:
    """Copy of ``model`` with every reference and expression replaced by its value.

    A reference is ``value * scale + offset``; an expression is evaluated over the
    bound values. Raises ``SubstitutionError`` at the first expression that divides by
    zero or is not finite.
    """

    def walk(node: Any, path: tuple[str | int, ...]) -> Any:
        if is_reference_candidate(node):
            try:
                return expressions.evaluate(node, values)
            except expressions.ExprError as exc:
                raise SubstitutionError(path, exc) from exc
        if isinstance(node, dict):
            return {k: walk(v, (*path, k)) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v, (*path, i)) for i, v in enumerate(node)]
        return node

    result: dict[str, Any] = walk(dict(model), ())
    return result


# --- loading files -----------------------------------------------------------------


@dataclass(frozen=True)
class LoadedComponent:
    """A component file as read: definition, document-relative path and digest."""

    name: str
    version: str
    path: str  # as declared in the document
    relpath: str  # POSIX path relative to the document directory
    sha256: str
    definition: ComponentFile

    @property
    def key(self) -> str:
        return f"{self.name}@{self.version}"


def _path_problem(declared: str, base: Path) -> tuple[Path | None, str]:
    if (
        not declared
        or declared.startswith(("/", "\\"))
        or ":" in declared
        or "\\" in declared
    ):
        return None, "must be a relative path with '/' separators and no scheme"
    try:
        candidate = (base / PurePosixPath(declared)).resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        # A NUL byte, a name that is too long, a symlink loop.
        return None, f"cannot be resolved ({exc})"
    if not candidate.is_relative_to(base):
        return None, "escapes the directory of the document"
    return candidate, ""


def _is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except (OSError, ValueError):  # a name that is too long, a NUL byte
        return False


def load_components(
    refs: Sequence[Any], base_dir: Path | None, limits: Limits = DEFAULT_LIMITS
) -> dict[tuple[str, str], LoadedComponent]:
    """Read and validate every declared component file once.

    ``refs`` are the document's ``ComponentRef`` entries. Problems are reported
    for all components together, with pointers into the document for the
    declaration and ``<file>#<pointer>`` for the file.
    """
    from kinforge.parser.loader import read_object_with_digest

    if not refs:
        return {}
    if base_dir is None:
        raise SchemaValidationError(
            diagnostics=(
                Diagnostic(
                    pointer("components"),
                    "KF210",
                    "Component files cannot be read without the document's directory",
                    remedy="Load the document with load_document(path), or pass base_dir.",
                ),
            )
        )
    base = base_dir.resolve()
    loaded: dict[tuple[str, str], LoadedComponent] = {}
    issues: list[Diagnostic] = []
    for index, ref in enumerate(refs):
        where = pointer("components", index)
        resolved, problem = _path_problem(ref.path, base)
        if resolved is None:
            issues.append(
                Diagnostic(
                    pointer("components", index, "path"),
                    "KF211",
                    f"component path {ref.path!r} {problem}",
                )
            )
            continue
        relpath = resolved.relative_to(base).as_posix()
        try:
            data, digest = read_object_with_digest(resolved, limits)
        except SchemaValidationError as exc:
            if not _is_file(resolved):
                issues.append(
                    Diagnostic(
                        pointer("components", index, "path"),
                        "KF210",
                        f"component file {ref.path!r} is missing or not a file",
                        related=(where,),
                    )
                )
            else:
                issues.extend(_prefixed(exc.diagnostics, relpath))
            continue
        try:
            definition = ComponentFile.model_validate(data)
        except ValidationError as exc:
            issues.extend(_prefixed(validation_diagnostics(exc), relpath))
            continue
        if (definition.name, definition.version) != (ref.name, ref.version):
            issues.append(
                Diagnostic(
                    where,
                    "KF211",
                    f"{relpath} declares {definition.name}@{definition.version} "
                    f"but the document pins {ref.name}@{ref.version}",
                    related=(file_pointer(relpath, pointer("version")),),
                )
            )
            continue
        loaded[(ref.name, ref.version)] = LoadedComponent(
            ref.name, ref.version, ref.path, relpath, digest, definition
        )
    if issues:
        raise SchemaValidationError(diagnostics=tuple(issues))
    return loaded


def _prefixed(items: Sequence[Diagnostic], relpath: str) -> list[Diagnostic]:
    from dataclasses import replace

    return [
        replace(
            item,
            pointer=file_pointer(relpath, item.pointer),
            related=tuple(file_pointer(relpath, r) for r in item.related),
        )
        for item in items
    ]
