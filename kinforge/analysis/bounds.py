"""World-space primitive bounds and conservative broad-phase candidates."""

import json
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from math import hypot, isfinite
from typing import Literal

from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.kinematics import Kinematics, StateMode, forward_kinematics
from kinforge.model.body import Geometry, geometry_origin
from kinforge.model.pose import Transform, Vec3

_CONVENTION = "link-centered-box-sphere-positive-z-cylinder"
GeometrySource = Literal["collision", "visual"]
GeometryRole = Literal["any", "collision", "visual"]
UnresolvedReason = Literal["mesh", "primitive_scale", "no_geometry"]
Pair = tuple[str, str]


@dataclass(frozen=True)
class AABB:
    """Closed world-space intervals along X, Y and Z."""

    minimum: Vec3
    maximum: Vec3


@dataclass(frozen=True)
class BodyBounds:
    """One body's selected geometry, AABB, and any reason it is unavailable."""

    body: str
    owner: str | None
    source: GeometrySource | None
    bounds: AABB | None
    reason: UnresolvedReason | None = None
    mesh_uri: str | None = None


@dataclass(frozen=True)
class GroupBounds:
    """Union of known bounds and the bodies whose extents remain unknown."""

    bounds: AABB | None
    unresolved: tuple[str, ...]


@dataclass(frozen=True)
class InstanceBounds:
    """World-space aggregate for an instance's member bodies."""

    instance: str
    aggregate: GroupBounds


@dataclass(frozen=True)
class Candidate:
    """A canonical body pair and the lower bound on their separation."""

    a: str
    b: str
    owner_a: str | None
    owner_b: str | None
    lower_bound_gap: float


@dataclass(frozen=True)
class BoundsReport:
    """Deterministic bounds and candidates for one kinematic configuration."""

    bodies: tuple[BodyBounds, ...]
    instances: tuple[InstanceBounds, ...]
    world: GroupBounds
    candidates: tuple[Candidate, ...]
    mode: StateMode
    overrides: tuple[tuple[str, float], ...]
    padding: float
    margin: float
    include_connected: bool
    geometry_convention: str = _CONVENTION
    role: GeometryRole = "any"

    def to_json(self) -> str:
        """Serialize a report with sorted keys and a single units declaration."""
        data = asdict(self)
        data["units"] = {"length": "m", "angle": "rad"}
        return json.dumps(data, sort_keys=True, indent=2, allow_nan=False)


def _nonnegative(value: float, name: str) -> None:
    if not isfinite(value) or value < 0:
        raise ValueError(f"{name} must be finite and nonnegative")


def _primitive_aabb(geometry: Geometry, transform: Transform, padding: float) -> AABB:
    if geometry.origin is not None:
        # The geometry's own placement replaces the geometry rule.
        transform = transform.compose(Transform.from_pose(geometry.origin))
    center = transform.translation
    r0, r1, r2 = transform.rotation
    if geometry.type == "box" and geometry.size is not None:
        x, y, z = geometry.size

        def box_extent(row: Vec3) -> float:
            return abs(row[0]) * (x / 2) + abs(row[1]) * (y / 2) + abs(row[2]) * (z / 2)

        extents = box_extent(r0), box_extent(r1), box_extent(r2)
    elif geometry.type == "sphere" and geometry.radius is not None:
        extents = (geometry.radius, geometry.radius, geometry.radius)
    elif (
        geometry.type == "cylinder"
        and geometry.radius is not None
        and geometry.length is not None
    ):
        half_length = geometry.length / 2
        radius = geometry.radius
        if geometry.origin is None:
            center = transform.apply_point(geometry_origin(geometry) or (0.0, 0.0, 0.0))

        def cylinder_extent(row: Vec3) -> float:
            # The disk projects along the local X and Y coefficients.
            return radius * hypot(row[0], row[1]) + half_length * abs(row[2])

        extents = cylinder_extent(r0), cylinder_extent(r1), cylinder_extent(r2)
    else:
        raise ValueError(f"Expected a supported primitive, got {geometry.type!r}")

    x, y, z = center
    hx, hy, hz = (extent + padding for extent in extents)
    minimum = (x - hx, y - hy, z - hz)
    maximum = (x + hx, y + hy, z + hz)
    if not all(isfinite(value) for value in (*minimum, *maximum)):
        raise ValueError("World-space bound exceeds the finite numeric range")
    return AABB(minimum, maximum)


def _aggregate(bodies: Iterable[BodyBounds]) -> GroupBounds:
    known = []
    unresolved = []
    for body in bodies:
        if body.bounds is not None:
            known.append(body.bounds)
        elif body.reason != "no_geometry":
            unresolved.append(body.body)
    if not known:
        return GroupBounds(None, tuple(unresolved))
    lows = tuple(zip(*(bound.minimum for bound in known), strict=True))
    highs = tuple(zip(*(bound.maximum for bound in known), strict=True))
    return GroupBounds(
        AABB(
            (min(lows[0]), min(lows[1]), min(lows[2])),
            (max(highs[0]), max(highs[1]), max(highs[2])),
        ),
        tuple(unresolved),
    )


def _pair(a: str, b: str) -> Pair:
    return (a, b) if a < b else (b, a)


def _rigid_groups(model: CompiledModel) -> dict[str, str]:
    neighbors: dict[str, list[str]] = {name: [] for name in model.bodies}
    for joint in model.joints.values():
        if joint.type == "fixed":
            neighbors[joint.parent].append(joint.child)
            neighbors[joint.child].append(joint.parent)

    groups: dict[str, str] = {}
    for name in neighbors:
        if name in groups:
            continue
        groups[name] = name
        pending = [name]
        while pending:
            for other in neighbors[pending.pop()]:
                if other not in groups:
                    groups[other] = name
                    pending.append(other)
    return groups


def _axis_gap(a: AABB, b: AABB, axis: int) -> float:
    return max(
        0.0, a.minimum[axis] - b.maximum[axis], b.minimum[axis] - a.maximum[axis]
    )


def candidate_pairs(
    model: CompiledModel,
    bodies: Iterable[BodyBounds],
    *,
    margin: float = 0.0,
    exclude: Iterable[Pair] = (),
    include_connected: bool = False,
) -> tuple[Candidate, ...]:
    """Sweep known bounds and return pairs within the Euclidean AABB gap margin.

    Use bound records from the same compiled model. Explicit exclusions apply
    in either order. By default, adjacent links and fixed-joint groups are
    skipped. Exact interval contacts are included at zero margin.
    """
    _nonnegative(margin, "margin")
    known = [(body, body.bounds) for body in bodies if body.bounds is not None]
    if len(known) < 2:
        return ()

    axis = max(
        range(3),
        key=lambda i: max(bound.maximum[i] for _, bound in known)
        - min(bound.minimum[i] for _, bound in known),
    )
    known.sort(key=lambda item: (item[1].minimum[axis], item[0].body))
    excluded = {_pair(a, b) for a, b in exclude}
    groups = {}
    if not include_connected:
        excluded.update(
            _pair(joint.parent, joint.child) for joint in model.joints.values()
        )
        groups = _rigid_groups(model)

    active: list[tuple[BodyBounds, AABB]] = []
    result = []
    for body, bound in known:
        low = bound.minimum[axis]
        active = [
            (prior, box) for prior, box in active if low - box.maximum[axis] <= margin
        ]
        for prior, box in active:
            pair = _pair(prior.body, body.body)
            if pair[0] == pair[1] or pair in excluded:
                continue
            if groups and groups[pair[0]] == groups[pair[1]]:
                continue
            gap = hypot(
                _axis_gap(box, bound, 0),
                _axis_gap(box, bound, 1),
                _axis_gap(box, bound, 2),
            )
            if gap <= margin:
                first, second = (
                    (prior, body) if prior.body == pair[0] else (body, prior)
                )
                result.append(Candidate(*pair, first.owner, second.owner, gap))
        active.append((body, bound))
    return tuple(sorted(result, key=lambda pair: (pair.a, pair.b)))


def world_bounds(
    model: CompiledModel,
    *,
    mode: StateMode = "default",
    overrides: Mapping[str, float] | None = None,
    padding: float = 0.0,
    margin: float = 0.0,
    exclude: Iterable[Pair] = (),
    include_connected: bool = False,
    role: GeometryRole = "any",
    kinematics: Kinematics | None = None,
) -> BoundsReport:
    """Bound geometry in world space.

    ``role`` chooses the geometry: ``"collision"`` or ``"visual"`` bounds only
    that role (a body without it has no geometry), and the default ``"any"``
    uses collision geometry with a visual fallback, as the narrow phase does.
    Pass ``kinematics`` to reuse a configuration already resolved for the same
    model, mode and overrides.

    Padding expands each known AABB by the given distance on all sides.
    Margin admits candidates within that distance of the padded AABBs.
    Unknown extents remain visible in body and aggregate records.
    """
    _nonnegative(padding, "padding")
    if role not in ("any", "collision", "visual"):
        raise ValueError(f"role must be 'any', 'collision' or 'visual', got {role!r}")
    if kinematics is None:
        kinematics = forward_kinematics(model, mode=mode, overrides=overrides)
    membership = {
        name: sorted(model.members_for(name).bodies.values())
        for name in sorted(model.instances)
    }
    owners = {key: name for name, keys in membership.items() for key in keys}
    bodies = {}
    for key, body in sorted(model.bodies.items()):
        owner = owners.get(key)
        collision = body.collision if role in ("any", "collision") else None
        visual = body.visual if role in ("any", "visual") else None
        geometry = collision or visual
        source: GeometrySource = "collision" if collision is not None else "visual"
        if geometry is None:
            record = BodyBounds(key, owner, None, None, "no_geometry")
        elif geometry.type == "mesh":
            record = BodyBounds(key, owner, source, None, "mesh", geometry.uri)
        elif geometry.scale is not None:
            record = BodyBounds(key, owner, source, None, "primitive_scale")
        else:
            bound = _primitive_aabb(geometry, kinematics.world[key], padding)
            record = BodyBounds(key, owner, source, bound)
        bodies[key] = record

    instances = tuple(
        InstanceBounds(name, _aggregate(bodies[key] for key in keys))
        for name, keys in membership.items()
    )
    return BoundsReport(
        tuple(bodies.values()),
        instances,
        _aggregate(bodies.values()),
        candidate_pairs(
            model,
            bodies.values(),
            margin=margin,
            exclude=exclude,
            include_connected=include_connected,
        ),
        mode,
        tuple(sorted((overrides or {}).items())),
        padding,
        margin,
        include_connected,
        role=role,
    )
