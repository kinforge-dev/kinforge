from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Literal, Optional, Tuple

from kinforge.model.inertia import Inertial
from kinforge.model.numeric import check_vector
from kinforge.model.pose import Pose

Vec3 = Tuple[float, float, float]


GeometryType = Literal["box", "sphere", "cylinder", "mesh"]


@dataclass(frozen=True)
class Geometry:
    type: GeometryType

    # box
    size: Optional[Vec3] = None

    # sphere / cylinder
    radius: Optional[float] = None
    length: Optional[float] = None

    # mesh
    uri: Optional[str] = None
    scale: Optional[Vec3] = None

    # Where the geometry sits in its link. None means the geometry rule
    # (see ``geometry_origin``); a source that places geometry itself, such as
    # a URDF, sets it.
    origin: Optional[Pose] = None

    def validate(self) -> None:
        check_vector(self.scale, "scale")
        check_vector(self.size, "size")
        if self.origin is not None:
            check_vector(self.origin.xyz, "geometry origin xyz")
            check_vector(self.origin.rpy, "geometry origin rpy")
        if self.size is not None and any(value <= 0 for value in self.size):
            raise ValueError("box dimensions must be positive")
        for field, value in (("radius", self.radius), ("length", self.length)):
            if value is not None and (not isfinite(value) or value <= 0):
                raise ValueError(f"{field} must be finite and positive")
        t = self.type
        if t == "box":
            if self.size is None:
                raise ValueError("Geometry(box) requires size")
        elif t == "sphere":
            if self.radius is None:
                raise ValueError("Geometry(sphere) requires radius")
        elif t == "cylinder":
            if self.radius is None or self.length is None:
                raise ValueError("Geometry(cylinder) requires radius and length")
        elif t == "mesh":
            if not self.uri:
                raise ValueError("Mesh geometry requires uri")


def geometry_origin(geom: Geometry) -> Optional[Vec3]:
    """Offset of a geometry from its link origin, or None when centred.

    One rule for every exporter: boxes, spheres and meshes are centred on the
    link origin. A cylinder starts at the link origin and extends along +Z, so
    its centre is half its length up. This is the default; a geometry that
    carries its own ``origin`` is placed there instead (see
    ``geometry_placement``).
    """
    if geom.type == "cylinder" and geom.length is not None:
        return (0.0, 0.0, geom.length / 2)
    return None


def geometry_placement(geom: Geometry) -> tuple[Vec3, Vec3]:
    """The position and roll-pitch-yaw of a geometry in its link.

    The geometry's own ``origin`` when it has one (omitted parts are zero),
    otherwise the geometry rule with no rotation.
    """
    if geom.origin is not None:
        return geom.origin.xyz or (0.0, 0.0, 0.0), geom.origin.rpy or (0.0, 0.0, 0.0)
    return geometry_origin(geom) or (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)


@dataclass(frozen=True)
class Body:
    """
    Canonical internal rigid body representation.

    Notes:
    - This is NOT the input schema model.
    - Exporters consume this.
    - In v0 we keep geometry simple (one visual + one collision).
    """

    name: str
    mass: Optional[float] = None

    visual: Optional[Geometry] = None
    collision: Optional[Geometry] = None

    # Schema 1.1. Mass properties about the centre of mass; ``mass`` above is
    # kept as authored and, when both are given, must equal ``inertial.mass``.
    inertial: Optional[Inertial] = None

    def validate(self) -> None:
        if self.mass is not None and (not isfinite(self.mass) or self.mass < 0):
            raise ValueError(
                f"Body {self.name!r} mass must be >= 0.0 and finite, got {self.mass}"
            )
        if self.visual is not None:
            self.visual.validate()
        if self.collision is not None:
            self.collision.validate()
        if self.inertial is not None:
            self.inertial.validate()
            if self.mass is not None and self.mass != self.inertial.mass:
                raise ValueError(
                    f"Body {self.name!r} mass {self.mass} differs from "
                    f"inertial mass {self.inertial.mass}"
                )
