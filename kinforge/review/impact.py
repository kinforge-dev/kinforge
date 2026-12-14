"""Trace which bodies and frames move because of authored changes.

Forward kinematics is the oracle: every body and frame is resolved on both
revisions and reported when its world pose differs. The seed rules only
decide which direct changes (causes) an entity cites. See
docs/review-package.md.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from math import hypot
from types import MappingProxyType
from typing import Literal, Optional

from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.kinematics import Kinematics, forward_kinematics
from kinforge.model.pose import Pose, Transform, Vec3
from kinforge.review.diff import Change, DiffResult, Tolerance, rotation_angle

FORMAT = "kinforge.impact/1"
UNITS = {"m": "metre", "rad": "radian"}

Label = Literal["definition", "placement"]
Status = Literal["moved", "added", "removed"]
EntityKind = Literal["body", "frame"]

# Fields of a template joint that can move its child. Limits cannot.
_JOINT_MOTION = ("origin", "axis", "type", "parent", "child")
_FRAME_MOTION = ("pose", "attached_to")


@dataclass(frozen=True)
class Dependents:
    """What moves when a body moves."""

    bodies: tuple[str, ...]  # strict descendants, parents first
    frames: tuple[str, ...]  # attached to the body or to any descendant


def dependency_index(model: CompiledModel) -> Mapping[str, Dependents]:
    """Map each body to its descendant bodies and attached frames."""
    graph = model.graph()
    attached: dict[str, list[str]] = {}
    for key, frame in model.frames.items():
        attached.setdefault(frame.attached_to, []).append(key)
    index = {}
    for body in model.bodies:
        below = graph.descendants(body)
        frames = [f for b in (body, *below) for f in attached.get(b, [])]
        index[body] = Dependents(tuple(below), tuple(frames))
    return MappingProxyType(index)


@dataclass(frozen=True)
class Delta:
    """World motion of one entity: translation in world axes, angle between
    the two orientations."""

    translation: Vec3  # metres, after minus before
    angle: float  # radians, 0 to pi

    @property
    def distance(self) -> float:
        return hypot(*self.translation)

    def exceeds(self, tol: Tolerance) -> bool:
        return self.distance > tol.length or self.angle > tol.angle


@dataclass(frozen=True)
class Cause:
    """A direct authored change that can move something."""

    id: str
    label: Label
    change: Change

    @property
    def pointer(self) -> Optional[str]:
        return self.change.head_pointer or self.change.base_pointer


@dataclass(frozen=True)
class Impact:
    """One moved, added or removed body or frame, with every cause merged."""

    entity: str
    entity_kind: EntityKind
    instance: Optional[str]
    status: Status
    causes: tuple[str, ...] = ()
    geometry: Optional[Delta] = None  # definitions and placements, same state
    state: Optional[Delta] = None  # initial joint values, same geometry
    local_before: Optional[Pose] = None
    local_after: Optional[Pose] = None


@dataclass(frozen=True)
class ImpactResult:
    impacts: tuple[Impact, ...] = ()
    causes: tuple[Cause, ...] = ()
    notes: tuple[str, ...] = ()
    tolerance: Tolerance = field(default_factory=Tolerance)

    def to_json(self) -> str:
        data = {
            "format": FORMAT,
            "units": UNITS,
            "tolerance": {
                "angle": self.tolerance.angle,
                "length": self.tolerance.length,
            },
            "notes": list(self.notes),
            "causes": [_cause_json(c) for c in self.causes],
            "impacts": [_impact_json(i) for i in self.impacts],
        }
        return json.dumps(data, indent=2, sort_keys=True) + "\n"


def _z(value: float) -> float:
    return value + 0.0  # turns -0.0 into 0.0


def _delta_json(delta: Optional[Delta]) -> Optional[dict[str, object]]:
    if delta is None:
        return None
    return {"angle": _z(delta.angle), "translation": [_z(v) for v in delta.translation]}


def _pose_json(pose: Optional[Pose]) -> Optional[dict[str, object]]:
    if pose is None:
        return None
    return {
        "rpy": None if pose.rpy is None else [_z(v) for v in pose.rpy],
        "xyz": None if pose.xyz is None else [_z(v) for v in pose.xyz],
    }


def _impact_json(impact: Impact) -> dict[str, object]:
    return {
        "causes": list(impact.causes),
        "entity": impact.entity,
        "entity_kind": impact.entity_kind,
        "geometry": _delta_json(impact.geometry),
        "instance": impact.instance,
        "local_after": _pose_json(impact.local_after),
        "local_before": _pose_json(impact.local_before),
        "state": _delta_json(impact.state),
        "status": impact.status,
    }


def _cause_json(cause: Cause) -> dict[str, object]:
    change = cause.change
    return {
        "after": _clean(change.after),
        "base_pointer": change.base_pointer,
        "before": _clean(change.before),
        "id": cause.id,
        "label": cause.label,
        "pointer": cause.pointer,
        "unit": change.unit,
    }


def _clean(value: object) -> object:
    if isinstance(value, float):
        return _z(value)
    if isinstance(value, (tuple, list)):
        return [_clean(v) for v in value]
    return value


def _cause_id(change: Change) -> str:
    if change.field:
        return f"{change.kind}/{change.identity}/{change.field}"
    return f"{change.kind}/{change.identity}#{change.op}"


def _keys(model: CompiledModel, table: str, name: str) -> list[str]:
    """Flattened keys of a template member in every instance."""
    if not model.instances:
        return [name] if name in getattr(model, table) else []
    found = []
    for inst in model.instances:
        key = getattr(model.members_for(inst), table).get(name)
        if key is not None:
            found.append(key)
    return found


def _instance_seeds(change: Change, model: CompiledModel) -> set[str]:
    if change.field.startswith("initial_joints/"):
        return set()  # state changes are attributed from the joint values
    inst = model.instances.get(change.identity)
    seeds = {inst.root_body} if inst is not None else set()
    where = change.head_pointer or change.base_pointer or ""
    source = "/".join(where.split("/")[:3])
    # a repeated placement is several instances, each pointing at its source
    seeds.update(
        i.root_body
        for i in model.instances.values()
        if i.repeat_index is not None and i.source == source
    )
    return seeds


def _joint_seeds(change: Change, model: CompiledModel) -> set[str]:
    if change.op == "change" and change.field.split("/")[0] not in _JOINT_MOTION:
        return set()
    return {model.joints[k].child for k in _keys(model, "joints", change.identity)}


def _frame_seeds(change: Change, model: CompiledModel) -> set[str]:
    if change.op == "change" and change.field.split("/")[0] not in _FRAME_MOTION:
        return set()
    return set(_keys(model, "frames", change.identity))


def _body_seeds(change: Change, model: CompiledModel) -> set[str]:
    if change.op == "change":
        return set()  # mass and geometry do not move anything
    return set(_keys(model, "bodies", change.identity))


def _assembly_seeds(change: Change, model: CompiledModel) -> set[str]:
    return {
        i.root_body for i in model.instances.values() if i.assembly == change.identity
    }


def _component_seeds(change: Change, model: CompiledModel) -> set[str]:
    """A changed component file or pin moves every placement of it."""
    return {
        i.root_body for i in model.instances.values() if i.component == change.identity
    }


_SEEDS = {
    "component": _component_seeds,
    "instance": _instance_seeds,
    "joint": _joint_seeds,
    "frame": _frame_seeds,
    "body": _body_seeds,
    "assembly": _assembly_seeds,
}


def _seeds(change: Change, model: CompiledModel) -> set[str]:
    """Bodies and frames that a direct change moves on one revision."""
    seed = _SEEDS.get(change.kind)
    return seed(change, model) if seed else set()


def _reach(index: Mapping[str, Dependents], seeds: set[str]) -> set[str]:
    reached: set[str] = set()
    for seed in seeds:
        reached.add(seed)
        if seed in index:
            reached.update(index[seed].bodies)
            reached.update(index[seed].frames)
    return reached


def _follow_attachments(model: CompiledModel, reached: set[str]) -> set[str]:
    """Add every instance mated to a port that moved, and what hangs from it.

    An attached instance is its own graph root, so dependency walks never reach
    it from its parent; its pose follows the parent port.
    """
    found = set(reached)
    pending = [
        name for name, inst in model.instances.items() if inst.attached_to is not None
    ]
    grew = True
    while grew:
        grew = False
        for name in list(pending):
            if model.instances[name].attached_to in found:
                members = model.members_for(name)
                found.update(members.bodies.values())
                found.update(members.frames.values())
                pending.remove(name)
                grew = True
    return found


def _owners(model: CompiledModel) -> dict[str, str]:
    owners = {}
    for name in model.instances:
        members = model.members_for(name)
        for table in (members.bodies, members.frames, members.joints):
            for key in table.values():
                owners[key] = name
    return owners


def _delta(before: Transform, after: Transform) -> Delta:
    translation = tuple(
        a - b for a, b in zip(after.translation, before.translation, strict=True)
    )
    x, y, z = translation
    return Delta((x, y, z), rotation_angle(before.rotation, after.rotation))


def _carry_positions(
    base: CompiledModel, head: CompiledModel, positions: Mapping[str, float]
) -> tuple[dict[str, float], list[str], set[str]]:
    """Base positions valid on the head, notes on the others, and their keys."""
    carried: dict[str, float] = {}
    notes = []
    dropped: set[str] = set()
    for key, value in positions.items():
        joint = head.joints.get(key)
        if joint is None:
            continue
        if joint.type != base.joints[key].type:
            notes.append(f"joint {key!r} changed type; head default position used")
            dropped.add(key)
            continue
        try:
            joint.validate_state(value)
        except ValueError:
            notes.append(f"joint {key!r}: base position {value} is invalid on head")
            dropped.add(key)
            continue
        carried[key] = value
    return carried, notes, dropped


def _local(model: CompiledModel, key: str) -> Optional[Pose]:
    frame = model.frames.get(key)
    if frame is not None:
        return frame.pose
    for joint in model.joints.values():
        if joint.child == key:
            return joint.origin
    for inst in model.instances.values():
        if inst.root_body == key:
            return inst.pose
    return None


def _joint_causes(
    head: CompiledModel, key: str, changes: tuple[Change, ...]
) -> set[str]:
    """Changes to the definition or initial value of one qualified joint."""
    found = set()
    for change in changes:
        if change.kind == "joint" and key in _keys(head, "joints", change.identity):
            found.add(_cause_id(change))
        elif (
            change.kind == "instance"
            and change.field.startswith("initial_joints/")
            and change.identity in head.instances
        ):
            local = change.field.split("/", 1)[1]
            if head.members_for(change.identity).joints.get(local) == key:
                found.add(_cause_id(change))
    return found


def _state_causes(
    head: CompiledModel,
    carried: Kinematics,
    own: Kinematics,
    changes: tuple[Change, ...],
    tol: Tolerance,
) -> dict[str, set[str]]:
    """Cause ids for each joint whose default position differs from the base's."""
    wanted = {
        (c.identity, c.field.split("/", 1)[1]): _cause_id(c)
        for c in changes
        if c.kind == "instance" and c.field.startswith("initial_joints/")
    }
    found: dict[str, set[str]] = {}
    for name in head.instances:
        for local, key in head.members_for(name).joints.items():
            gap = abs(own.positions.get(key, 0.0) - carried.positions.get(key, 0.0))
            limit = tol.length if head.joints[key].type == "prismatic" else tol.angle
            if gap > limit and (name, local) in wanted:
                found.setdefault(key, set()).add(wanted[(name, local)])
    return found


def _cite(
    diff: DiffResult,
    base: CompiledModel,
    head: CompiledModel,
    carried: Kinematics,
    own: Kinematics,
    dropped: set[str],
) -> tuple[dict[str, Cause], dict[str, list[str]]]:
    """Every direct change, and for each entity the sorted causes it cites."""
    base_index, head_index = dependency_index(base), dependency_index(head)
    causes: dict[str, Cause] = {}
    reached: dict[str, set[str]] = {}
    for change in diff.changes:
        cid = _cause_id(change)
        label: Label = "placement" if change.kind == "instance" else "definition"
        causes[cid] = Cause(cid, label, change)
        reached[cid] = _follow_attachments(
            base, _reach(base_index, _seeds(change, base))
        ) | _follow_attachments(head, _reach(head_index, _seeds(change, head)))
    state = _state_causes(head, carried, own, diff.changes, diff.tolerance)
    for key in dropped:  # the state change is folded into the geometry delta
        state.setdefault(key, set()).update(_joint_causes(head, key, diff.changes))
    for joint_key, via in state.items():
        below = _follow_attachments(
            head, _reach(head_index, {head.joints[joint_key].child})
        )
        for cid in via:
            reached[cid] |= below
    cites: dict[str, list[str]] = {}
    for cid in sorted(causes):
        for key in reached[cid]:
            cites.setdefault(key, []).append(cid)
    return causes, cites


def analyze(diff: DiffResult) -> ImpactResult:
    """Explain how the changes in ``diff`` move bodies and frames.

    Needs the compiled models that ``compare()`` stores on the result.
    """
    base, head = diff.base, diff.head
    if base is None or head is None:
        raise ValueError("DiffResult carries no compiled models; use compare()")
    tol = diff.tolerance
    base_fk = forward_kinematics(base, mode="default")
    positions, notes, dropped = _carry_positions(base, head, base_fk.positions)
    carried = forward_kinematics(head, mode="default", overrides=positions)
    own = forward_kinematics(head, mode="default")
    causes, cites = _cite(diff, base, head, carried, own, dropped)

    owners = {**_owners(base), **_owners(head)}
    impacts = []
    for key in sorted({*base_fk.world, *own.world}):
        in_base, in_head = key in base_fk.world, key in own.world
        geometry = state = None
        if in_base and in_head:
            geometry = _delta(base_fk.world[key], carried.world[key])
            state = _delta(carried.world[key], own.world[key])
            if not (geometry.exceeds(tol) or state.exceeds(tol)):
                continue
            status: Status = "moved"
        else:
            status = "added" if in_head else "removed"
        model = head if in_head else base
        impacts.append(
            Impact(
                entity=key,
                entity_kind="frame" if key in model.frames else "body",
                instance=owners.get(key),
                status=status,
                causes=tuple(cites.get(key, ())),
                geometry=geometry,
                state=state,
                local_before=_local(base, key) if in_base else None,
                local_after=_local(head, key) if in_head else None,
            )
        )
    return ImpactResult(
        tuple(impacts),
        tuple(causes[cid] for cid in sorted(causes)),
        tuple(sorted(notes)),
        tol,
    )
