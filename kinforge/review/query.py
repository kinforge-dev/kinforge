"""Offline queries over a compiled model: name resolution and state reports."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any, Literal

from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.kinematics import StateMode, forward_kinematics
from kinforge.errors import Diagnostic, KinforgeError
from kinforge.model.pose import Transform

NameKind = Literal["body", "joint", "frame", "pose"]
UNITS = {"angle": "rad", "length": "m"}


def _tables(model: CompiledModel, kind: NameKind) -> list[str]:
    return {
        "body": ["bodies"],
        "joint": ["joints"],
        "frame": ["frames"],
        "pose": ["bodies", "frames"],
    }[kind]


def resolve_name(model: CompiledModel, name: str, kind: NameKind) -> str:
    """Return the flattened key for a qualified key or an unambiguous local name.

    ``kind`` is ``body``, ``joint``, ``frame``, or ``pose`` (body or frame).
    """
    tables = _tables(model, kind)
    for table in tables:
        if name in getattr(model, table):
            return name
    candidates: set[str] = set()
    for inst in model.instances:
        members = model.members_for(inst)
        for table in tables:
            key = getattr(members, table).get(name)
            if key is not None:
                candidates.add(key)
    if len(candidates) == 1:
        return next(iter(candidates))
    if not candidates:
        known = sorted(k for t in tables for k in getattr(model, t))
        raise ValueError(f"Unknown {kind} {name!r}; known: {', '.join(known)}")
    found = tuple(sorted(candidates))
    issue = Diagnostic(
        "",
        "KF207",
        f"Name {name!r} is ambiguous: {', '.join(found)}",
        related=found,
        remedy="Use one of the qualified names.",
    )
    raise KinforgeError(diagnostics=(issue,))


@dataclass(frozen=True)
class PoseReport:
    translation: tuple[float, float, float]
    rotation: tuple[
        tuple[float, float, float],
        tuple[float, float, float],
        tuple[float, float, float],
    ]
    rpy: tuple[float, float, float]

    @classmethod
    def of(cls, transform: Transform) -> PoseReport:
        return cls(transform.translation, transform.rotation, transform.to_rpy())


@dataclass(frozen=True)
class InstanceReport:
    name: str
    assembly: str | None
    namespace: str | None
    root_body: str
    placement: PoseReport
    source: str | None


@dataclass(frozen=True)
class BodyReport:
    name: str
    owner: str | None
    pose: PoseReport
    source: str | None


@dataclass(frozen=True)
class FrameReport:
    name: str
    owner: str | None
    attached_to: str
    pose: PoseReport
    source: str | None


@dataclass(frozen=True)
class JointReport:
    name: str
    owner: str | None
    type: str
    parent: str
    child: str
    lower: float | None
    upper: float | None
    position: float | None
    source: str
    declared_at: str | None


@dataclass(frozen=True)
class InspectReport:
    version: str
    mode: str
    relative_to: str | None
    frame: str | None
    counts: Mapping[str, int]
    instances: tuple[InstanceReport, ...]
    bodies: tuple[BodyReport, ...]
    frames: tuple[FrameReport, ...]
    joints: tuple[JointReport, ...]

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["units"] = dict(UNITS)
        result: dict[str, Any] = _normalize(data)
        return result

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, indent=2, allow_nan=False)


def _normalize(value: Any) -> Any:
    """Turn tuples into lists and drop the sign of zero, as state files do."""
    if isinstance(value, float):
        return abs(value) if value == 0 else value
    if isinstance(value, Mapping):
        return {k: _normalize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_normalize(v) for v in value]
    return value


def _owners(model: CompiledModel) -> dict[tuple[str, str], tuple[str, str | None]]:
    """Map (table, key) to the owning instance and the member's source pointer."""
    owners: dict[tuple[str, str], tuple[str, str | None]] = {}
    for name, inst in model.instances.items():
        members = model.members_for(name)
        for table in ("bodies", "joints", "frames"):
            for key in getattr(members, table).values():
                src = (inst.sources or {}).get(f"{table}/{key}")
                owners[(table, key)] = (name, src)
    return owners


def inspect_model(
    model: CompiledModel,
    *,
    frame: str | None = None,
    relative_to: str | None = None,
    mode: StateMode = "default",
    overrides: Mapping[str, float] | None = None,
) -> InspectReport:
    """Report ownership, joint state and poses without mutating ``model``.

    Names may be local; ``frame`` and ``relative_to`` accept a body or frame and
    ``overrides`` keys are joints. Poses are in world, or in ``relative_to``.
    """
    target = resolve_name(model, frame, "pose") if frame is not None else None
    basis = (
        resolve_name(model, relative_to, "pose") if relative_to is not None else None
    )
    qualified = {
        resolve_name(model, k, "joint"): v for k, v in (overrides or {}).items()
    }
    state = forward_kinematics(model, mode=mode, overrides=qualified)
    owners = _owners(model)

    def own(table: str, key: str) -> tuple[str | None, str | None]:
        return owners.get((table, key), (None, None))

    def pose(key: str) -> PoseReport:
        return PoseReport.of(state.relative(key, basis))

    bodies = tuple(
        BodyReport(k, own("bodies", k)[0], pose(k), own("bodies", k)[1])
        for k in sorted(model.bodies)
        if target is None or k == target
    )
    frames = tuple(
        FrameReport(k, own("frames", k)[0], f.attached_to, pose(k), own("frames", k)[1])
        for k, f in sorted(model.frames.items())
        if target is None or k == target
    )
    joints = tuple(
        JointReport(
            name=k,
            owner=own("joints", k)[0],
            type=j.type,
            parent=j.parent,
            child=j.child,
            lower=j.limits.lower if j.limits else None,
            upper=j.limits.upper if j.limits else None,
            position=state.positions.get(k),
            source=state.sources.get(k, "fixed"),
            declared_at=own("joints", k)[1],
        )
        for k, j in sorted(model.joints.items())
    )
    instances = tuple(
        InstanceReport(
            name=i.name,
            assembly=i.assembly,
            namespace=i.namespace,
            root_body=i.root_body,
            placement=PoseReport.of(Transform.from_pose(i.pose)),
            source=(i.sources or {}).get("instance"),
        )
        for _, i in sorted(model.instances.items())
    )
    counts = {
        "bodies": len(model.bodies),
        "frames": len(model.frames),
        "instances": len(model.instances),
        "joints": len(model.joints),
    }
    return InspectReport(
        state.version, mode, basis, target, counts, instances, bodies, frames, joints
    )
