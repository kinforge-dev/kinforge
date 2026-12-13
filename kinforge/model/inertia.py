"""Inertia tensors in kg·m² with masses in kilograms and lengths in meters."""

from fractions import Fraction
from math import isfinite

from kinforge.model.numeric import check_vector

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


def is_valid_inertia(tensor: InertiaTensor) -> bool:
    """Check finite symmetry, positive definiteness and principal-moment bounds."""
    if len(tensor) != 3 or any(len(row) != 3 for row in tensor):
        return False
    if any(not isfinite(value) for row in tensor for value in row):
        return False
    (xx, xy, xz), (yx, yy, yz), (zx, zy, zz) = tensor
    if (xy, xz, yz) != (yx, zx, zy):
        return False

    # Exact arithmetic keeps minor tests reliable near zero and at extreme scales.
    a, b, c, d, e, f = map(Fraction, (xx, yy, zz, xy, xz, yz))
    if a <= 0 or a * b <= d * d or _determinant(a, b, c, d, e, f) <= 0:
        return False

    # The triangle inequalities hold iff trace(I)/2 * Id - I is positive
    # semidefinite. All principal minors must then be nonnegative.
    half_trace = (a + b + c) / 2
    a, b, c = half_trace - a, half_trace - b, half_trace - c
    return (
        min(a, b, c) >= 0
        and a * b >= d * d
        and a * c >= e * e
        and b * c >= f * f
        and _determinant(a, b, c, -d, -e, -f) >= 0
    )
