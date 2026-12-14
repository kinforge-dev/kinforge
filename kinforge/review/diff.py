"""Typed semantic diff of authored models. See docs/review-package.md."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from math import atan2, dist, hypot
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel

from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.errors import Diagnostic, KinforgeError, pointer
from kinforge.model.pose import ZERO, Matrix3, Pose, Transform, Vec3
from kinforge.parser.loader import DocumentAny, load_document
from kinforge.parser.models_v0 import DocumentV0

FORMAT = "kinforge.diff/1"
UNITS = {"kg": "kilogram", "m": "metre", "rad": "radian"}
# Declared in a report only when one of its changes uses them (schema 1.1 limits).
EXTRA_UNITS = {
    "N": "newton",
    "N*m": "newton metre",
    "m/s": "metre per second",
    "rad/s": "radian per second",
    "kg/m^3": "kilogram per cubic metre",
    "kg*m^2": "kilogram square metre",
}

Side = Literal["base", "head"]
Op = Literal["add", "remove", "change"]
Value = Any  # None, str, float, or a tuple of those


@dataclass(frozen=True)
class Tolerance:
    """Absolute thresholds. A difference above the threshold is a change."""

    length: float = 1e-9  # metres
    angle: float = 1e-9  # radians
    mass: float = 1e-9  # kilograms
    # Of the larger value: the mass and tensor of an ``inertial``. A tensor
    # component is judged against the largest diagonal moment of either side, so a
    # product of inertia that is zero on one side and rounding noise on the other
    # is not a change.
    relative: float = 1e-9


DEFAULT_TOLERANCE = Tolerance()


@dataclass(frozen=True)
class Change:
    """One authored difference, identified by entity kind, name and field."""

    kind: str
    identity: str
    op: Op
    field: str = ""
    before: Value = None
    after: Value = None
    unit: Optional[str] = None
    base_pointer: Optional[str] = None
    head_pointer: Optional[str] = None

    def sort_key(self) -> tuple[str, str, str, str]:
        return self.kind, self.identity, self.field, self.op


@dataclass(frozen=True)
class DiffResult:
    changes: tuple[Change, ...] = ()
    tolerance: Tolerance = field(default_factory=Tolerance)
    # Read-only references for later analysis. Not compared and never serialized.
    base: Optional[CompiledModel] = field(default=None, compare=False, repr=False)
    head: Optional[CompiledModel] = field(default=None, compare=False, repr=False)

    @property
    def has_changes(self) -> bool:
        return bool(self.changes)

    def _json_payload(self) -> dict[str, Any]:
        return {
            "format": FORMAT,
            "units": {
                **UNITS,
                **{
                    unit: EXTRA_UNITS[unit]
                    for unit in sorted({c.unit for c in self.changes if c.unit})
                    if unit in EXTRA_UNITS
                },
            },
            "tolerance": self._tolerance_json(),
            "changes": [_change_json(c) for c in self.changes],
        }

    def _tolerance_json(self) -> dict[str, float]:
        out = {
            "angle": self.tolerance.angle,
            "length": self.tolerance.length,
            "mass": self.tolerance.mass,
        }
        # Declared only when an inertia change used it, like the extra units.
        if any(c.field.startswith("inertial") for c in self.changes):
            out["relative"] = self.tolerance.relative
        return out

    def to_json(self) -> str:
        return json.dumps(self._json_payload(), indent=2, sort_keys=True) + "\n"


class ComparisonInputError(KinforgeError):
    """One side of a comparison failed to load or compile."""

    def __init__(self, side: Side, diagnostics: tuple[Diagnostic, ...], text: str):
        super().__init__(text, diagnostics=diagnostics)
        self.side = side
        self.args = (f"{side}: {self.args[0]}",)


def _clean(value: Value) -> Value:
    if isinstance(value, float):
        return value + 0.0  # turns -0.0 into 0.0
    if isinstance(value, (tuple, list)):
        return [_clean(v) for v in value]
    return value


def _change_json(change: Change) -> dict[str, Value]:
    return {
        "after": _clean(change.after),
        "base_pointer": change.base_pointer,
        "before": _clean(change.before),
        "field": change.field,
        "head_pointer": change.head_pointer,
        "identity": change.identity,
        "kind": change.kind,
        "op": change.op,
        "unit": change.unit,
    }


def _load(path: str | Path, side: Side) -> tuple[DocumentAny, CompiledModel]:
    try:
        doc = load_document(path)
        if isinstance(doc, DocumentV0):
            model = compile_v0(doc)
        else:
            model = compile_v1(doc)
    except KinforgeError as exc:
        raise ComparisonInputError(side, exc.diagnostics, str(exc)) from exc
    return doc, model


def _pointer(root: Any, parts: Sequence[str | int]) -> str:
    """Point at the deepest authored location along parts."""
    node = root
    found: list[str | int] = []
    for part in parts:
        if isinstance(part, int):
            nxt = node[part] if part < len(node) else None
        elif isinstance(node, dict):
            nxt = node.get(part)
        elif isinstance(node, BaseModel) and part not in node.model_fields_set:
            nxt = None  # filled by a default, never authored
        else:
            nxt = getattr(node, part, None)
        if nxt is None:
            break
        found.append(part)
        node = nxt
    return pointer(*found)


def rotation_angle(a: Matrix3, b: Matrix3) -> float:
    """Angle of the relative rotation a^T b, stable near zero and pi."""
    r = Transform(a).inverse().compose(Transform(b)).rotation
    vee = (r[2][1] - r[1][2], r[0][2] - r[2][0], r[1][0] - r[0][1])
    return atan2(hypot(*vee) / 2, (r[0][0] + r[1][1] + r[2][2] - 1) / 2)


def _rpy(pose: Any) -> Vec3:
    if pose is None or pose.rpy is None:
        return ZERO
    x, y, z = pose.rpy
    return x, y, z


def _differs(a: Value, b: Value, tol: float) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) > tol
    return bool(a != b)


Entity = tuple[tuple[str | int, ...], Any]
Entities = dict[tuple[str, str], Entity]


def _entities(doc: DocumentAny) -> Entities:
    groups: tuple[tuple[str, tuple[str, ...], Sequence[Any]], ...] = (
        ("body", ("model", "bodies"), doc.model.bodies),
        ("joint", ("model", "joints"), doc.model.joints),
        ("frame", ("model", "frames"), doc.model.frames),
        ("assembly", ("assemblies",), doc.assemblies),
        ("instance", ("instances",), doc.instances),
    )
    found: Entities = {}
    for kind, prefix, items in groups:
        for i, item in enumerate(items):
            found[(kind, item.name)] = ((*prefix, i), item)
    for j, ref in enumerate(getattr(doc, "components", ())):  # schema 1.1
        found[("component", f"{ref.name}@{ref.version}")] = (("components", j), ref)
    for k, spec in enumerate(getattr(doc, "external_models", ())):  # schema 1.1
        found[("external", spec.name)] = (("external_models", k), spec)
    return found


class _Compare:
    """Collects the field changes of one matched entity."""

    def __init__(
        self,
        kind: str,
        name: str,
        base: tuple[DocumentAny, tuple[str | int, ...]] | None,
        head: tuple[DocumentAny, tuple[str | int, ...]] | None,
        tol: Tolerance,
        out: list[Change],
    ) -> None:
        self.kind, self.name, self.base, self.head = kind, name, base, head
        self.tol, self.out = tol, out

    def emit(
        self,
        path: tuple[str | int, ...],
        before: Value,
        after: Value,
        unit: Optional[str],
    ) -> None:
        self.out.append(
            Change(
                self.kind,
                self.name,
                "change",
                "/".join(map(str, path)),
                before,
                after,
                unit,
                _pointer(self.base[0], (*self.base[1], *path)) if self.base else None,
                _pointer(self.head[0], (*self.head[1], *path)) if self.head else None,
            )
        )

    def value(
        self,
        path: tuple[str | int, ...],
        before: Value,
        after: Value,
        unit: Optional[str] = None,
        tol: float = 0.0,
    ) -> None:
        if _differs(before, after, tol):
            self.emit(path, before, after, unit)

    def vector(
        self,
        path: tuple[str | int, ...],
        before: Optional[Sequence[float]],
        after: Optional[Sequence[float]],
        unit: Optional[str] = None,
        tol: float = 0.0,
        omitted_is_zero: bool = False,
    ) -> None:
        if omitted_is_zero:
            before = before if before is not None else (0.0, 0.0, 0.0)
            after = after if after is not None else (0.0, 0.0, 0.0)
        if before is None or after is None:
            if before is not after:
                self.emit(
                    path,
                    None if before is None else tuple(before),
                    None if after is None else tuple(after),
                    unit,
                )
            return
        for i, (b, a) in enumerate(zip(before, after, strict=True)):
            self.value((*path, i), b, a, unit, tol)

    def pose(
        self,
        path: tuple[str | int, ...],
        before: Any,
        after: Any,
        *,
        euclidean: bool = False,
    ) -> None:
        bxyz = before.xyz if before is not None else None
        axyz = after.xyz if after is not None else None
        if euclidean:
            bxyz = bxyz if bxyz is not None else ZERO
            axyz = axyz if axyz is not None else ZERO
            if dist(bxyz, axyz) > self.tol.length:
                self.emit((*path, "xyz"), tuple(bxyz), tuple(axyz), "m")
        else:
            self.vector((*path, "xyz"), bxyz, axyz, "m", self.tol.length, True)
        brpy, arpy = _rpy(before), _rpy(after)
        angle = rotation_angle(
            Transform.from_pose(Pose(rpy=brpy)).rotation,
            Transform.from_pose(Pose(rpy=arpy)).rotation,
        )
        if angle > self.tol.angle:
            self.emit((*path, "rpy"), brpy, arpy, "rad")

    def geometry(self, path: tuple[str | int, ...], before: Any, after: Any) -> None:
        if before is None and after is None:
            return
        if before is None or after is None:
            self.emit(
                path,
                None if before is None else before.type,
                None if after is None else after.type,
                None,
            )
            return
        length = self.tol.length
        self.value((*path, "type"), before.type, after.type)
        self.vector((*path, "size"), before.size, after.size, "m", length)
        self.value((*path, "radius"), before.radius, after.radius, "m", length)
        self.value((*path, "length"), before.length, after.length, "m", length)
        self.value((*path, "uri"), before.uri, after.uri)
        self.vector((*path, "scale"), before.scale, after.scale)
        before_origin = getattr(before, "origin", None)
        after_origin = getattr(after, "origin", None)
        if before_origin is not None or after_origin is not None:
            self.pose((*path, "origin"), before_origin, after_origin)


@dataclass(frozen=True)
class _Inertia:
    """The comparable part of an inertial, whether authored or on the model."""

    mass: float
    pose: Any  # an object with xyz and rpy, or None
    tensor: Optional[tuple[float, ...]]  # ixx iyy izz ixy ixz iyz; None when derived
    source: str


_TENSOR = ("ixx", "iyy", "izz", "ixy", "ixz", "iyz")


def _inertia(inertial: Any) -> Optional[_Inertia]:
    """View an authored ``InertialV11`` or a model ``Inertial`` the same way."""
    if inertial is None:
        return None
    if hasattr(inertial, "derive_from"):  # authored, schema 1.1
        tensor = (
            tuple(float(getattr(inertial, n)) for n in _TENSOR)
            if inertial.has_tensor
            else None
        )
        source = "tensor" if tensor is not None else f"from {inertial.derive_from}"
        return _Inertia(inertial.mass, inertial.pose, tensor, source)
    tensor = tuple(float(getattr(inertial, n)) for n in _TENSOR)
    return _Inertia(inertial.mass, inertial.com, tensor, inertial.source)


def _relative_differs(a: float, b: float, scale: float, tol: float) -> bool:
    return abs(a - b) > tol * scale


def _compare_inertial(c: _Compare, b: Any, h: Any) -> None:
    """Mass, centre of mass, tensor and source of a body's inertial.

    Mass and tensor use the relative tolerance; the centre of mass uses the length
    and angle tolerances like any pose. A derived tensor (``from``) has no authored
    numbers to compare, so an edit to its mass or source shows up on those fields
    and an edit to the primitive it follows shows up as a geometry change.
    """
    before, after = _inertia(getattr(b, "inertial", None)), _inertia(
        getattr(h, "inertial", None)
    )
    if before is None and after is None:
        return
    if before is None or after is None:
        c.emit(
            ("inertial",),
            None if before is None else before.source,
            None if after is None else after.source,
            None,
        )
        return
    rel = c.tol.relative
    # A body with both masses must keep them equal, so a change of both is one edit,
    # already reported on the body's own ``mass``.
    covered = (
        getattr(b, "mass", None) == before.mass
        and getattr(h, "mass", None) == after.mass
    )
    if not covered and _relative_differs(
        before.mass, after.mass, max(abs(before.mass), abs(after.mass)), rel
    ):
        c.emit(("inertial", "mass"), before.mass, after.mass, "kg")
    c.pose(("inertial", "pose"), before.pose, after.pose)
    c.value(("inertial", "source"), before.source, after.source)
    if before.tensor is None or after.tensor is None:
        return
    scale = max(abs(v) for v in (*before.tensor[:3], *after.tensor[:3]))
    for name, x, y in zip(_TENSOR, before.tensor, after.tensor, strict=True):
        if _relative_differs(x, y, scale, rel):
            c.emit(("inertial", name), x, y, "kg*m^2")


def _compare_body(c: _Compare, b: Any, h: Any) -> None:
    c.value(("mass",), b.mass, h.mass, "kg", c.tol.mass)
    c.geometry(("visual",), b.visual, h.visual)
    c.geometry(("collision",), b.collision, h.collision)
    _compare_inertial(c, b, h)


def _joint_unit(joint_type: Optional[str]) -> str:
    return "m" if joint_type == "prismatic" else "rad"


def _compare_joint(c: _Compare, b: Any, h: Any, *, euclidean: bool = False) -> None:
    for name in ("type", "parent", "child"):
        c.value((name,), getattr(b, name), getattr(h, name))
    c.pose(("origin",), b.origin, h.origin, euclidean=euclidean)
    c.vector(("axis",), b.axis, h.axis)
    tol = c.tol.length if h.type == "prismatic" else c.tol.angle
    unit = _joint_unit(h.type)
    for bound in ("lower", "upper"):
        before = getattr(b.limits, bound) if b.limits else None
        after = getattr(h.limits, bound) if h.limits else None
        c.value(("limits", bound), before, after, unit, tol)
    rotary = h.type != "prismatic"
    for name, unit in (
        ("effort", "N*m" if rotary else "N"),
        ("velocity", "rad/s" if rotary else "m/s"),
    ):
        before = getattr(b.limits, name, None) if b.limits else None
        after = getattr(h.limits, name, None) if h.limits else None
        c.value(("limits", name), before, after, unit, 1e-9)


def _compare_frame(c: _Compare, b: Any, h: Any) -> None:
    c.value(("attached_to",), b.attached_to, h.attached_to)
    c.pose(("pose",), b.pose, h.pose)


def _compare_assembly(c: _Compare, b: Any, h: Any) -> None:
    c.value(("root",), b.root, h.root)
    for name in ("bodies", "joints"):
        before, after = tuple(sorted(getattr(b, name))), tuple(sorted(getattr(h, name)))
        c.value((name,), before, after)


def _joint_types(doc: DocumentAny) -> dict[str, str]:
    return {j.name: j.type for j in doc.model.joints}


def _digest(doc: DocumentAny, name: str, version: str) -> Optional[str]:
    loaded = getattr(doc, "loaded_components", {}).get((name, version))
    return loaded.sha256 if loaded is not None else None


def _compare_component(c: _Compare, b: Any, h: Any) -> None:
    """Pinned component references: the declared path and the bytes of the file."""
    assert c.base is not None and c.head is not None
    c.value(("path",), b.path, h.path)
    c.value(
        ("sha256",),
        _digest(c.base[0], b.name, b.version),
        _digest(c.head[0], h.name, h.version),
    )


def _external_digest(doc: DocumentAny, name: str) -> Optional[str]:
    """One SHA-256 over every file read for an external model, in the order read."""
    info = getattr(doc, "loaded_externals", {}).get(name)
    if info is None:
        return None
    text = "".join(f"{f.path}:{f.sha256}\n" for f in info.files)
    return hashlib.sha256(text.encode()).hexdigest()


def _compare_external(c: _Compare, b: Any, h: Any) -> None:
    """An external SDF model: where it is, the placement and the bytes of its files."""
    assert c.base is not None and c.head is not None
    c.value(("uri",), b.uri, h.uri)
    c.pose(("pose",), b.pose, h.pose)
    c.value(("anchors",), tuple(sorted(b.anchors)), tuple(sorted(h.anchors)))
    c.value(
        ("sha256",),
        _external_digest(c.base[0], b.name),
        _external_digest(c.head[0], h.name),
    )


def _parameter_kind(doc: DocumentAny, inst: Any, name: str) -> Optional[str]:
    if getattr(inst, "component", None) is None:
        return None
    ref, _, version = inst.component.partition("@")
    loaded = getattr(doc, "loaded_components", {}).get((ref, version))
    spec = loaded.definition.parameters.get(name) if loaded is not None else None
    return spec.type if spec is not None else None


def _compare_parameters(c: _Compare, b: Any, h: Any) -> None:
    assert c.base is not None and c.head is not None
    before, after = dict(getattr(b, "parameters", {})), dict(
        getattr(h, "parameters", {})
    )
    for name in sorted(before.keys() | after.keys()):
        kind = _parameter_kind(c.head[0], h, name) or _parameter_kind(
            c.base[0], b, name
        )
        unit = {"length": "m", "angle": "rad", "mass": "kg", "density": "kg/m^3"}.get(
            str(kind)
        )
        tol = {"length": c.tol.length, "angle": c.tol.angle, "mass": c.tol.mass}.get(
            str(kind), 0.0
        )
        c.value(("parameters", name), before.get(name), after.get(name), unit, tol)


def _compare_repeat(c: _Compare, b: Any, h: Any) -> None:
    c.value(("repeat", "count"), getattr(b, "count", None), getattr(h, "count", None))
    for axis, name in enumerate("xyz"):
        c.value(
            ("repeat", "spacing", name),
            b.spacing[axis] if b is not None else None,
            h.spacing[axis] if h is not None else None,
            "m",
            c.tol.length,
        )


def _compare_attach(c: _Compare, b: Any, h: Any) -> None:
    c.value(
        ("attach", "parent"), getattr(b, "parent", None), getattr(h, "parent", None)
    )
    c.value(("attach", "port"), getattr(b, "port", None), getattr(h, "port", None))
    c.pose(("attach", "mate"), getattr(b, "mate", None), getattr(h, "mate", None))


def _compare_instance(c: _Compare, b: Any, h: Any) -> None:
    c.value(("assembly",), b.assembly, h.assembly)
    c.value(
        ("component",), getattr(b, "component", None), getattr(h, "component", None)
    )
    _compare_parameters(c, b, h)
    c.value(("namespace",), b.namespace, h.namespace)
    c.pose(("pose",), b.pose, h.pose)
    _compare_repeat(c, getattr(b, "repeat", None), getattr(h, "repeat", None))
    _compare_attach(c, getattr(b, "attach", None), getattr(h, "attach", None))
    before = dict(getattr(b, "initial_joints", {}))  # absent in version 0.1
    after = dict(getattr(h, "initial_joints", {}))
    assert c.base is not None and c.head is not None
    types = {**_joint_types(c.base[0]), **_joint_types(c.head[0])}
    for name in sorted(before.keys() | after.keys()):
        is_m = types.get(name) == "prismatic"
        tol = c.tol.length if is_m else c.tol.angle
        c.value(
            ("initial_joints", name),
            before.get(name),
            after.get(name),
            _joint_unit(types.get(name)),
            tol,
        )


_COMPARERS = {
    "body": _compare_body,
    "joint": _compare_joint,
    "frame": _compare_frame,
    "assembly": _compare_assembly,
    "instance": _compare_instance,
    "component": _compare_component,
    "external": _compare_external,
}


def compare_documents(
    base: DocumentAny, head: DocumentAny, tolerance: Tolerance = DEFAULT_TOLERANCE
) -> tuple[Change, ...]:
    """Compare authored fields of two already validated documents."""
    out: list[Change] = []
    if base.version != head.version:
        out.append(
            Change(
                "document",
                "document",
                "change",
                "version",
                base.version,
                head.version,
                None,
                "/version",
                "/version",
            )
        )
    old, new = _entities(base), _entities(head)
    for key in sorted(old.keys() | new.keys()):
        kind, name = key
        if key not in new:
            parts = old[key][0]
            out.append(Change(kind, name, "remove", base_pointer=_pointer(base, parts)))
        elif key not in old:
            parts = new[key][0]
            out.append(Change(kind, name, "add", head_pointer=_pointer(head, parts)))
        else:
            (bparts, bobj), (hparts, hobj) = old[key], new[key]
            cmp = _Compare(kind, name, (base, bparts), (head, hparts), tolerance, out)
            _COMPARERS[kind](cmp, bobj, hobj)
    return tuple(sorted(out, key=Change.sort_key))


def compare(
    base_path: str | Path,
    head_path: str | Path,
    tolerance: Tolerance = DEFAULT_TOLERANCE,
) -> DiffResult:
    """Compare two authored model files by entity identity.

    Raises ComparisonInputError, naming the failing side, when either file
    does not load and compile.
    """
    base, base_model = _load(base_path, "base")
    head, head_model = _load(head_path, "head")
    changes = compare_documents(base, head, tolerance)
    return DiffResult(changes, tolerance, base_model, head_model)


__all__ = [
    "Change",
    "ComparisonInputError",
    "DiffResult",
    "Tolerance",
    "compare",
    "compare_documents",
    "rotation_angle",
]
