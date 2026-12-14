from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Literal, Optional

from kinforge.model.numeric import check_axis, check_limits, check_state, check_vector
from kinforge.model.pose import Pose as Pose
from kinforge.model.pose import Vec3 as Vec3

JointType = Literal["fixed", "revolute", "prismatic"]


@dataclass(frozen=True)
class JointLimits:
    """Position bounds, and the optional effort and velocity limits (schema 1.1).

    ``effort`` is N·m for a revolute joint and N for a prismatic one, and
    ``velocity`` is rad/s or m/s. ``None`` means the source did not give one.
    """

    lower: Optional[float] = None
    upper: Optional[float] = None
    effort: Optional[float] = None
    velocity: Optional[float] = None


@dataclass(frozen=True)
class Joint:
    """
    Canonical internal joint representation.

    Parent/child refer to Body names in the compiled/flattened model.
    """

    name: str
    type: JointType
    parent: str
    child: str

    origin: Optional[Pose] = None
    axis: Optional[Vec3] = None
    limits: Optional[JointLimits] = None

    def validate(self) -> None:
        if self.parent == self.child:
            raise ValueError(f"Joint {self.name!r} parent and child cannot be the same")

        if self.type in ("revolute", "prismatic") and self.axis is None:
            raise ValueError(f"Joint {self.name!r} of type {self.type!r} requires axis")

        if self.axis is not None:
            check_axis(self.axis)
        if self.origin is not None:
            check_vector(self.origin.xyz, "origin.xyz")
            check_vector(self.origin.rpy, "origin.rpy")
        if self.limits is not None:
            check_limits(self.limits.lower, self.limits.upper)
            for name in ("effort", "velocity"):
                value = getattr(self.limits, name)
                if value is not None and not (isfinite(value) and value >= 0):
                    raise ValueError(
                        f"Joint {self.name!r} {name} limit must be finite and >= 0"
                    )

    def validate_state(self, value: float) -> None:
        limits = self.limits or JointLimits()
        check_state(value, self.type, limits.lower, limits.upper)
