"""Read-only semantic comparison of the analysis subset of two URDF files."""

from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from os import PathLike
from typing import Any, Literal, TypeVar

from kinforge.compiler.compiled import CompiledModel
from kinforge.errors import Diagnostic, SchemaValidationError
from kinforge.importers.urdf import UrdfImport, read_urdf
from kinforge.model.body import Body
from kinforge.model.joint import Joint
from kinforge.review.diff import (
    DEFAULT_TOLERANCE,
    Change,
    ComparisonInputError,
    DiffResult,
    Side,
    Tolerance,
    _Compare,
    _compare_body,
    _compare_joint,
)

Entity = TypeVar("Entity", Body, Joint)


@dataclass(frozen=True)
class SideCoverage:
    """Reader diagnostics for one input."""

    diagnostics: tuple[Diagnostic, ...] = ()

    @property
    def status(self) -> Literal["complete", "partial"]:
        """Describe coverage of this input."""
        return "partial" if self.diagnostics else "complete"


@dataclass(frozen=True)
class NativeCoverage:
    """Coverage by input side."""

    base: SideCoverage = field(default_factory=SideCoverage)
    head: SideCoverage = field(default_factory=SideCoverage)


@dataclass(frozen=True)
class NativeDiffResult(DiffResult):
    """Visible changes and side-specific coverage of native inputs."""

    coverage: NativeCoverage = field(default_factory=NativeCoverage)

    @property
    def equivalent(self) -> bool | None:
        """Return None when coverage prevents certifying an empty diff."""
        if self.has_changes:
            return False
        if (
            self.coverage.base.status == "partial"
            or self.coverage.head.status == "partial"
        ):
            return None
        return True

    def _json_payload(self) -> dict[str, Any]:
        data = super()._json_payload()
        data["format"] = "kinforge.native-urdf-diff/1"
        data["equivalent"] = self.equivalent
        data["coverage"] = {
            side: {
                "status": coverage.status,
                "diagnostics": [asdict(item) for item in coverage.diagnostics],
            }
            for side, coverage in (
                ("base", self.coverage.base),
                ("head", self.coverage.head),
            )
        }
        return data


def _read(
    path: str | PathLike[str], side: Side, allow_partial: bool = False
) -> UrdfImport:
    try:
        return read_urdf(path, allow_partial=allow_partial)
    except SchemaValidationError as exc:
        raise ComparisonInputError(side, exc.diagnostics, str(exc)) from exc


def _native_entities(model: CompiledModel) -> tuple[dict[str, Body], dict[str, Joint]]:
    # The reader restores Kinforge's bare frame links and their fixed joints.
    # Put them back into the name maps so edits to either retain native identity.
    links = {**model.bodies, **{name: Body(name) for name in model.frames}}
    joints = {
        **model.joints,
        **{
            f"{name}__fixed": Joint(
                f"{name}__fixed", "fixed", frame.attached_to, name, frame.pose
            )
            for name, frame in model.frames.items()
        },
    }
    return links, joints


def _compare_entities(
    kind: str,
    base: Mapping[str, Entity],
    head: Mapping[str, Entity],
    compare: Callable[[_Compare, Entity, Entity], None],
    tolerance: Tolerance,
    changes: list[Change],
) -> None:
    for name in sorted(base.keys() | head.keys()):
        if name not in base:
            changes.append(Change(kind, name, "add"))
        elif name not in head:
            changes.append(Change(kind, name, "remove"))
        else:
            compare(
                _Compare(kind, name, None, None, tolerance, changes),
                base[name],
                head[name],
            )


def _compare_native_joint(comparison: _Compare, base: Joint, head: Joint) -> None:
    _compare_joint(comparison, base, head, euclidean=True)


def compare_models(
    base: CompiledModel,
    head: CompiledModel,
    *,
    base_coverage: tuple[Diagnostic, ...] = (),
    head_coverage: tuple[Diagnostic, ...] = (),
    tolerance: Tolerance = DEFAULT_TOLERANCE,
) -> NativeDiffResult:
    """Compare models produced by the URDF reader by native link and joint name."""
    links_before, joints_before = _native_entities(base)
    links_after, joints_after = _native_entities(head)
    changes: list[Change] = []
    _compare_entities(
        "link", links_before, links_after, _compare_body, tolerance, changes
    )
    _compare_entities(
        "joint", joints_before, joints_after, _compare_native_joint, tolerance, changes
    )
    return NativeDiffResult(
        changes=tuple(sorted(changes, key=Change.sort_key)),
        tolerance=tolerance,
        base=base,
        head=head,
        coverage=NativeCoverage(
            SideCoverage(base_coverage), SideCoverage(head_coverage)
        ),
    )


def compare_urdf(
    base_path: str | PathLike[str],
    head_path: str | PathLike[str],
    *,
    tolerance: Tolerance = DEFAULT_TOLERANCE,
    allow_partial: bool = False,
) -> NativeDiffResult:
    """Read two URDF files and compare their supported link and joint properties.

    An empty visible change list with partial coverage leaves equivalence unknown.
    ``allow_partial`` is passed to the reader for both sides.
    """
    base = _read(base_path, "base", allow_partial)
    head = _read(head_path, "head", allow_partial)
    return compare_models(
        base.model,
        head.model,
        base_coverage=base.coverage,
        head_coverage=head.coverage,
        tolerance=tolerance,
    )
