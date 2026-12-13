"""Lint checks that measure authored mass and primitive geometry.

Each check yields ``(kind, key, message)`` and every message states the
measured value and the threshold it was compared with. Nothing here reads
meshes, inertia or geometry origins: a mesh has no measurable bounds, so a
check that would need them reports nothing instead of guessing.
"""

from collections.abc import Iterator, Mapping
from math import isclose, pi

from kinforge.compiler.compiled import CompiledModel
from kinforge.model.body import Geometry

Match = tuple[str, str, str]
Options = Mapping[str, float]

DENSITY_OPTIONS: Options = {"min_density": 50.0, "max_density": 25000.0}
EXTENT_OPTIONS: Options = {"max_extent_ratio": 1.5}


def _volume(geometry: Geometry) -> float | None:
    """Volume in m^3 of the unscaled primitive, as both exporters write it."""
    if geometry.type == "box" and geometry.size is not None:
        x, y, z = geometry.size
        return x * y * z
    if geometry.type == "sphere" and geometry.radius is not None:
        return 4.0 / 3.0 * pi * geometry.radius**3
    if geometry.type == "cylinder" and geometry.radius and geometry.length:
        return pi * geometry.radius**2 * geometry.length
    return None


def _extent(geometry: Geometry) -> tuple[float, float, float] | None:
    """Axis-aligned extent in the link frame; a cylinder's axis is Z."""
    if geometry.type == "box" and geometry.size is not None:
        return geometry.size
    if geometry.type == "sphere" and geometry.radius is not None:
        d = 2 * geometry.radius
        return d, d, d
    if geometry.type == "cylinder" and geometry.radius and geometry.length:
        d = 2 * geometry.radius
        return d, d, geometry.length
    return None


def _vec(values: tuple[float, ...]) -> str:
    return "(" + ", ".join(f"{v:.4g}" for v in values) + ")"


def implausible_density(model: CompiledModel, options: Options) -> Iterator[Match]:
    low, high = options["min_density"], options["max_density"]
    for key, body in model.bodies.items():
        mass = body.inertial.mass if body.inertial is not None else body.mass
        if not mass:
            continue  # missing or zero mass has its own rules
        role, geometry = next(
            (
                (name, g)
                for name, g in (("collision", body.collision), ("visual", body.visual))
                if g is not None
            ),
            ("", None),
        )
        volume = _volume(geometry) if geometry is not None else None
        if geometry is None or volume is None:
            continue  # a mesh has no measurable volume
        density = mass / volume
        if not low <= density <= high:
            yield (
                "bodies",
                key,
                f"Body {key!r} has density {density:.4g} kg/m3 "
                f"(mass {mass:g} kg over the {role} {geometry.type} "
                f"volume {volume:.4g} m3), outside the plausible range "
                f"[{low:g}, {high:g}] kg/m3",
            )


def ignored_primitive_scale(model: CompiledModel) -> Iterator[Match]:
    for key, body in model.bodies.items():
        for role, geometry in (("visual", body.visual), ("collision", body.collision)):
            if geometry is None or geometry.type == "mesh" or geometry.scale is None:
                continue
            if all(isclose(c, 1.0) for c in geometry.scale):
                continue
            yield (
                "bodies",
                key,
                f"Body {key!r} {role} {geometry.type} has scale "
                f"{_vec(geometry.scale)}, which SDF and URDF export ignore "
                "(the size is written unscaled); expected no scale or (1, 1, 1)",
            )


def degenerate_mesh_scale(model: CompiledModel) -> Iterator[Match]:
    for key, body in model.bodies.items():
        for role, geometry in (("visual", body.visual), ("collision", body.collision)):
            if geometry is None or geometry.type != "mesh" or geometry.scale is None:
                continue
            bad = [c for c in geometry.scale if c <= 0]
            if bad:
                yield (
                    "bodies",
                    key,
                    f"Body {key!r} {role} mesh has scale {_vec(geometry.scale)}; "
                    f"{'zero collapses' if 0 in bad else 'a negative value mirrors'} "
                    "an axis, expected every component > 0",
                )


def mismatched_visual_collision(
    model: CompiledModel, options: Options
) -> Iterator[Match]:
    limit = options["max_extent_ratio"]
    for key, body in model.bodies.items():
        if body.visual is None or body.collision is None:
            continue
        seen, wanted = _extent(body.visual), _extent(body.collision)
        if seen is None or wanted is None:
            continue  # a mesh has no measurable extent
        ratio = max(max(a / b, b / a) for a, b in zip(seen, wanted, strict=True))
        if ratio > limit:
            yield (
                "bodies",
                key,
                f"Body {key!r} visual {body.visual.type} extent {_vec(seen)} m "
                f"and collision {body.collision.type} extent {_vec(wanted)} m "
                f"differ by a factor of {ratio:.4g}, above the limit {limit:g}",
            )
