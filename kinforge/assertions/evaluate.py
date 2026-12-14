"""Evaluate declarative assertions on an already compiled model."""

import json
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, replace
from math import atan2, dist, fsum, hypot
from typing import Literal

from kinforge.analysis.overlaps import Finding, OverlapReport, explain_overlaps
from kinforge.assertions.document import (
    AssertionDocument,
    ClearanceTest,
    CollisionFreeTest,
    LimitsTest,
    MassTest,
    MinClearanceTest,
    OrientationTest,
    PoseTest,
    PositionTest,
    State,
    Test,
)
from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.kinematics import Kinematics, StateMode, forward_kinematics
from kinforge.errors import Diagnostic, KinforgeError, pointer
from kinforge.model.pose import Pose, Transform, Vec3
from kinforge.review.query import NameKind, resolve_name

Status = Literal["pass", "fail", "error", "unknown"]


@dataclass(frozen=True)
class Range:
    """Measured or expected bounds, with absent measured limits as null."""

    lower: float | None
    upper: float | None


@dataclass(frozen=True)
class PoseValue:
    """Measured or expected translation and roll, pitch and yaw."""

    xyz: Vec3
    rpy: Vec3


@dataclass(frozen=True)
class PoseMargin:
    """Length and angle tolerances for a full pose."""

    length: float
    angle: float


Value = Range | PoseValue | Vec3 | float | str | None


@dataclass(frozen=True)
class Outcome:
    """One immutable assertion result, in suite units."""

    name: str
    assertion: str
    status: Status
    expected: Value
    actual: Value
    tolerance: float | PoseMargin | None
    pointer: str
    basis: str | None = None
    diagnostic: Diagnostic | None = None
    missing_bodies: tuple[str, ...] = ()
    # Evidence for a clearance outcome: the closest pair, its placements, a repair.
    details: tuple[str, ...] = ()


@dataclass(frozen=True)
class AssertionReport:
    """Outcomes in test declaration order."""

    outcomes: tuple[Outcome, ...]

    def to_json(self) -> str:
        """Serialize with stable keys and one units declaration."""
        data = asdict(self)
        data["version"] = "1.0"
        data["units"] = {"length": "m", "angle": "rad", "mass": "kg"}
        return json.dumps(data, sort_keys=True, indent=2, allow_nan=False)


class _ConfigurationError(KinforgeError):
    """A selector or state that cannot be evaluated."""


def _invalid(location: str, message: str) -> _ConfigurationError:
    return _ConfigurationError(diagnostics=(Diagnostic(location, "KF103", message),))


def _resolve(model: CompiledModel, name: str, kind: NameKind, location: str) -> str:
    try:
        return resolve_name(model, name, kind)
    except ValueError as exc:
        raise _invalid(location, str(exc)) from exc
    except KinforgeError as exc:
        raise _ConfigurationError(
            diagnostics=tuple(
                replace(item, pointer=location) for item in exc.diagnostics
            )
        ) from exc


def _state_spec(
    model: CompiledModel, suite: AssertionDocument, name: str, location: str
) -> tuple[StateMode, dict[str, float]]:
    """The base mode and the qualified joint overrides of a named state."""
    if name == "default":
        state = State(mode="default")
    elif name == "zero":
        state = State(mode="zero")
    else:
        selected = suite.states.get(name)
        if selected is None:
            raise _invalid(location, f"Unknown state {name!r}")
        state = selected

    overrides = {}
    for instance, joints in state.overrides.items():
        path = pointer("states", name, "overrides", instance)
        if instance not in model.instances:
            raise _invalid(path, f"Unknown instance {instance!r}")
        members = model.members_for(instance)
        for local, value in joints.items():
            path = pointer("states", name, "overrides", instance, local)
            key = members.joints.get(local)
            if key is None:
                raise _invalid(
                    path, f"Unknown joint {local!r} in instance {instance!r}"
                )
            try:
                model.joints[key].validate_state(value)
            except ValueError as exc:
                raise _invalid(path, f"Joint {key!r}: {exc}") from exc
            overrides[key] = value
    return state.mode, overrides


def _state(
    model: CompiledModel, suite: AssertionDocument, name: str, location: str
) -> Kinematics:
    mode, overrides = _state_spec(model, suite, name, location)
    return forward_kinematics(model, mode=mode, overrides=overrides)


def _outcome(test: Test, index: int) -> Outcome:
    expected: Value
    tolerance: float | PoseMargin | None = None
    if isinstance(test, PoseTest):
        expected = PoseValue(test.expected.xyz, test.expected.rpy)
        tolerance = PoseMargin(test.tolerance.length, test.tolerance.angle)
    elif isinstance(test, (MassTest, LimitsTest)):
        expected = Range(test.expected.lower, test.expected.upper)
        tolerance = test.tolerance
    elif isinstance(test, CollisionFreeTest):
        expected = 0.0
        tolerance = test.tolerance
    elif isinstance(
        test, (PositionTest, OrientationTest, ClearanceTest, MinClearanceTest)
    ):
        expected = test.expected
        tolerance = test.tolerance
    else:
        expected = test.expected
    return Outcome(
        test.name,
        test.assertion,
        "error",
        expected,
        None,
        tolerance,
        pointer("tests", index),
    )


def _measured(outcome: Outcome, actual: Value, passed: bool) -> Outcome:
    return replace(outcome, actual=actual, status="pass" if passed else "fail")


def _angle_error(actual: Transform, rpy: Vec3) -> float:
    expected = Transform.from_pose(Pose(rpy=rpy))
    # atan2 preserves precision close to both zero and pi.
    x, y, z = expected.inverse().compose(Transform(rotation=actual.rotation)).rotation
    return atan2(hypot(z[1] - y[2], x[2] - z[0], y[0] - x[1]), x[0] + y[1] + z[2] - 1)


def _pose(
    model: CompiledModel,
    state: Kinematics,
    test: PoseTest | PositionTest | OrientationTest,
    outcome: Outcome,
) -> Outcome:
    target = _resolve(model, test.subject, "pose", outcome.pointer + "/subject")
    basis = None
    if test.relative_to is not None:
        basis = _resolve(
            model, test.relative_to, "pose", outcome.pointer + "/relative_to"
        )
    actual = state.relative(target, basis)
    outcome = replace(outcome, basis=basis if basis is not None else "world")
    if isinstance(test, PositionTest):
        return _measured(
            outcome,
            actual.translation,
            dist(actual.translation, test.expected) <= test.tolerance,
        )
    if isinstance(test, OrientationTest):
        return _measured(
            outcome,
            actual.to_rpy(),
            _angle_error(actual, test.expected) <= test.tolerance,
        )
    position_ok = dist(actual.translation, test.expected.xyz) <= test.tolerance.length
    angle_ok = _angle_error(actual, test.expected.rpy) <= test.tolerance.angle
    return _measured(
        outcome,
        PoseValue(actual.translation, actual.to_rpy()),
        position_ok and angle_ok,
    )


def _mass(model: CompiledModel, test: MassTest, outcome: Outcome) -> Outcome:
    keys = {
        _resolve(model, body, "body", f"{outcome.pointer}/subject/bodies/{i}")
        for i, body in enumerate(test.subject.bodies)
    }
    for i, instance in enumerate(test.subject.instances):
        if instance not in model.instances:
            raise _invalid(
                f"{outcome.pointer}/subject/instances/{i}",
                f"Unknown instance {instance!r}",
            )
        keys.update(model.members_for(instance).bodies.values())
    missing = []
    masses = []
    for key in sorted(keys):
        body = model.bodies[key]
        # An authored inertial carries the mass when the body states none.
        mass = body.mass
        if mass is None and body.inertial is not None:
            mass = body.inertial.mass
        if mass is None:
            missing.append(key)
        else:
            masses.append(mass)
    if missing:
        return replace(outcome, status="unknown", missing_bodies=tuple(missing))
    try:
        actual = fsum(masses)
    except OverflowError as exc:
        raise _invalid(
            outcome.pointer + "/subject", "Total mass exceeds the numeric range"
        ) from exc
    passed = (
        test.expected.lower - test.tolerance
        <= actual
        <= test.expected.upper + test.tolerance
    )
    return _measured(outcome, actual, passed)


def _limits(
    model: CompiledModel, key: str, test: LimitsTest, outcome: Outcome
) -> Outcome:
    limits = model.joints[key].limits
    lower, upper = (None, None) if limits is None else (limits.lower, limits.upper)
    actual = Range(lower, upper)
    if lower is None or upper is None:
        return _measured(outcome, actual, False)
    if test.comparison == "equal":
        passed = (
            abs(lower - test.expected.lower) <= test.tolerance
            and abs(upper - test.expected.upper) <= test.tolerance
        )
    else:
        passed = (
            lower <= test.expected.lower + test.tolerance
            and upper >= test.expected.upper - test.tolerance
        )
    return _measured(outcome, actual, passed)


_SEARCH_M = 1.0  # how far beyond the requirement a passing gap is still reported


def _group(model: CompiledModel, names: list[str], where: str) -> set[str]:
    for i, name in enumerate(names):
        if name not in model.instances:
            raise _invalid(f"{where}/{i}", f"Unknown instance {name!r}")
    return set(names)


def _clearance(
    model: CompiledModel,
    suite: AssertionDocument,
    test: ClearanceTest,
    outcome: Outcome,
) -> Outcome:
    a = _group(model, test.subject.a, outcome.pointer + "/subject/a")
    b = _group(model, test.subject.b, outcome.pointer + "/subject/b")

    def between(finding: Finding) -> bool:  # one body in each group
        return (finding.a.instance in a and finding.b.instance in b) or (
            finding.a.instance in b and finding.b.instance in a
        )

    return _measure_clearance(
        model,
        suite,
        test,
        outcome,
        between,
        a | b,
        max(test.expected - test.tolerance, 0.0),
        (),
    )


def _scoped_clearance(
    model: CompiledModel,
    suite: AssertionDocument,
    test: MinClearanceTest | CollisionFreeTest,
    outcome: Outcome,
) -> Outcome:
    """``min_clearance`` and ``collision_free``: every pair in scope, less the allowed."""
    scope = test.subject
    selected = _group(model, scope.instances, outcome.pointer + "/subject/instances")
    allowed = []
    for i, pair in enumerate(scope.allowed_pairs):
        where = f"{outcome.pointer}/subject/allowed_pairs/{i}"
        allowed.append(
            (
                _resolve(model, pair.a, "body", where + "/a"),
                _resolve(model, pair.b, "body", where + "/b"),
                pair.reason,
            )
        )
    expected = test.expected if isinstance(test, MinClearanceTest) else 0.0

    def in_scope(finding: Finding) -> bool:
        return not selected or bool({finding.a.instance, finding.b.instance} & selected)

    watched = selected or set(model.instances)
    return _measure_clearance(
        model,
        suite,
        test,
        outcome,
        in_scope,
        watched,
        max(expected - test.tolerance, 0.0),
        allowed,
    )


def _measure_clearance(
    model: CompiledModel,
    suite: AssertionDocument,
    test: ClearanceTest | MinClearanceTest | CollisionFreeTest,
    outcome: Outcome,
    keep: Callable[[Finding], bool],
    watched: set[str],
    required: float,
    allowed: Iterable[tuple[str, str, str]],
) -> Outcome:
    """Measure the pairs ``keep`` selects against ``required`` at the test's state."""
    mode, overrides = _state_spec(model, suite, test.state, outcome.pointer + "/state")
    allowed = list(allowed)

    def run(extra: float) -> OverlapReport:
        try:
            return explain_overlaps(
                model,
                mode=mode,
                overrides=overrides,
                required_clearance_m=required + extra,
                exclude=allowed,
            )
        except ValueError as exc:  # an allowed pair naming bodies that do not exist
            raise _invalid(
                outcome.pointer + "/subject/allowed_pairs", str(exc)
            ) from exc

    short = [f for f in run(0.0).findings if keep(f)]
    near = run(_SEARCH_M)
    found = [f for f in near.findings if keep(f)]
    closest = min(found, key=lambda f: (f.distance_m, f.a.body, f.b.body), default=None)
    # round away float noise (0.15000000000000002) so reports are readable and stable
    actual = round(closest.distance_m, 12) + 0.0 if closest is not None else None
    if short:
        worst = min(short, key=lambda f: (f.distance_m, f.a.body, f.b.body))
        outcome = replace(outcome, actual=round(worst.distance_m, 12) + 0.0)
        lines = []
        for finding in sorted(short, key=lambda f: (f.distance_m, f.a.body, f.b.body))[
            :3
        ]:
            lines.append(
                f"{finding.a.body} and {finding.b.body} are "
                f"{finding.distance_m:.4f} m apart, {finding.shortfall_m:.4f} m short "
                f"of {required:.4f} m; placements {finding.a.placement_pointer} and "
                f"{finding.b.placement_pointer}"
            )
        suggestion = next((s for s in worst.suggestions if s.placement_pointer), None)
        if suggestion is not None:
            x, y, z = (round(c, 6) + 0.0 for c in suggestion.translation_m)
            lines.append(
                f"smallest repair: move {suggestion.body} by ({x}, {y}, {z}) m "
                f"(edit {suggestion.placement_pointer})"
            )
        return replace(outcome, status="fail", details=tuple(lines))
    unresolved = sorted(
        {
            item.a
            for item in near.not_checked
            if item.reason in ("mesh", "primitive_scale", "no_geometry", "unavailable")
            and _owner(model, item.a) in watched
        }
    )
    if unresolved:
        return replace(
            outcome, status="unknown", actual=actual, missing_bodies=tuple(unresolved)
        )
    return replace(outcome, status="pass", actual=actual)


def _owner(model: CompiledModel, body: str) -> str | None:
    for name in model.instances:
        if body in model.members_for(name).bodies.values():
            return name
    return None


def _evaluate(
    model: CompiledModel,
    state: Kinematics,
    test: Test,
    outcome: Outcome,
    suite: AssertionDocument | None = None,
) -> Outcome:
    if isinstance(test, ClearanceTest):
        assert suite is not None
        return _clearance(model, suite, test, outcome)
    if isinstance(test, (MinClearanceTest, CollisionFreeTest)):
        assert suite is not None
        return _scoped_clearance(model, suite, test, outcome)
    if isinstance(test, (PoseTest, PositionTest, OrientationTest)):
        return _pose(model, state, test, outcome)
    if isinstance(test, MassTest):
        return _mass(model, test, outcome)
    key = _resolve(model, test.subject, "joint", outcome.pointer + "/subject")
    if isinstance(test, LimitsTest):
        return _limits(model, key, test, outcome)
    source = state.sources.get(key, "fixed")
    return _measured(outcome, source, source == test.expected)


def evaluate_assertions(
    model: CompiledModel, suite: AssertionDocument
) -> AssertionReport:
    """Evaluate the suite without reading files or modifying the compiled model."""
    states: dict[str, Kinematics] = {}
    outcomes = []
    for index, test in enumerate(suite.tests):
        outcome = _outcome(test, index)
        try:
            if test.state not in states:
                states[test.state] = _state(
                    model, suite, test.state, outcome.pointer + "/state"
                )
            outcome = _evaluate(model, states[test.state], test, outcome, suite)
        except _ConfigurationError as exc:
            (diagnostic,) = exc.diagnostics
            outcome = replace(outcome, diagnostic=diagnostic)
        outcomes.append(outcome)
    return AssertionReport(tuple(outcomes))
