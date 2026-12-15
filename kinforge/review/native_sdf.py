"""Read-only semantic comparison of two SDF files, as placed models.

Each file is read as placements (an inline ``<model>`` or an ``<include>``) and opaque
world elements, matched by name (see ``kinforge.importers.sdf_world``). What is compared:

- the placement's kind, uri and pose (with units);
- the names of its links, joints and frames (added or removed);
- a digest of everything inside it. A digest that differs is **one**
  ``opaque-content`` change and nothing more: Kinforge does not invent a delta for
  content it did not read.

An include that could not be followed (missing, remote, outside the directory) has no
digest, so coverage is partial and an empty comparison is never reported as "no
changes".
"""

from __future__ import annotations

from dataclasses import dataclass
from os import PathLike
from typing import Any

from kinforge.errors import SchemaValidationError
from kinforge.importers.sdf_world import SdfFileInfo, SdfPlacement, read_sdf_file
from kinforge.limits import DEFAULT_LIMITS, Limits
from kinforge.model.pose import Pose
from kinforge.review.diff import (
    DEFAULT_TOLERANCE,
    Change,
    ComparisonInputError,
    Side,
    Tolerance,
    _Compare,
)
from kinforge.review.native import NativeCoverage, NativeDiffResult, SideCoverage


@dataclass(frozen=True)
class SdfDiffResult(NativeDiffResult):
    """Changes between two SDF files, with the coverage of each side."""

    def _json_payload(self) -> dict[str, Any]:
        data = super()._json_payload()
        data["format"] = "kinforge.native-sdf-diff/1"
        return data


def _read(path: str | PathLike[str], side: Side, limits: Limits) -> SdfFileInfo:
    try:
        return read_sdf_file(path, limits=limits)
    except SchemaValidationError as exc:
        raise ComparisonInputError(side, exc.diagnostics, str(exc)) from exc


def compare_sdf(
    base_path: str | PathLike[str],
    head_path: str | PathLike[str],
    *,
    tolerance: Tolerance = DEFAULT_TOLERANCE,
    limits: Limits = DEFAULT_LIMITS,
) -> SdfDiffResult:
    """Compare two SDF files by placement name; nothing is written or executed."""
    base = _read(base_path, "base", limits)
    head = _read(head_path, "head", limits)
    changes: list[Change] = []
    _placements(base, head, tolerance, changes)
    _opaque(base, head, changes)
    return SdfDiffResult(
        changes=tuple(sorted(changes, key=Change.sort_key)),
        tolerance=tolerance,
        coverage=NativeCoverage(
            SideCoverage(base.unreadable), SideCoverage(head.unreadable)
        ),
    )


def _placements(
    base: SdfFileInfo, head: SdfFileInfo, tol: Tolerance, out: list[Change]
) -> None:
    before = {p.name: p for p in base.placements}
    after = {p.name: p for p in head.placements}
    for name in sorted(before.keys() | after.keys()):
        if name not in after:
            out.append(Change("model", name, "remove"))
        elif name not in before:
            out.append(Change("model", name, "add"))
        else:
            _matched(name, before[name], after[name], tol, out)


def _matched(
    name: str, b: SdfPlacement, h: SdfPlacement, tol: Tolerance, out: list[Change]
) -> None:
    cmp = _Compare("model", name, None, None, tol, out)
    cmp.value(("kind",), b.kind, h.kind)
    cmp.value(("uri",), b.uri, h.uri)
    if b.pose is not None and h.pose is not None:
        cmp.pose(("pose",), Pose(*b.pose), Pose(*h.pose), euclidean=True)
    else:
        cmp.value(("pose",), b.pose_text, h.pose_text)
    if b.digest is None or h.digest is None:  # unread, so no names to compare
        return
    for kind, old, new in (
        ("link", b.links, h.links),
        ("joint", b.joints, h.joints),
        ("frame", b.frames, h.frames),
    ):
        for item in sorted(set(old) - set(new)):
            out.append(Change(kind, f"{name}/{item}", "remove"))
        for item in sorted(set(new) - set(old)):
            out.append(Change(kind, f"{name}/{item}", "add"))
    if b.digest != h.digest:
        out.append(
            Change("model", name, "change", "opaque-content", b.digest, h.digest)
        )


def _opaque(base: SdfFileInfo, head: SdfFileInfo, out: list[Change]) -> None:
    before = {o.key: o.digest for o in base.opaque}
    after = {o.key: o.digest for o in head.opaque}
    for key in sorted(before.keys() | after.keys()):
        if key not in after:
            out.append(Change("element", key, "remove"))
        elif key not in before:
            out.append(Change("element", key, "add"))
        elif before[key] != after[key]:
            out.append(
                Change(
                    "element", key, "change", "opaque-content", before[key], after[key]
                )
            )


__all__ = ["SdfDiffResult", "compare_sdf"]
