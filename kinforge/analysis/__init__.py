"""World-space model analysis."""

from kinforge.analysis.bounds import (
    AABB,
    BodyBounds,
    BoundsReport,
    Candidate,
    GroupBounds,
    InstanceBounds,
    candidate_pairs,
    world_bounds,
)
from kinforge.analysis.narrow_phase import (
    DEFAULT_TOLERANCE_M,
    DistanceReport,
    DistanceResult,
    distance,
    pair_distances,
)
from kinforge.analysis.overlaps import (
    ComponentGroup,
    Finding,
    NotChecked,
    OverlapReport,
    Side,
    Suggestion,
    explain_overlaps,
)

__all__ = [
    "ComponentGroup",
    "Finding",
    "NotChecked",
    "OverlapReport",
    "Side",
    "Suggestion",
    "explain_overlaps",
    "DEFAULT_TOLERANCE_M",
    "DistanceReport",
    "DistanceResult",
    "distance",
    "pair_distances",
    "AABB",
    "BodyBounds",
    "BoundsReport",
    "Candidate",
    "GroupBounds",
    "InstanceBounds",
    "candidate_pairs",
    "world_bounds",
]
