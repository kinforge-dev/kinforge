"""Numeric rules shared by input models and canonical objects."""

from collections.abc import Sequence
from math import hypot, isfinite

MIN_AXIS_NORM = 1e-12


class AxisError(ValueError):
    remedy = "Supply a nonzero direction such as [0, 0, 1]."


def check_vector(values: Sequence[float] | None, field: str) -> None:
    if values is not None and (len(values) != 3 or not all(map(isfinite, values))):
        raise ValueError(f"{field} requires three finite numbers")


def check_axis(axis: Sequence[float]) -> None:
    check_vector(axis, "axis")
    norm = hypot(*axis)
    if not isfinite(norm) or norm <= MIN_AXIS_NORM:
        raise AxisError(f"axis norm must be finite and greater than {MIN_AXIS_NORM}")


def check_limits(lower: float | None, upper: float | None) -> None:
    for value in (lower, upper):
        if value is not None and not isfinite(value):
            raise ValueError("limits must be finite")
    if lower is not None and upper is not None and lower > upper:
        raise ValueError(f"limits invalid: lower {lower!r} > upper {upper!r}")


def check_state(
    value: float, kind: str, lower: float | None, upper: float | None
) -> None:
    if not isfinite(value):
        raise ValueError("initial value must be finite")
    if kind == "fixed":
        raise ValueError("fixed joints have no initial position")
    if lower is not None and value < lower:
        raise ValueError(f"initial value {value} is below lower limit {lower}")
    if upper is not None and value > upper:
        raise ValueError(f"initial value {value} exceeds upper limit {upper}")
