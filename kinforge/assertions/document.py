"""Versioned JSON documents for model assertions."""

from pathlib import Path, PureWindowsPath
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)

from kinforge.errors import Diagnostic, SchemaValidationError, pointer
from kinforge.parser.diagnostics import ReferenceIssues
from kinforge.parser.loader import read_object

Name = Annotated[str, Field(min_length=1)]
Number = Annotated[FiniteFloat, Field(strict=True)]
Nonnegative = Annotated[Number, Field(ge=0)]
Vector = tuple[Number, Number, Number]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Units(_StrictModel):
    """Canonical units used throughout a suite."""

    length: Literal["m"]
    angle: Literal["rad"]
    mass: Literal["kg"]


class State(_StrictModel):
    """A named base state and instance-local joint overrides."""

    mode: Literal["default", "zero"] = "default"
    overrides: dict[Name, dict[Name, Number]] = Field(default_factory=dict)


class Bounds(_StrictModel):
    """A finite inclusive range."""

    lower: Number
    upper: Number

    @field_validator("upper")
    @classmethod
    def _ordered(cls, value: float, info: ValidationInfo) -> float:
        lower = info.data.get("lower")
        if lower is not None and lower > value:
            raise ValueError("upper must be greater than or equal to lower")
        return value


class PoseExpectation(_StrictModel):
    """Expected translation and fixed-axis roll, pitch and yaw."""

    xyz: Vector
    rpy: Vector


class PoseTolerance(_StrictModel):
    """Maximum Euclidean distance and relative rotation angle."""

    length: Nonnegative
    angle: Nonnegative


class _Test(_StrictModel):
    name: Name
    state: Name = "default"


class _PoseTest(_Test):
    subject: Name
    relative_to: Name | None = None


class PoseTest(_PoseTest):
    """Assert both parts of a body or frame pose."""

    assertion: Literal["pose"]
    expected: PoseExpectation
    tolerance: PoseTolerance


class PositionTest(_PoseTest):
    """Assert only a body or frame position."""

    assertion: Literal["frame_position"]
    expected: Vector
    tolerance: Nonnegative


class OrientationTest(_PoseTest):
    """Assert only a body or frame orientation."""

    assertion: Literal["frame_orientation"]
    expected: Vector
    tolerance: Nonnegative


class MassSelection(_StrictModel):
    """Select physical bodies directly or through instance membership."""

    bodies: list[Name] = Field(default_factory=list)
    instances: list[Name] = Field(default_factory=list)

    @model_validator(mode="after")
    def _nonempty(self) -> "MassSelection":
        if not self.bodies and not self.instances:
            raise ValueError("Select at least one body or instance")
        return self


class MassBounds(Bounds):
    """A finite inclusive mass range."""

    lower: Nonnegative


class MassTest(_Test):
    """Assert the combined authored mass of a selection."""

    assertion: Literal["mass_total"]
    subject: MassSelection
    expected: MassBounds
    tolerance: Nonnegative = 0.0


class LimitsTest(_Test):
    """Assert that joint limits contain or equal a finite range."""

    assertion: Literal["joint_limits"]
    subject: Name
    expected: Bounds
    comparison: Literal["contains", "equal"] = "contains"
    tolerance: Nonnegative = 0.0


class StateSourceTest(_Test):
    """Assert that a movable joint uses its authored initial state."""

    assertion: Literal["joint_state_source"]
    subject: Name
    expected: Literal["initial_joints"] = "initial_joints"


class ClearanceSelection(_StrictModel):
    """Two disjoint groups of placements; the smallest gap between them is measured."""

    a: Annotated[list[Name], Field(min_length=1)]
    b: Annotated[list[Name], Field(min_length=1)]

    @model_validator(mode="after")
    def _disjoint(self) -> "ClearanceSelection":
        shared = sorted(set(self.a) & set(self.b))
        if shared:
            raise ValueError(f"a and b must not share an instance: {shared}")
        return self


class ClearanceTest(_Test):
    """Assert that no body of ``a`` comes closer than ``expected`` metres to ``b``.

    The distance is the exact narrow-phase distance between collision (else
    visual) primitives at the named state; touching counts as a gap of zero and a
    penetration as a negative one.
    """

    assertion: Literal["clearance"]
    subject: ClearanceSelection
    expected: Nonnegative
    tolerance: Nonnegative = 0.0


class AllowedPair(_StrictModel):
    """Two bodies that may come closer than the requirement, and why."""

    a: Name
    b: Name
    reason: Name

    @field_validator("reason")
    @classmethod
    def _stated(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("an allowed pair needs a reason")
        return value


class ClearanceScope(_StrictModel):
    """Which pairs are checked: those with a body in ``instances`` (empty: every
    placement), less the ``allowed_pairs``, each of which needs a reason."""

    instances: list[Name] = Field(default_factory=list)
    allowed_pairs: list[AllowedPair] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique(self) -> "ClearanceScope":
        if len(set(self.instances)) != len(self.instances):
            raise ValueError("instances must not repeat")
        return self


class MinClearanceTest(_Test):
    """Assert that no pair in scope is closer than ``expected`` metres.

    Every pair of collision (else visual) primitives with a body in the selected
    placements is measured at the named state, except jointed neighbours, rigid groups
    and the ``allowed_pairs``. Touching is a gap of zero. One configuration only: this
    says nothing about motion between configurations.
    """

    assertion: Literal["min_clearance"]
    subject: ClearanceScope = Field(default_factory=ClearanceScope)
    expected: Nonnegative
    tolerance: Nonnegative = 0.0


class CollisionFreeTest(_Test):
    """Assert that no pair in scope penetrates; touching is allowed.

    The same pairs as ``min_clearance`` with an ``expected`` of zero, reported as a
    gap of zero or more. One configuration only.
    """

    assertion: Literal["collision_free"]
    subject: ClearanceScope = Field(default_factory=ClearanceScope)
    tolerance: Nonnegative = 0.0


Test = Annotated[
    PoseTest
    | PositionTest
    | OrientationTest
    | MassTest
    | LimitsTest
    | StateSourceTest
    | ClearanceTest
    | MinClearanceTest
    | CollisionFreeTest,
    Field(discriminator="assertion"),
]
_KINDS = {
    "pose",
    "frame_position",
    "frame_orientation",
    "mass_total",
    "joint_limits",
    "joint_state_source",
    "clearance",
    "min_clearance",
    "collision_free",
}


class AssertionDocument(_StrictModel):
    """A versioned suite referencing a model relative to the JSON file."""

    version: Literal["1.0"]
    model: Name
    units: Units
    states: dict[Name, State] = Field(default_factory=dict)
    tests: list[Test]

    @field_validator("model")
    @classmethod
    def _relative_path(cls, value: str) -> str:
        windows = PureWindowsPath(value)
        if windows.drive or windows.root or "\x00" in value:
            raise ValueError("model must be a relative path")
        return value

    @model_validator(mode="after")
    def _identities(self) -> "AssertionDocument":
        issues = [
            Diagnostic(
                pointer("states", name), "KF103", f"Reserved state name {name!r}"
            )
            for name in ("default", "zero")
            if name in self.states
        ]
        seen = set()
        for index, test in enumerate(self.tests):
            if test.name in seen:
                issues.append(
                    Diagnostic(
                        pointer("tests", index, "name"),
                        "KF103",
                        f"Duplicate test name {test.name!r}",
                    )
                )
            seen.add(test.name)
        if issues:
            raise ReferenceIssues(issues)
        return self


def json_schema() -> dict[str, Any]:
    """Generate the published suite schema from the validation model."""
    return {
        **AssertionDocument.model_json_schema(),
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://raw.githubusercontent.com/kinforge-dev/kinforge/master/kinforge/schema/test-v1.json",
    }


def load_assertions(path: str | Path) -> AssertionDocument:
    """Load a JSON suite and translate validation errors to source pointers."""
    data = read_object(path)
    try:
        return AssertionDocument.model_validate(data)
    except ValidationError as exc:
        issues = []
        for error in exc.errors(include_input=False, include_url=False):
            location = error["loc"]
            if len(location) >= 3 and location[0] == "tests" and location[2] in _KINDS:
                location = location[:2] + location[3:]
            if error["type"] in ("union_tag_invalid", "union_tag_not_found"):
                location = (*location, "assertion")
            cause = error.get("ctx", {}).get("error")
            if isinstance(cause, ReferenceIssues):
                for diagnostic in cause.issues:
                    issues.append(
                        Diagnostic(
                            pointer(*location) + diagnostic.pointer,
                            diagnostic.code,
                            diagnostic.message,
                        )
                    )
            else:
                issues.append(Diagnostic(pointer(*location), "KF103", error["msg"]))
        raise SchemaValidationError(diagnostics=tuple(issues)) from exc
