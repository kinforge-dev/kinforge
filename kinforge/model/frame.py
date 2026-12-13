from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from kinforge.model.pose import Pose as Pose
from kinforge.model.pose import Vec3 as Vec3

__all__ = ["Frame", "Pose", "Vec3"]


@dataclass(frozen=True)
class Frame:
    """
    Canonical frame representation.

    Frames are attached to a body but do not affect kinematics.
    """

    name: str
    attached_to: str
    pose: Optional[Pose] = None
