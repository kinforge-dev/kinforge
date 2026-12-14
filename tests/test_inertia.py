"""Textbook and physical validity checks for rigid-body inertia."""

import itertools
import math
from collections.abc import Callable

import pytest

from kinforge.model.inertia import (
    InertiaTensor,
    box,
    is_valid_inertia,
    parallel_axis_shift,
    solid_cylinder_z,
    solid_sphere,
)


def assert_tensor(actual: InertiaTensor, expected: InertiaTensor) -> None:
    assert isinstance(actual, tuple)
    for actual_row, expected_row in zip(actual, expected, strict=True):
        assert isinstance(actual_row, tuple)
        assert actual_row == pytest.approx(expected_row, rel=0, abs=1e-12)


def test_box() -> None:
    # At 12 kg the moments are the sums of the two perpendicular squared sides.
    assert_tensor(box(12, 1, 2, 3), ((13, 0, 0), (0, 10, 0), (0, 0, 5)))


def test_solid_cylinder_z() -> None:
    # Ixx = Iyy = (3 + 9)/12 * 2 and Izz = 2/2 for r=1 and length=3.
    assert_tensor(solid_cylinder_z(2, 1, 3), ((2, 0, 0), (0, 2, 0), (0, 0, 1)))


def test_solid_sphere() -> None:
    # Each moment is 2/5 * 2 * 0.5².
    assert_tensor(solid_sphere(2, 0.5), ((0.2, 0, 0), (0, 0.2, 0), (0, 0, 0.2)))


def test_parallel_axis_shift() -> None:
    centroid = box(12, 1, 2, 3)
    expected = ((169, 24, -36), (24, 130, 72), (-36, 72, 65))
    for offset in ((1, -2, 3), (-1, 2, -3)):
        shifted = parallel_axis_shift(centroid, 12, offset)
        assert_tensor(shifted, expected)
        assert is_valid_inertia(shifted)
    assert_tensor(parallel_axis_shift(centroid, 12, (0, 0, 0)), centroid)


@pytest.mark.parametrize(
    "primitive,args",
    [(box, (1, 2, 3, 4)), (solid_cylinder_z, (1, 2, 3)), (solid_sphere, (1, 2))],
)
@pytest.mark.parametrize("invalid", [0, -1, math.inf, -math.inf, math.nan])
def test_primitive_rejects_invalid_inputs(
    primitive: Callable[..., InertiaTensor], args: tuple[int, ...], invalid: float
) -> None:
    for index in range(len(args)):
        with pytest.raises(ValueError, match="finite and positive"):
            primitive(*args[:index], invalid, *args[index + 1 :])


@pytest.mark.parametrize("mass", [0, -1, math.inf, -math.inf, math.nan])
def test_shift_rejects_invalid_mass(mass: float) -> None:
    with pytest.raises(ValueError, match="mass"):
        parallel_axis_shift(solid_sphere(1, 1), mass, (0, 0, 0))


def test_shift_rejects_nonfinite_offset() -> None:
    with pytest.raises(ValueError, match="offset"):
        parallel_axis_shift(solid_sphere(1, 1), 1, (0, math.inf, 0))


def test_primitive_principal_moments_satisfy_triangle_inequality() -> None:
    values = (0.01, 0.5, 1.0, 10.0)
    for mass, x, y, z in itertools.product(values, repeat=4):
        for tensor in (
            box(mass, x, y, z),
            solid_cylinder_z(mass, x, y),
            solid_sphere(mass, x),
        ):
            low, middle, high = sorted(tensor[i][i] for i in range(3))
            assert high <= low + middle
            assert is_valid_inertia(tensor)


@pytest.mark.parametrize(
    "tensor,valid",
    [
        (((2, 1, 0), (1, 2, 0), (0, 0, 2)), True),  # Principal moments 1, 2, 3.
        (((2, 1, 0), (1, 2, 0), (0, 0, 1)), False),  # Principal moments 1, 1, 3.
        (((1, 0, 0), (0, 1, 0), (0, 0, 3)), False),
        (((1, 1, 0), (0, 1, 0), (0, 0, 1)), False),
        (((1, 2, 0), (2, 1, 0), (0, 0, 1)), False),
        (((1, 0, 0), (0, 1, 0), (0, 0, 0)), False),
        (((math.inf, 0, 0), (0, 1, 0), (0, 0, 1)), False),
        (((math.nan, 0, 0), (0, 1, 0), (0, 0, 1)), False),
        (((1e-300, 0, 0), (0, 1e-300, 0), (0, 0, 1e-300)), True),
        (((1e308, 0, 0), (0, 1e308, 0), (0, 0, 1e308)), True),
    ],
)
def test_inertia_validity(tensor: InertiaTensor, valid: bool) -> None:
    assert is_valid_inertia(tensor) is valid


# --- uniform-density tensors for exporters ---------------------------------------


def test_derive_uniform_box_sphere_and_cylinder_by_hand():
    from kinforge.model.body import Body, Geometry
    from kinforge.model.inertia import derive_uniform

    box = derive_uniform(
        Body("b", mass=12.0, collision=Geometry("box", size=(1, 2, 3)))
    )
    assert box[1] == "collision box"
    assert (box[0].ixx, box[0].iyy, box[0].izz) == (13.0, 10.0, 5.0)
    assert box[0].com.xyz == (0.0, 0.0, 0.0)

    sphere = derive_uniform(Body("s", mass=2.0, visual=Geometry("sphere", radius=0.5)))
    assert sphere[1] == "visual sphere"
    assert sphere[0].ixx == sphere[0].iyy == sphere[0].izz == pytest.approx(0.2)

    cyl = derive_uniform(
        Body("c", mass=2.0, collision=Geometry("cylinder", radius=0.1, length=0.6))
    )
    assert cyl[0].izz == pytest.approx(0.01)  # m r^2 / 2
    assert cyl[0].ixx == cyl[0].iyy == pytest.approx(2 * (3 * 0.01 + 0.36) / 12)
    assert cyl[0].com.xyz == (0.0, 0.0, 0.3)  # starts at the origin, centre at L / 2


def test_derive_uniform_refuses_anything_it_cannot_measure():
    from kinforge.model.body import Body, Geometry
    from kinforge.model.inertia import derive_uniform

    mesh = Geometry("mesh", uri="package://m/a.stl")
    box = Geometry("box", size=(1, 1, 1))
    assert derive_uniform(Body("a", mass=1.0)) is None  # no geometry
    assert derive_uniform(Body("a", mass=1.0, collision=mesh, visual=box)) is None
    assert derive_uniform(Body("a", visual=box)) is None  # no mass
    assert derive_uniform(Body("a", mass=0.0, collision=box)) is None


def test_derived_tensors_always_satisfy_the_triangle_inequality():
    from kinforge.model.body import Body, Geometry
    from kinforge.model.inertia import derive_uniform, is_valid_inertia

    sizes = (0.001, 0.05, 1.0, 40.0)
    shapes = [Geometry("box", size=dims) for dims in itertools.product(sizes, repeat=3)]
    shapes += [Geometry("sphere", radius=r) for r in sizes]
    shapes += [
        Geometry("cylinder", radius=r, length=length)
        for r, length in itertools.product(sizes, repeat=2)
    ]
    for geometry in shapes:
        derived, _ = derive_uniform(Body("x", mass=3.0, collision=geometry))
        assert is_valid_inertia(derived.tensor()), geometry
