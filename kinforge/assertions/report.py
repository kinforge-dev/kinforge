"""Run assertion suites against a compiled model and render their results."""

import json
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal
from xml.etree.ElementTree import Element, SubElement  # nosec B405

from kinforge.assertions.document import (
    AssertionDocument,
    ClearanceTest,
    CollisionFreeTest,
    MassTest,
    MinClearanceTest,
    Test,
    load_assertions,
)
from kinforge.assertions.evaluate import (
    AssertionReport,
    Outcome,
    PoseMargin,
    PoseValue,
    Range,
    Value,
    evaluate_assertions,
)
from kinforge.compiler.compiled import CompiledModel
from kinforge.errors import Diagnostic, KinforgeError
from kinforge.errors import render_text as render_diagnostic
from kinforge.exporters.artifacts import xml_bytes
from kinforge.review.query import NameKind, resolve_name

RunStatus = Literal["pass", "fail", "error"]
Disposition = Literal["passed", "failures", "errors", "skipped"]
_UNITS = {"length": "m", "angle": "rad", "mass": "kg"}
_GEOMETRY_KINDS = ("clearance", "min_clearance", "collision_free")
_NON_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


@dataclass(frozen=True)
class CaseResult:
    """An assertion outcome and its selected subject and owners."""

    outcome: Outcome
    subject: str | None = None
    owner_instances: tuple[str, ...] = ()


@dataclass(frozen=True)
class SuiteResult:
    """Results for a single suite file, with any input diagnostics."""

    path: str
    cases: tuple[CaseResult, ...] = ()
    diagnostics: tuple[Diagnostic, ...] = ()

    @classmethod
    def from_report(cls, path: str | Path, report: AssertionReport) -> "SuiteResult":
        """Wrap an existing evaluation whose assertion inputs are unavailable."""
        outcomes = sorted(report.outcomes, key=lambda outcome: outcome.name)
        return cls(
            Path(path).as_posix(), tuple(CaseResult(outcome) for outcome in outcomes)
        )


@dataclass(frozen=True)
class Counts:
    """Counts shared by the report formats, including one case per suite error."""

    tests: int
    passed: int
    failures: int
    errors: int
    skipped: int


@dataclass(frozen=True)
class RunResult:
    """Report input with one result per suite and a consistent unknown policy."""

    suites: tuple[SuiteResult, ...]
    allow_unknown: bool = False
    allow_empty: bool = False

    @property
    def counts(self) -> Counts:
        """Count assertions and suite input errors."""
        suites = [_suite_counts(suite, self.allow_unknown) for suite in self.suites]
        return Counts(
            tests=sum(suite.tests for suite in suites),
            passed=sum(suite.passed for suite in suites),
            failures=sum(suite.failures for suite in suites),
            errors=sum(suite.errors for suite in suites),
            skipped=sum(suite.skipped for suite in suites),
        )

    @property
    def status(self) -> RunStatus:
        """Return the worst outcome, treating an empty run as an error."""
        counts = self.counts
        if counts.errors or (counts.tests == 0 and not self.allow_empty):
            return "error"
        return "fail" if counts.failures else "pass"


def _disposition(outcome: Outcome, allow_unknown: bool) -> Disposition:
    if outcome.status == "unknown":
        return "skipped" if allow_unknown else "failures"
    if outcome.status == "error":
        return "errors"
    return "failures" if outcome.status == "fail" else "passed"


def _suite_counts(suite: SuiteResult, allow_unknown: bool) -> Counts:
    counts = Counter(_disposition(case.outcome, allow_unknown) for case in suite.cases)
    input_errors = int(bool(suite.diagnostics))
    return Counts(
        tests=len(suite.cases) + input_errors,
        passed=counts["passed"],
        failures=counts["failures"],
        errors=counts["errors"] + input_errors,
        skipped=counts["skipped"],
    )


def _owners(model: CompiledModel) -> dict[tuple[NameKind, str], list[str]]:
    owners: dict[tuple[NameKind, str], list[str]] = {}
    for name in sorted(model.instances):
        members = model.members_for(name)
        groups: tuple[tuple[NameKind, Iterable[str]], ...] = (
            ("body", members.bodies.values()),
            ("joint", members.joints.values()),
            ("pose", members.bodies.values()),
            ("pose", members.frames.values()),
        )
        for kind, keys in groups:
            for key in keys:
                owners.setdefault((kind, key), []).append(name)
    return owners


def _case_result(
    model: CompiledModel,
    owners: dict[tuple[NameKind, str], list[str]],
    test: Test,
    outcome: Outcome,
) -> CaseResult:
    if isinstance(test, MassTest):
        kind: NameKind = "body"
        targets = test.subject.bodies
        instances = test.subject.instances
        subject = ", ".join(
            [
                *(f"body {name}" for name in targets),
                *(f"instance {name}" for name in instances),
            ]
        )
        selected = set(instances).intersection(model.instances)
    elif isinstance(test, ClearanceTest):
        kind = "body"
        targets = []
        subject = (
            f"instances {', '.join(test.subject.a)} vs {', '.join(test.subject.b)}"
        )
        selected = {*test.subject.a, *test.subject.b}.intersection(model.instances)
    elif isinstance(test, (MinClearanceTest, CollisionFreeTest)):
        kind = "body"
        targets = []
        names = test.subject.instances
        subject = f"instances {', '.join(names)}" if names else "every placement"
        selected = set(names).intersection(model.instances)
    else:
        kind = (
            "pose"
            if test.assertion in ("pose", "frame_position", "frame_orientation")
            else "joint"
        )
        subject = test.subject
        targets = [subject]
        selected = set()

    for target in targets:
        try:
            key = resolve_name(model, target, kind)
        except (KinforgeError, ValueError):
            continue  # The evaluator already supplies the source diagnostic.
        selected.update(owners.get((kind, key), ()))
    return CaseResult(outcome, subject, tuple(sorted(selected)))


def case_results(
    model: CompiledModel, document: AssertionDocument, report: AssertionReport
) -> tuple[CaseResult, ...]:
    """Pair each outcome with its subject and owner instances, in name order."""
    owners = _owners(model)
    cases = [
        _case_result(model, owners, test, outcome)
        for test, outcome in zip(document.tests, report.outcomes, strict=True)
    ]
    return tuple(sorted(cases, key=lambda case: case.outcome.name))


def run_suites(
    model: CompiledModel, paths: Iterable[str | Path], *, allow_unknown: bool = False
) -> RunResult:
    """Evaluate suite files against the supplied model in path and name order.

    The caller supplies the compiled model for every suite. The suite model
    paths are validated as input metadata and never opened here.
    """
    suites = []
    owners = None
    suite_paths = {Path(path) for path in paths}
    for path in sorted(suite_paths, key=Path.as_posix):
        try:
            document = load_assertions(path)
            report = evaluate_assertions(model, document)
            if owners is None:
                owners = _owners(model)
            cases = [
                _case_result(model, owners, test, outcome)
                for test, outcome in zip(document.tests, report.outcomes, strict=True)
            ]
        except KinforgeError as exc:
            diagnostics = exc.diagnostics or (Diagnostic("", "KF103", str(exc)),)
            suites.append(SuiteResult(path.as_posix(), diagnostics=diagnostics))
        except ValueError as exc:
            diagnostic = Diagnostic("/model", "KF307", str(exc))
            suites.append(SuiteResult(path.as_posix(), diagnostics=(diagnostic,)))
        else:
            suites.append(
                SuiteResult(
                    path.as_posix(),
                    tuple(sorted(cases, key=lambda case: case.outcome.name)),
                )
            )
    return RunResult(tuple(suites), allow_unknown)


def render_json(result: RunResult) -> str:
    """Serialize the versioned report with sorted keys and one units declaration."""
    data = asdict(result)
    data.update(
        version="1.0", units=_UNITS, status=result.status, counts=asdict(result.counts)
    )
    for suite in data["suites"]:
        for case in suite["cases"]:
            if not case["outcome"]["details"]:  # only clearance outcomes have any
                del case["outcome"]["details"]
    return json.dumps(_clean(data), sort_keys=True, indent=2, allow_nan=False) + "\n"


def _clean(value: Any) -> Any:
    """Turn ``-0.0`` into ``0.0`` so reports do not depend on the sign of zero."""
    if isinstance(value, float):
        return abs(value) if value == 0 else value
    if isinstance(value, dict):
        return {key: _clean(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_clean(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_clean(item) for item in value)
    return value


def _value_text(value: Value | PoseMargin) -> str:
    if value is None:
        return "unavailable"
    if isinstance(value, (Range, PoseValue, PoseMargin)):
        return json.dumps(_clean(asdict(value)), sort_keys=True)
    return str(_clean(value))


def _message(case: CaseResult) -> str:
    outcome = case.outcome
    fields = [
        f"measured {_value_text(outcome.actual)}",
        f"expected {_value_text(outcome.expected)}",
        f"tolerance {_value_text(outcome.tolerance)}",
    ]
    if case.subject is not None:
        fields.append(f"subject {case.subject}")
    if case.owner_instances:
        fields.append(f"owners {', '.join(case.owner_instances)}")
    if outcome.basis is not None:
        fields.append(f"basis {outcome.basis}")
    if outcome.missing_bodies:
        what = "geometry" if outcome.assertion in _GEOMETRY_KINDS else "mass"
        fields.append(f"missing {what} for {', '.join(outcome.missing_bodies)}")
    fields.extend(outcome.details)
    if outcome.diagnostic is not None:
        fields.append(render_diagnostic(outcome.diagnostic))
    return ", ".join(fields)


def render_text(result: RunResult) -> str:
    """Return a compact summary with details for nonpassing assertions."""
    counts = result.counts
    if counts.tests == 0:
        return f"{result.status.upper()} — 0 tests collected\n"
    lines = [
        f"{result.status.upper()} — {counts.tests} tests, {counts.passed} passed, "
        f"{counts.failures} failed, {counts.errors} errors, {counts.skipped} skipped"
    ]
    for suite in result.suites:
        lines.extend(
            f"ERROR {suite.path} — {render_diagnostic(d)}" for d in suite.diagnostics
        )
        for case in suite.cases:
            disposition = _disposition(case.outcome, result.allow_unknown)
            if disposition != "passed":
                label = {"failures": "FAIL", "errors": "ERROR", "skipped": "SKIP"}[
                    disposition
                ]
                lines.append(
                    f"{label} {suite.path} [{case.outcome.name}] — {_message(case)}"
                )
    return "\n".join(lines) + "\n"


def _xml_text(value: str) -> str:
    return _NON_XML.sub(lambda match: f"\\u{ord(match[0]):04x}", value)


def _xml_counts(counts: Counts) -> dict[str, str]:
    return {
        "tests": str(counts.tests),
        "failures": str(counts.failures),
        "errors": str(counts.errors),
        "skipped": str(counts.skipped),
    }


def render_junit(result: RunResult) -> bytes:
    """Return one XML suite per file, with a synthetic case for invalid input."""
    root = Element("testsuites", _xml_counts(result.counts))
    for suite in result.suites:
        name = _xml_text(suite.path)
        element = SubElement(
            root,
            "testsuite",
            {"name": name, **_xml_counts(_suite_counts(suite, result.allow_unknown))},
        )
        if suite.diagnostics:
            case_element = SubElement(
                element, "testcase", name="suite input", classname=name
            )
            message = [_xml_text(render_diagnostic(d)) for d in suite.diagnostics]
            SubElement(case_element, "error", message=message[0]).text = "\n".join(
                message
            )
        for case in suite.cases:
            case_element = SubElement(
                element, "testcase", name=_xml_text(case.outcome.name), classname=name
            )
            disposition = _disposition(case.outcome, result.allow_unknown)
            if disposition == "passed":
                continue
            tag = {"failures": "failure", "errors": "error", "skipped": "skipped"}[
                disposition
            ]
            detail = _xml_text(_message(case))
            SubElement(case_element, tag, message=detail).text = detail
    return xml_bytes(root)
