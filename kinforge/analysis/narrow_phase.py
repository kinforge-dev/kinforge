"""Exact minimum distance between the convex primitives Kinforge supports.

Boxes, spheres and cylinders are placed with the shared geometry rule (boxes
and spheres centred on the link origin, a cylinder starting at the link origin
and extending along +Z) at one kinematic configuration. Distances come from a
pure-Python GJK. Penetration depth comes from EPA. There is no dependency.

Every result describes a *single configuration*. It makes no claim about
motion between configurations or about physical hardware.

Spheres are handled as a point core plus a radius, so sphere queries are
exact. A box and a cylinder are exact as far as floating point goes for
separation. Penetration depth is exact for polytopes. For cylinders the depth
is found by polytope expansion to a tolerance. A result that did not reach the
solver tolerance reports ``exact=False``: an upper bound on a gap, or a lower
bound on a depth.
"""

import json
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from math import hypot, isfinite, sqrt
from typing import Callable, Literal

from kinforge.analysis.bounds import Pair, candidate_pairs, world_bounds
from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.kinematics import Kinematics, StateMode, forward_kinematics
from kinforge.model.body import Geometry
from kinforge.model.pose import Transform, Vec3

DEFAULT_TOLERANCE_M = 1e-9
"""|distance| at or below this counts as touching."""

_CONVENTION = "link-centered-box-sphere-positive-z-cylinder"
Status = Literal["separated", "touching", "penetrating", "unavailable"]
_GJK_ITERATIONS = 1000
_GJK_TOLERANCE = 1e-10
_EPA_ITERATIONS = 400
_EPA_TOLERANCE = 1e-10


# --- small vector helpers ------------------------------------------------------


def _add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _scale(a: Vec3, k: float) -> Vec3:
    return (a[0] * k, a[1] * k, a[2] * k)


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(a: Vec3) -> float:
    return sqrt(_dot(a, a))


def _sign(value: float) -> float:
    return -1.0 if value < 0 else 1.0


# --- convex shapes ---------------------------------------------------------------


@dataclass(frozen=True)
class _Shape:
    """A convex core plus a radius: a sphere is a point with a radius."""

    support: Callable[[Vec3], Vec3]
    radius: float = 0.0
    point: bool = False


def _box(size: Vec3, transform: Transform) -> _Shape:
    center = transform.translation
    axes = tuple(
        transform.apply_direction(e) for e in ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    )
    half = (size[0] / 2, size[1] / 2, size[2] / 2)

    def support(direction: Vec3) -> Vec3:
        point = center
        for axis, h in zip(axes, half, strict=True):
            point = _add(point, _scale(axis, _sign(_dot(axis, direction)) * h))
        return point

    return _Shape(support)


def _sphere(radius: float, transform: Transform) -> _Shape:
    center = transform.translation
    return _Shape(lambda direction: center, radius, True)


def _cylinder(radius: float, length: float, transform: Transform) -> _Shape:
    axis = transform.apply_direction((0, 0, 1))
    # The disk plane is spanned by the link's own X and Y axes. They are exactly
    # orthonormal to the axis, so a rim point is built from them directly and
    # never leaves the cylinder, even for directions that are almost axial.
    u = transform.apply_direction((1, 0, 0))
    v = transform.apply_direction((0, 1, 0))
    half = length / 2
    center = transform.apply_point((0, 0, half))

    def support(direction: Vec3) -> Vec3:
        point = _add(center, _scale(axis, _sign(_dot(direction, axis)) * half))
        du, dv = _dot(direction, u), _dot(direction, v)
        size = hypot(du, dv)
        if size > 0.0:
            point = _add(
                point,
                _add(_scale(u, radius * du / size), _scale(v, radius * dv / size)),
            )
        return point

    return _Shape(support)


# --- GJK -------------------------------------------------------------------------


@dataclass(frozen=True)
class _Vertex:
    """A Minkowski-difference point with the shape points that produced it."""

    point: Vec3
    a: Vec3
    b: Vec3


def _minkowski(a: _Shape, b: _Shape, direction: Vec3) -> _Vertex:
    pa = a.support(direction)
    pb = b.support(_scale(direction, -1.0))
    return _Vertex(_sub(pa, pb), pa, pb)


_Closest = tuple[Vec3, list[int], list[float]]


def _on_segment(a: Vec3, b: Vec3) -> _Closest:
    edge = _sub(b, a)
    length2 = _dot(edge, edge)
    t = 0.0 if length2 < 1e-300 else min(1.0, max(0.0, -_dot(a, edge) / length2))
    point = _add(a, _scale(edge, t))
    if t <= 0.0:
        return a, [0], [1.0]
    if t >= 1.0:
        return b, [1], [1.0]
    return point, [0, 1], [1.0 - t, t]


def _better(best: _Closest | None, found: _Closest, order: list[int]) -> _Closest:
    """Keep the closer point, mapping a subset's local indices to the simplex."""
    mapped: _Closest = (found[0], [order[i] for i in found[1]], found[2])
    if best is None or _norm(mapped[0]) < _norm(best[0]) * (1.0 - 1e-12) - 1e-300:
        return mapped
    return best


def _on_triangle(a: Vec3, b: Vec3, c: Vec3) -> _Closest:
    normal = _cross(_sub(b, a), _sub(c, a))
    area2 = _dot(normal, normal)
    best: _Closest | None = None
    if area2 > 1e-300:
        # Barycentric coordinates of the origin's projection onto the plane.
        wa = _dot(_cross(b, c), normal) / area2
        wb = _dot(_cross(c, a), normal) / area2
        wc = 1.0 - wa - wb
        if wa >= 0 and wb >= 0 and wc >= 0:
            point = _add(_add(_scale(a, wa), _scale(b, wb)), _scale(c, wc))
            best = (point, [0, 1, 2], [wa, wb, wc])
    for order in ([0, 1], [1, 2], [0, 2]):
        pts = [(a, b, c)[i] for i in order]
        best = _better(best, _on_segment(pts[0], pts[1]), order)
    assert best is not None
    return best


def _inside_tetrahedron(p: list[Vec3]) -> bool:
    def volume(a: Vec3, b: Vec3, c: Vec3, d: Vec3) -> float:
        return _dot(_sub(a, d), _cross(_sub(b, d), _sub(c, d)))

    whole = volume(p[0], p[1], p[2], p[3])
    if abs(whole) < 1e-300:
        return False
    origin: Vec3 = (0.0, 0.0, 0.0)
    parts = (
        volume(origin, p[1], p[2], p[3]),
        volume(p[0], origin, p[2], p[3]),
        volume(p[0], p[1], origin, p[3]),
        volume(p[0], p[1], p[2], origin),
    )
    return all(part * whole >= 0 for part in parts)


def _closest(
    simplex: list[_Vertex],
) -> tuple[Vec3, list[_Vertex], list[float]]:
    """Closest point to the origin on the simplex, with the minimal subset."""
    pts = [v.point for v in simplex]
    found: _Closest
    if len(pts) == 1:
        found = (pts[0], [0], [1.0])
    elif len(pts) == 2:
        found = _on_segment(pts[0], pts[1])
    elif len(pts) == 3:
        found = _on_triangle(pts[0], pts[1], pts[2])
    else:
        if _inside_tetrahedron(pts):
            return (0.0, 0.0, 0.0), list(simplex), [0.25] * 4
        best: _Closest | None = None
        for order in ([0, 1, 2], [0, 1, 3], [0, 2, 3], [1, 2, 3]):
            face = _on_triangle(*(pts[i] for i in order))
            best = _better(best, face, order)
        assert best is not None
        found = best
    point, indices, weights = found
    return point, [simplex[i] for i in indices], weights


@dataclass(frozen=True)
class _Gjk:
    distance: float
    overlap: bool
    simplex: tuple[_Vertex, ...]
    witness: tuple[Vec3, Vec3] | None
    converged: bool = True


def _gjk(a: _Shape, b: _Shape) -> _Gjk:
    first = _minkowski(a, b, (1.0, 0.0, 0.0))
    simplex = [first]
    closest = first.point
    weights = [1.0]
    converged = False
    for _ in range(_GJK_ITERATIONS):
        length = _norm(closest)
        if length < 1e-12:
            return _Gjk(0.0, True, tuple(simplex), None)
        new = _minkowski(a, b, _scale(closest, -1.0))
        # Converged when the support point makes no progress toward the origin.
        # (|v|^2 - v.w) / |v| bounds how far |v| is above the true distance.
        if (length * length - _dot(closest, new.point)) / length <= _GJK_TOLERANCE:
            converged = True
            break
        if any(_norm(_sub(new.point, v.point)) < 1e-15 for v in simplex):
            converged = True  # no further progress is possible in floating point
            break
        simplex.append(new)
        closest, simplex, weights = _closest(simplex)
        if len(simplex) == 4:
            return _Gjk(0.0, True, tuple(simplex), None)
    length = _norm(closest)
    if length < 1e-12:
        return _Gjk(0.0, True, tuple(simplex), None)
    wa: Vec3 = (0.0, 0.0, 0.0)
    wb: Vec3 = (0.0, 0.0, 0.0)
    for w, v in zip(weights, simplex, strict=True):
        wa = _add(wa, _scale(v.a, w))
        wb = _add(wb, _scale(v.b, w))
    return _Gjk(length, False, tuple(simplex), (wa, wb), converged)


# --- EPA -------------------------------------------------------------------------

_DIRECTIONS: tuple[Vec3, ...] = (
    (1, 0, 0),
    (0, 1, 0),
    (0, 0, 1),
    (-1, 0, 0),
    (0, -1, 0),
    (0, 0, -1),
    (1, 1, 1),
    (-1, 1, 1),
    (1, -1, 1),
    (1, 1, -1),
    (-1, -1, 1),
    (-1, 1, -1),
    (1, -1, -1),
    (-1, -1, -1),
)


def _initial_polytope(a: _Shape, b: _Shape, seed: tuple[_Vertex, ...]) -> list[Vec3]:
    points = [v.point for v in seed]
    for direction in _DIRECTIONS:
        if len(points) >= 4:
            break
        candidate = _minkowski(a, b, _scale(direction, 1.0)).point
        if all(_norm(_sub(candidate, p)) > 1e-12 for p in points):
            points.append(candidate)
    return points[:4]


def _centroid(points: list[Vec3]) -> Vec3:
    n = len(points)
    return (
        sum(p[0] for p in points) / n,
        sum(p[1] for p in points) / n,
        sum(p[2] for p in points) / n,
    )


def _outward(
    points: list[Vec3], faces: list[tuple[int, int, int]]
) -> list[tuple[int, int, int]]:
    """Wind every face so its normal points away from the polytope's centroid."""
    center = _centroid(points)
    result = []
    for i, j, k in faces:
        normal = _cross(_sub(points[j], points[i]), _sub(points[k], points[i]))
        result.append(
            (i, j, k) if _dot(normal, _sub(points[i], center)) >= 0 else (i, k, j)
        )
    return result


def _epa(
    a: _Shape, b: _Shape, seed: tuple[_Vertex, ...]
) -> tuple[float, bool, Vec3 | None]:
    """Penetration depth of the cores, whether it reached the tolerance, and the
    outward normal of the nearest face of ``a - b``: moving ``b`` along it by the
    depth is the least translation that separates the cores."""
    points = _initial_polytope(a, b, seed)
    if len(points) < 4:
        return 0.0, False, None
    faces = _outward(points, [(0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3)])

    def plane(face: tuple[int, int, int]) -> tuple[Vec3, float]:
        i, j, k = face
        normal = _cross(_sub(points[j], points[i]), _sub(points[k], points[i]))
        length = _norm(normal)
        if length < 1e-300:
            return (0.0, 0.0, 0.0), float("inf")
        unit = _scale(normal, 1.0 / length)
        return unit, _dot(unit, points[i])

    best = 0.0
    best_normal: Vec3 | None = None
    for _ in range(_EPA_ITERATIONS):
        scored = [(plane(face), face) for face in faces]
        (normal, depth), _face = min(scored, key=lambda item: item[0][1])
        best = max(depth, 0.0)
        best_normal = normal
        new = _minkowski(a, b, normal).point
        if _dot(new, normal) - depth <= _EPA_TOLERANCE:
            return best, True, best_normal
        visible = [f for (n_d, f) in scored if _dot(n_d[0], new) - n_d[1] > 1e-14]
        if not visible:
            return best, False, best_normal
        index = len(points)
        points.append(new)
        edges: set[tuple[int, int]] = set()
        for i, j, k in visible:
            edges.update(((i, j), (j, k), (k, i)))
        horizon = [e for e in edges if (e[1], e[0]) not in edges]
        faces = [f for f in faces if f not in visible]
        faces.extend((i, j, index) for i, j in horizon)
        faces = _outward(points, faces)
    return best, False, best_normal


# --- public records ----------------------------------------------------------------


@dataclass(frozen=True)
class DistanceResult:
    """Signed clearance between two bodies at one configuration.

    ``distance_m`` is the gap in metres when separated, near zero when touching
    and ``-depth`` when penetrating. ``exact`` is False when the solver stopped
    before reaching its tolerance: a separated ``distance_m`` is then an upper
    bound on the gap, and a penetrating one a lower bound on the depth (as a
    negative number). ``witness`` holds the closest world points
    on ``a`` and ``b`` for separated shapes. ``direction`` is the unit vector, in
    world coordinates, along which moving ``b`` is the least translation that
    opens the gap: by the shortfall for a separated pair, or by the depth plus
    any required clearance for a penetrating one. It is None where undefined.
    ``unavailable`` is never a pass: ``distance_m`` is None and ``reason`` says why.
    """

    a: str
    b: str
    status: Status
    distance_m: float | None
    tolerance_m: float
    exact: bool = True
    witness: tuple[Vec3, Vec3] | None = None
    reason: str | None = None
    direction: Vec3 | None = None

    def shortfall_m(self, minimum_m: float) -> float | None:
        """How far short of ``minimum_m`` the clearance is (0 when it suffices).

        None when the distance is unavailable, which must not be read as a pass.
        """
        if self.distance_m is None:
            return None
        return max(0.0, minimum_m - self.distance_m)

    def to_json(self) -> str:
        data = asdict(self)
        data["units"] = {"length": "m"}
        data["scope"] = "single configuration"
        return json.dumps(data, sort_keys=True, indent=2, allow_nan=False)


@dataclass(frozen=True)
class DistanceReport:
    """Distances for the broad-phase candidate pairs of one configuration."""

    results: tuple[DistanceResult, ...]
    mode: StateMode
    overrides: tuple[tuple[str, float], ...]
    margin: float
    tolerance_m: float
    geometry_convention: str = _CONVENTION

    def to_json(self) -> str:
        data = asdict(self)
        data["units"] = {"length": "m", "angle": "rad"}
        data["scope"] = "single configuration"
        return json.dumps(data, sort_keys=True, indent=2, allow_nan=False)


def _shape_of(
    model: CompiledModel, body: str, kinematics: Kinematics
) -> tuple[_Shape | None, str | None]:
    record = model.bodies.get(body)
    if record is None:
        return None, f"unknown body {body!r}"
    geometry: Geometry | None = record.collision or record.visual
    if geometry is None:
        return None, f"body {body!r} has no geometry"
    if geometry.scale is not None:
        return None, f"body {body!r} has a scaled primitive, which is unsupported"
    transform = kinematics.world[body]
    if geometry.type == "box" and geometry.size is not None:
        return _box(geometry.size, transform), None
    if geometry.type == "sphere" and geometry.radius is not None:
        return _sphere(geometry.radius, transform), None
    if (
        geometry.type == "cylinder"
        and geometry.radius is not None
        and geometry.length is not None
    ):
        return _cylinder(geometry.radius, geometry.length, transform), None
    return None, f"body {body!r} has unsupported geometry {geometry.type!r}"


@dataclass(frozen=True)
class _Query:
    value: float
    exact: bool
    witness: tuple[Vec3, Vec3] | None
    direction: Vec3 | None


def _query(a: _Shape, b: _Shape) -> _Query:
    core = _gjk(a, b)
    rounding = a.radius + b.radius
    if not core.overlap:
        distance = core.distance - rounding
        witness = core.witness
        direction: Vec3 | None = None
        if witness is not None and core.distance > 1e-12:
            wa, wb = witness
            direction = _scale(_sub(wb, wa), 1.0 / core.distance)
            if rounding > 0:
                witness = (
                    _add(wa, _scale(direction, a.radius)),
                    _sub(wb, _scale(direction, b.radius)),
                )
        return _Query(
            distance, core.converged, witness if distance > 0 else None, direction
        )
    if a.point and b.point:  # concentric spheres: only the radii remain
        return _Query(-rounding, True, None, None)
    depth, exact, normal = _epa(a, b, core.simplex)
    return _Query(-(rounding + depth), exact, None, normal)


def _signed_distance(
    a: _Shape, b: _Shape
) -> tuple[float, bool, tuple[Vec3, Vec3] | None]:
    """Signed distance, whether it is exact, and witness points if separated."""
    query = _query(a, b)
    return query.value, query.exact, query.witness


def distance_between(
    a: str,
    b: str,
    shape_a: _Shape,
    shape_b: _Shape,
    tolerance_m: float = DEFAULT_TOLERANCE_M,
) -> DistanceResult:
    q = _query(shape_a, shape_b)
    value = q.value
    if abs(value) <= tolerance_m:
        return DistanceResult(
            a, b, "touching", value, tolerance_m, q.exact, None, None, q.direction
        )
    if value < 0:
        return DistanceResult(
            a, b, "penetrating", value, tolerance_m, q.exact, None, None, q.direction
        )
    return DistanceResult(
        a, b, "separated", value, tolerance_m, q.exact, q.witness, None, q.direction
    )


def distance(
    model: CompiledModel,
    a: str,
    b: str,
    *,
    mode: StateMode = "default",
    overrides: Mapping[str, float] | None = None,
    kinematics: Kinematics | None = None,
    tolerance_m: float = DEFAULT_TOLERANCE_M,
) -> DistanceResult:
    """Minimum distance between two bodies at one named configuration.

    Collision geometry is used, with a visual fallback like ``world_bounds``.
    Meshes, scaled primitives and bodies without geometry return
    ``unavailable`` rather than a distance.
    """
    if not isfinite(tolerance_m) or tolerance_m < 0:
        raise ValueError("tolerance_m must be finite and nonnegative")
    kin = kinematics or forward_kinematics(model, mode=mode, overrides=overrides)
    shapes = []
    for body in (a, b):
        shape, reason = _shape_of(model, body, kin)
        if shape is None:
            return DistanceResult(
                a, b, "unavailable", None, tolerance_m, False, None, reason
            )
        shapes.append(shape)
    return distance_between(a, b, shapes[0], shapes[1], tolerance_m)


def pair_distances(
    model: CompiledModel,
    *,
    mode: StateMode = "default",
    overrides: Mapping[str, float] | None = None,
    margin: float = 0.0,
    exclude: Iterable[Pair] = (),
    include_connected: bool = False,
    tolerance_m: float = DEFAULT_TOLERANCE_M,
) -> DistanceReport:
    """Run the exact query on the broad-phase candidates within ``margin``.

    A body without a usable bound is not a candidate, so it is not silently
    cleared: inspect ``world_bounds(...).bodies`` for unresolved bodies.
    """
    kinematics = forward_kinematics(model, mode=mode, overrides=overrides)
    report = world_bounds(model, mode=mode, overrides=overrides)
    pairs = candidate_pairs(
        model,
        report.bodies,
        margin=margin,
        exclude=exclude,
        include_connected=include_connected,
    )
    results = tuple(
        distance(model, p.a, p.b, kinematics=kinematics, tolerance_m=tolerance_m)
        for p in pairs
    )
    return DistanceReport(
        results,
        mode,
        tuple(sorted((overrides or {}).items())),
        margin,
        tolerance_m,
    )
