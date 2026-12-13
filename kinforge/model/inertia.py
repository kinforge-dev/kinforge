"""Inertia tensors in kg·m² with masses in kilograms and lengths in meters."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from math import isfinite
from typing import TYPE_CHECKING, Optional

from kinforge.model.numeric import check_vector
from kinforge.model.pose import Pose

if TYPE_CHECKING:
    from kinforge.model.body import Body

Vector3 = tuple[float, float, float]
InertiaTensor = tuple[Vector3, Vector3, Vector3]


def _check_positive(**values: float) -> None:
    for name, value in values.items():
        if not isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be finite and positive")


def _diagonal(x: float, y: float, z: float) -> InertiaTensor:
    return ((x, 0.0, 0.0), (0.0, y, 0.0), (0.0, 0.0, z))


def box(mass: float, x: float, y: float, z: float) -> InertiaTensor:
    """Return the centroidal tensor for a box with side lengths in meters."""
    _check_positive(mass=mass, x=x, y=y, z=z)
    factor = mass / 12
    xx, yy, zz = factor * x * x, factor * y * y, factor * z * z
    return _diagonal(yy + zz, xx + zz, xx + yy)


def solid_cylinder_z(mass: float, radius: float, length: float) -> InertiaTensor:
    """Return the centroidal tensor for a cylinder aligned with +Z."""
    _check_positive(mass=mass, radius=radius, length=length)
    radial = mass * radius / 4 * radius
    transverse = radial + mass * length / 12 * length
    return _diagonal(transverse, transverse, 2 * radial)


def solid_sphere(mass: float, radius: float) -> InertiaTensor:
    """Return the centroidal tensor for a sphere with radius in meters."""
    _check_positive(mass=mass, radius=radius)
    moment = 0.4 * mass * radius * radius
    return _diagonal(moment, moment, moment)


def parallel_axis_shift(
    tensor: InertiaTensor, mass: float, offset: Vector3
) -> InertiaTensor:
    """Shift from the centroid to centroid + offset, keeping the axes parallel."""
    _check_positive(mass=mass)
    check_vector(offset, "offset")
    x, y, z = offset
    xx, yy, zz = mass * x * x, mass * y * y, mass * z * z
    xy, xz, yz = mass * x * y, mass * x * z, mass * y * z
    a, b, c = tensor
    return (
        (a[0] + yy + zz, a[1] - xy, a[2] - xz),
        (b[0] - xy, b[1] + xx + zz, b[2] - yz),
        (c[0] - xz, c[1] - yz, c[2] + xx + yy),
    )


def _determinant(
    a: Fraction, b: Fraction, c: Fraction, d: Fraction, e: Fraction, f: Fraction
) -> Fraction:
    """Return the determinant with diagonal a, b, c and off-diagonal d, e, f."""
    return a * (b * c - f * f) - d * (d * c - e * f) + e * (d * f - b * e)


def _psd(
    a: Fraction, b: Fraction, c: Fraction, d: Fraction, e: Fraction, f: Fraction
) -> bool:
    """Positive semidefinite iff every principal minor is nonnegative."""
    return (
        min(a, b, c) >= 0
        and a * b >= d * d
        and a * c >= e * e
        and b * c >= f * f
        and _determinant(a, b, c, d, e, f) >= 0
    )


def is_valid_inertia(tensor: InertiaTensor, *, allow_zero: bool = False) -> bool:
    """Check finite symmetry, definiteness and principal-moment bounds.

    By default the tensor must be positive definite, as for a solid body. With
    ``allow_zero`` it may be positive semidefinite, so a principal moment of
    exactly zero (a thin rod, a point mass) is accepted. The triangle
    inequalities are required either way.
    """
    if len(tensor) != 3 or any(len(row) != 3 for row in tensor):
        return False
    if any(not isfinite(value) for row in tensor for value in row):
        return False
    (xx, xy, xz), (yx, yy, yz), (zx, zy, zz) = tensor
    if (xy, xz, yz) != (yx, zx, zy):
        return False

    # Exact arithmetic keeps minor tests reliable near zero and at extreme scales.
    a, b, c, d, e, f = map(Fraction, (xx, yy, zz, xy, xz, yz))
    if allow_zero:
        if not _psd(a, b, c, d, e, f):
            return False
    elif a <= 0 or a * b <= d * d or _determinant(a, b, c, d, e, f) <= 0:
        return False

    # The triangle inequalities hold iff trace(I)/2 * Id - I is positive
    # semidefinite. All principal minors must then be nonnegative.
    half_trace = (a + b + c) / 2
    a, b, c = half_trace - a, half_trace - b, half_trace - c
    return _psd(a, b, c, -d, -e, -f)


@dataclass(frozen=True)
class Inertial:
    """Mass properties of a body about its centre of mass.

    ``mass`` is in kilograms and the tensor components are in kg*m^2. They are
    expressed in the axes of the centre-of-mass frame ``com``, which is
    relative to the body frame (as in URDF ``<inertial><origin>``). An omitted
    ``com`` is the body frame.
    """

    mass: float
    ixx: float
    iyy: float
    izz: float
    ixy: float = 0.0
    ixz: float = 0.0
    iyz: float = 0.0
    com: Optional[Pose] = None

    def tensor(self) -> InertiaTensor:
        return (
            (self.ixx, self.ixy, self.ixz),
            (self.ixy, self.iyy, self.iyz),
            (self.ixz, self.iyz, self.izz),
        )

    def validate(self) -> None:
        if not isfinite(self.mass) or self.mass <= 0:
            raise ValueError("inertial mass must be finite and positive")
        if self.com is not None:
            check_vector(self.com.xyz, "inertial pose xyz")
            check_vector(self.com.rpy, "inertial pose rpy")
        if not is_valid_inertia(self.tensor(), allow_zero=True):
            raise ValueError(
                "inertia tensor must be finite, symmetric, positive semidefinite "
                "and satisfy the triangle inequalities"
            )


def derive_uniform(body: Body) -> tuple[Inertial, str] | None:
    """Uniform-density inertial of a body's single primitive geometry, or None.

    The geometry is the collision geometry, or the visual one when the body has
    no collision geometry. A mesh, a missing geometry or a body without a
    positive mass gives None. The centre of mass is the geometry centre under
    the geometry-origin rule: a box or sphere is centred on the link origin and
    a cylinder starts there and extends along +Z, so its centre is at
    ``length / 2``. The tensor is about that centre, in the body axes. The
    second item names the geometry used, for example ``"collision box"``.
    """
    role, geometry = (
        ("collision", body.collision) if body.collision else ("visual", body.visual)
    )
    mass = body.mass
    if geometry is None or mass is None or not mass > 0:
        return None
    centre: Vector3 = (0.0, 0.0, 0.0)
    if geometry.type == "box" and geometry.size is not None:
        x, y, z = geometry.size
        tensor = box(mass, x, y, z)
    elif geometry.type == "sphere" and geometry.radius is not None:
        tensor = solid_sphere(mass, geometry.radius)
    elif (
        geometry.type == "cylinder"
        and geometry.radius is not None
        and geometry.length is not None
    ):
        tensor = solid_cylinder_z(mass, geometry.radius, geometry.length)
        centre = (0.0, 0.0, geometry.length / 2)
    else:
        return None
    derived = Inertial(
        mass,
        tensor[0][0],
        tensor[1][1],
        tensor[2][2],
        com=Pose(xyz=centre, rpy=None),
    )
    derived.validate()
    return derived, f"{role} {geometry.type}"
