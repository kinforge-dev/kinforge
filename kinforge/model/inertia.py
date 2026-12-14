"""Inertia tensors in kg·m² with masses in kilograms and lengths in meters."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from math import isfinite
from typing import TYPE_CHECKING, Literal, Optional

from kinforge.model.numeric import check_vector
from kinforge.model.pose import Pose

if TYPE_CHECKING:
    from kinforge.model.body import Body

Vector3 = tuple[float, float, float]
InertiaTensor = tuple[Vector3, Vector3, Vector3]
Rotation = tuple[Vector3, Vector3, Vector3]
InertialSource = Literal["authored", "computed:collision", "computed:visual"]
SOURCES: tuple[str, ...] = ("authored", "computed:collision", "computed:visual")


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


def rotate_inertia(tensor: InertiaTensor, rotation: Rotation) -> InertiaTensor:
    """Express a tensor in other axes: ``R @ I @ R.T``.

    ``rotation`` maps the tensor's own axes into the new ones, so a tensor
    given in a frame whose orientation is ``R`` relative to the body becomes
    the tensor about the same point in the body's axes.
    """
    r = rotation
    # (R @ I) @ R.T, written out so the result stays exactly symmetric.
    ri = tuple(
        tuple(sum(r[i][k] * tensor[k][j] for k in range(3)) for j in range(3))
        for i in range(3)
    )
    out = tuple(
        tuple(sum(ri[i][k] * r[j][k] for k in range(3)) for j in range(3))
        for i in range(3)
    )
    xy, xz, yz = (
        (out[0][1] + out[1][0]) / 2,
        (out[0][2] + out[2][0]) / 2,
        (out[1][2] + out[2][1]) / 2,
    )
    return (
        (out[0][0], xy, xz),
        (xy, out[1][1], yz),
        (xz, yz, out[2][2]),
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

    ``source`` says where the numbers came from: ``"authored"`` for a tensor the
    author wrote (or a file the reader parsed), ``"computed:collision"`` or
    ``"computed:visual"`` for a uniform-density tensor derived from that
    primitive. A body whose inertia is simply not known has no ``Inertial`` at
    all, so unknown stays distinct from a zero tensor.
    """

    mass: float
    ixx: float
    iyy: float
    izz: float
    ixy: float = 0.0
    ixz: float = 0.0
    iyz: float = 0.0
    com: Optional[Pose] = None
    source: InertialSource = "authored"  # Python only; the 1.1 schema has no such field

    def tensor(self) -> InertiaTensor:
        return (
            (self.ixx, self.ixy, self.ixz),
            (self.ixy, self.iyy, self.iyz),
            (self.ixz, self.iyz, self.izz),
        )

    def tensor_in_body_axes(self) -> InertiaTensor:
        """The tensor about the centre of mass, in the axes of the body frame."""
        from kinforge.model.pose import Transform

        if self.com is None or self.com.rpy is None:
            return self.tensor()
        rotation = Transform.from_pose(Pose(xyz=None, rpy=self.com.rpy)).rotation
        return rotate_inertia(self.tensor(), rotation)

    def validate(self) -> None:
        if self.source not in SOURCES:
            raise ValueError(f"inertial source must be one of {', '.join(SOURCES)}")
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


@dataclass(frozen=True)
class InertialRequest:
    """An ``inertial`` that asks for a tensor derived from a body's primitive.

    It is lowered to an ``Inertial`` once the body's geometry (and its origin)
    is known. See ``derive_for``.
    """

    mass: float
    role: Literal["collision", "visual"]


def derive_for(
    body: Body,
    role: str,
    mass: Optional[float] = None,
    *,
    allow_scale: bool = False,
) -> Inertial:
    """Uniform-density inertial of the body's ``role`` primitive.

    The tensor is about the geometry's centre, in the geometry's own axes, and
    the centre of mass frame is the geometry's placement in the body: its own
    ``origin`` when it has one, otherwise the geometry rule (a box or sphere
    centred on the link origin, a cylinder starting there and extending along
    +Z). Writing the placement as the centre-of-mass pose is exact: the
    exporters write that pose with the tensor, and ``tensor_in_body_axes``
    gives the same tensor in the body's axes. Raises ``ValueError`` saying why
    when the geometry cannot supply a uniform distribution: no geometry in that
    role, a mesh, a scaled primitive, missing dimensions, or no positive mass.
    The exporters ignore ``scale``, so ``allow_scale`` derives from the unscaled
    primitive, which is the shape they write.
    """
    from kinforge.model.body import geometry_placement

    if role not in ("collision", "visual"):
        raise ValueError(f"unknown geometry role {role!r}; use collision or visual")
    geometry = body.collision if role == "collision" else body.visual
    value = body.mass if mass is None else mass
    if geometry is None:
        raise ValueError(f"the body has no {role} geometry to derive from")
    if value is None or not isfinite(value) or not value > 0:
        raise ValueError("a uniform tensor needs a positive mass")
    if geometry.type == "mesh":
        raise ValueError(
            f"the {role} geometry is a mesh, whose mass distribution is unknown"
        )
    scaled = geometry.scale is not None and tuple(geometry.scale) != (1.0, 1.0, 1.0)
    if scaled and not allow_scale:
        raise ValueError(
            f"the {role} {geometry.type} has a scale, which the exporters ignore"
        )
    if geometry.type == "box" and geometry.size is not None:
        x, y, z = geometry.size
        tensor = box(value, x, y, z)
    elif geometry.type == "sphere" and geometry.radius is not None:
        tensor = solid_sphere(value, geometry.radius)
    elif (
        geometry.type == "cylinder"
        and geometry.radius is not None
        and geometry.length is not None
    ):
        tensor = solid_cylinder_z(value, geometry.radius, geometry.length)
    else:
        raise ValueError(f"the {role} {geometry.type} is missing its dimensions")
    xyz, rpy = geometry_placement(geometry)
    derived = Inertial(
        value,
        tensor[0][0],
        tensor[1][1],
        tensor[2][2],
        com=Pose(xyz=xyz, rpy=rpy if any(rpy) else None),
        source="computed:collision" if role == "collision" else "computed:visual",
    )
    derived.validate()
    return derived


def derive_uniform(body: Body) -> tuple[Inertial, str] | None:
    """Uniform-density inertial of a body's single primitive geometry, or None.

    The geometry is the collision geometry, or the visual one when the body has
    no collision geometry; see ``derive_for`` for how it is placed. A mesh, a
    missing geometry or a body without a positive mass gives None. A scaled
    primitive is derived unscaled, because that is the shape the exporters
    write; an explicit ``from`` refuses it instead. The second item names the geometry used, for example
    ``"collision box"``. This is the exporter's fallback for a body that has a
    mass and no ``inertial``; an author asks for the same calculation, with its
    provenance recorded, by writing ``"inertial": {"mass": m, "from": "collision"}``.
    """
    role = "collision" if body.collision else "visual"
    try:
        derived = derive_for(body, role, allow_scale=True)
    except ValueError:
        return None
    geometry = body.collision if role == "collision" else body.visual
    assert geometry is not None
    return derived, f"{role} {geometry.type}"
