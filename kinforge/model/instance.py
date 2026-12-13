from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from kinforge.model.pose import Pose as Pose
from kinforge.model.pose import Vec3 as Vec3

__all__ = ["Instance", "Pose", "Vec3"]


@dataclass(frozen=True)
class Instance:
    """
    Instantiated assembly with optional namespace and pose.
    """

    name: str
    assembly: str
    namespace: Optional[str] = None
    pose: Optional[Pose] = None
