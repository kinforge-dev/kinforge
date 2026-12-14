"""Explain initial overlaps and clearance failures per component.

``explain_overlaps`` runs the narrow-phase distance on the broad-phase
candidates of one named configuration and groups every pair that violates a
required clearance by the owning instances. Each finding names both bodies
with their owning instance, local body name and source pointers (the template
body and the placement), reports the penetration or the shortfall against the
requirement, and gives the smallest translation of the second body that
restores the clearance.

Pairs that were *not* checked stay visible with their reason: explicit
exclusions, jointed or rigidly connected links, bodies without usable
geometry, and pairs the narrow phase could not answer. The answer describes a
single configuration. It says nothing about motion between configurations.
"""

import json
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from math import isfinite
from typing import Literal

from kinforge.analysis.bounds import (
    Pair,
    UnresolvedReason,
    _rigid_groups,
    candidate_pairs,
    world_bounds,
)
from kinforge.analysis.narrow_phase import DEFAULT_TOLERANCE_M, distance
from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.kinematics import StateMode, forward_kinematics
from kinforge.model.pose import Vec3

FindingKind = Literal["penetration", "contact", "too_close"]
NotCheckedReason = Literal[
    "explicit_exclusion",
    "adjacent_link",
    "rigid_group",
    "no_geometry",
    "mesh",
    "primitive_scale",
    "unavailable",
]


@dataclass(frozen=True)
class Side:
    """One body of a pair, tied back to its owner and source locations."""

    body: str
    instance: str | None
    assembly: str | None
    local_name: str | None
    body_pointer: str | None
    placement_pointer: str | None


@dataclass(frozen=True)
class Suggestion:
    """Translate ``body`` by ``translation_m`` (world frame) to restore the gap.

    Moving either body of a pair works, so a finding offers both: ``b`` by the
    translation, or ``a`` by its negative. ``placement_pointer`` is the
    placement to edit. It is None when both bodies belong to the same instance,
    where the fix is inside the assembly itself.
    """

    body: str
    translation_m: Vec3
    placement_pointer: str | None


@dataclass(frozen=True)
class Finding:
    """One pair closer than required, with its measurement and a repair."""

    a: Side
    b: Side
    kind: FindingKind
    distance_m: float
    required_m: float
    shortfall_m: float
    penetration_m: float | None
    exact: bool
    suggestions: tuple[Suggestion, ...]
    witness: tuple[Vec3, Vec3] | None


@dataclass(frozen=True)
class ComponentGroup:
    """Findings between the same two owning instances (or inside one)."""

    instances: tuple[str | None, str | None]
    assemblies: tuple[str | None, str | None]
    worst_shortfall_m: float
    findings: tuple[Finding, ...]


@dataclass(frozen=True)
class NotChecked:
    """A pair (or a single body) that was not compared, and why."""

    a: str
    b: str | None
    reason: NotCheckedReason
    detail: str


@dataclass(frozen=True)
class OverlapReport:
    """Findings and exclusions for one configuration."""

    groups: tuple[ComponentGroup, ...]
    not_checked: tuple[NotChecked, ...]
    mode: StateMode
    overrides: tuple[tuple[str, float], ...]
    required_m: float
    tolerance_m: float
    checked_pairs: int

    @property
    def findings(self) -> tuple[Finding, ...]:
        return tuple(f for group in self.groups for f in group.findings)

    def to_json(self) -> str:
        data = asdict(self)
        data["units"] = {"length": "m"}
        data["scope"] = "single configuration"
        return json.dumps(data, sort_keys=True, indent=2, allow_nan=False)


def _owners(model: CompiledModel) -> dict[str, tuple[str, str]]:
    """Qualified body key -> (instance name, local body name)."""
    owners: dict[str, tuple[str, str]] = {}
    for name in sorted(model.instances):
        for local, key in model.members_for(name).bodies.items():
            owners[key] = (name, local)
    return owners


def _side(
    model: CompiledModel, owners: Mapping[str, tuple[str, str]], key: str
) -> Side:
    owner = owners.get(key)
    if owner is None:
        return Side(key, None, None, None, None, None)
    instance, local = owner
    inst = model.instances[instance]
    sources = inst.sources or {}
    return Side(
        key,
        instance,
        inst.assembly,
        local,
        sources.get(f"bodies/{key}"),
        sources.get("instance"),
    )


def _pair(a: str, b: str) -> Pair:
    return (a, b) if a < b else (b, a)


def _structural(model: CompiledModel, bodies: Iterable[str]) -> list[NotChecked]:
    """Pairs the broad phase skips by default: jointed or rigidly connected."""
    known = set(bodies)
    result: dict[Pair, NotChecked] = {}
    groups = _rigid_groups(model)
    for joint in model.joints.values():
        if joint.parent in known and joint.child in known:
            a, b = _pair(joint.parent, joint.child)
            result[(a, b)] = NotChecked(
                a, b, "adjacent_link", f"linked by joint {joint.name!r}"
            )
    members: dict[str, list[str]] = {}
    for body, root in groups.items():
        if body in known:
            members.setdefault(root, []).append(body)
    for group in members.values():
        group.sort()
        for i, first in enumerate(group):
            for second in group[i + 1 :]:
                result.setdefault(
                    (first, second),
                    NotChecked(
                        first, second, "rigid_group", "connected by fixed joints"
                    ),
                )
    return list(result.values())


def explain_overlaps(
    model: CompiledModel,
    *,
    mode: StateMode = "default",
    overrides: Mapping[str, float] | None = None,
    required_clearance_m: float = 0.0,
    exclude: Iterable[tuple[str, str, str]] = (),
    include_connected: bool = False,
    tolerance_m: float = DEFAULT_TOLERANCE_M,
) -> OverlapReport:
    """Find pairs closer than ``required_clearance_m`` and explain each one.

    ``exclude`` holds ``(body_a, body_b, reason)`` entries. A reason is
    mandatory: an excluded pair is reported as not checked, never dropped, and
    every other overlap stays visible. With the default requirement of zero a
    pair is reported only when it penetrates. Touching is allowed.
    """
    if not isfinite(required_clearance_m) or required_clearance_m < 0:
        raise ValueError("required_clearance_m must be finite and nonnegative")
    exclusions: dict[Pair, str] = {}
    for a, b, reason in exclude:
        if a not in model.bodies or b not in model.bodies:
            raise ValueError(f"Cannot exclude unknown bodies {a!r}, {b!r}")
        if not str(reason).strip():
            raise ValueError(f"Exclusion of {a!r} and {b!r} needs a reason")
        exclusions[_pair(a, b)] = str(reason)

    kinematics = forward_kinematics(model, mode=mode, overrides=overrides)
    bounds = world_bounds(model, mode=mode, overrides=overrides)
    candidates = candidate_pairs(
        model,
        bounds.bodies,
        margin=required_clearance_m,
        exclude=exclusions,
        include_connected=include_connected,
    )
    owners = _owners(model)

    not_checked: dict[tuple[str, str | None], NotChecked] = {}
    for body in bounds.bodies:
        if body.bounds is None:
            why: UnresolvedReason = body.reason or "no_geometry"
            detail = {
                "mesh": f"mesh geometry {body.mesh_uri!r} has no exact query",
                "primitive_scale": "scaled primitives are unsupported",
                "no_geometry": "the body has no collision or visual geometry",
            }[why]
            not_checked[(body.body, None)] = NotChecked(body.body, None, why, detail)
    if not include_connected:
        for item in _structural(model, model.bodies):
            not_checked[(item.a, item.b)] = item
    for (a, b), reason_text in exclusions.items():
        not_checked[(a, b)] = NotChecked(a, b, "explicit_exclusion", reason_text)

    findings: list[Finding] = []
    for candidate in candidates:
        result = distance(
            model,
            candidate.a,
            candidate.b,
            kinematics=kinematics,
            tolerance_m=tolerance_m,
        )
        if result.distance_m is None:
            not_checked[(candidate.a, candidate.b)] = NotChecked(
                candidate.a, candidate.b, "unavailable", result.reason or "unavailable"
            )
            continue
        if result.distance_m >= required_clearance_m - tolerance_m:
            continue
        side_a, side_b = (_side(model, owners, k) for k in (candidate.a, candidate.b))
        if result.status == "penetrating":
            kind: FindingKind = "penetration"
        elif result.status == "touching":
            kind = "contact"
        else:
            kind = "too_close"
        shortfall = required_clearance_m - result.distance_m
        suggestions: tuple[Suggestion, ...] = ()
        if result.direction is not None:
            move = tuple(c * shortfall + 0.0 for c in result.direction)
            same = side_a.instance == side_b.instance
            suggestions = (
                Suggestion(
                    candidate.b, move, None if same else side_b.placement_pointer  # type: ignore[arg-type]
                ),
                Suggestion(
                    candidate.a,
                    tuple(0.0 - c for c in move),  # type: ignore[arg-type]
                    None if same else side_a.placement_pointer,
                ),
            )
        findings.append(
            Finding(
                side_a,
                side_b,
                kind,
                result.distance_m,
                required_clearance_m,
                shortfall,
                -result.distance_m if result.distance_m < 0 else None,
                result.exact,
                suggestions,
                result.witness,
            )
        )

    grouped: dict[tuple[str, str], list[Finding]] = {}
    for finding in findings:
        first_name, second_name = sorted(
            (finding.a.instance or "", finding.b.instance or "")
        )
        grouped.setdefault((first_name, second_name), []).append(finding)
    groups = []
    for key in sorted(grouped):
        members = sorted(grouped[key], key=lambda f: (f.a.body, f.b.body))
        names = {m.a.instance: m.a.assembly for m in members}
        names.update({m.b.instance: m.b.assembly for m in members})
        first = key[0] or None
        second = key[1] or None
        groups.append(
            ComponentGroup(
                (first, second),
                (names.get(first), names.get(second)),
                max(m.shortfall_m for m in members),
                tuple(members),
            )
        )
    return OverlapReport(
        tuple(groups),
        tuple(sorted(not_checked.values(), key=lambda n: (n.a, n.b or "", n.reason))),
        mode,
        tuple(sorted((overrides or {}).items())),
        required_clearance_m,
        tolerance_m,
        len(candidates),
    )
