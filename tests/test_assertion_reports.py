"""Check agreement between the assertion runner's three report formats."""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from defusedxml.ElementTree import fromstring
from jsonschema import Draft202012Validator

from kinforge.assertions import evaluate_assertions, load_assertions
from kinforge.assertions.report import (
    RunResult,
    SuiteResult,
    render_json,
    render_junit,
    render_text,
    run_suites,
)
from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.parser.models_v1 import DocumentV1

ROOT = Path(__file__).resolve().parents[1]
UNITS = {"length": "m", "angle": "rad", "mass": "kg"}
SPECIAL_NAME = 'marker < & "check"'


def _model(*, moved: bool = False) -> CompiledModel:
    path = ROOT / (
        "tests/fixtures/dual_arm_moved.json" if moved else "examples/dual_arm.json"
    )
    return compile_v1(DocumentV1.model_validate_json(path.read_text(encoding="utf-8")))


def _suite(path: Path, *tests: dict[str, Any]) -> Path:
    data = {"version": "1.0", "model": "dual_arm.json", "units": UNITS, "tests": tests}
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _position(
    name: str, subject: str, xyz: tuple[float, float, float]
) -> dict[str, Any]:
    return {
        "name": name,
        "assertion": "frame_position",
        "subject": subject,
        "expected": xyz,
        "tolerance": 1e-9,
    }


def _checked_json(result: RunResult) -> dict[str, Any]:
    schema = json.loads(
        (ROOT / "kinforge/schema/test-report-v1.json").read_text(encoding="utf-8")
    )
    Draft202012Validator.check_schema(schema)
    data = json.loads(render_json(result))
    Draft202012Validator(schema).validate(data)
    return data


def test_dual_arm_reports_passes_then_a_failure_on_the_moved_arm(
    tmp_path: Path,
) -> None:
    first = _suite(
        tmp_path / "a.json",
        _position("z marker", "left/marker", (0.4, 0, 0)),
        _position("a base", "left/base", (0, 0, 0)),
    )
    second = _suite(
        tmp_path / 'b<&".json',
        _position(SPECIAL_NAME, "right/marker", (2, 0.4, 0)),
    )
    assert run_suites(_model(), [first, second]).status == "pass"
    result = run_suites(_model(moved=True), [second, first, first])
    repeat = run_suites(_model(moved=True), [first, second])
    assert result.status == "fail"
    for render in (render_json, render_junit, render_text):
        assert render(result) == render(repeat)

    data = _checked_json(result)
    assert data["units"] == UNITS
    assert render_json(result).count('"units"') == 1
    assert render_json(result) == json.dumps(data, indent=2, sort_keys=True) + "\n"
    assert data["counts"] == {
        "tests": 3,
        "passed": 2,
        "failures": 1,
        "errors": 0,
        "skipped": 0,
    }
    assert data["status"] == "fail"
    assert data["suites"][1]["cases"][0]["outcome"]["actual"] == pytest.approx(
        [2.25, 0.4, 0]
    )
    assert data["suites"][1]["cases"][0]["owner_instances"] == ["right"]

    root = fromstring(render_junit(result))
    assert root.tag == "testsuites"
    assert root.attrib == {"tests": "3", "failures": "1", "errors": "0", "skipped": "0"}
    passed, failed = root.findall("testsuite")
    assert passed.attrib["name"] == first.as_posix()
    assert failed.attrib["name"] == second.as_posix()
    assert passed.attrib["tests"] == "2"
    assert passed.attrib["failures"] == "0"
    assert [test.attrib["name"] for test in passed.findall("testcase")] == [
        "a base",
        "z marker",
    ]
    (failed_case,) = failed.findall("testcase")
    assert failed_case.attrib["name"] == SPECIAL_NAME
    assert failed.attrib["failures"] == "1"
    failure = failed_case.find("failure")
    assert failure is not None
    message = failure.attrib["message"]
    for detail in (
        "measured (2.25",
        "expected (2.0, 0.4, 0.0)",
        "tolerance 1e-09",
        "subject right/marker",
        "owners right",
        "basis world",
    ):
        assert detail in message
        assert detail in render_text(result)
    assert "3 tests, 2 passed, 1 failed, 0 errors, 0 skipped" in render_text(result)


@pytest.mark.parametrize("allow_unknown", [False, True])
def test_missing_mass_counts_as_failure_or_skip(
    tmp_path: Path, allow_unknown: bool
) -> None:
    path = _suite(
        tmp_path / "mass.json",
        {
            "name": "mass",
            "assertion": "mass_total",
            "subject": {"instances": ["left_arm"]},
            "expected": {"lower": 7, "upper": 7},
        },
    )
    model = _model()
    model.bodies["left/base"] = replace(model.bodies["left/base"], mass=None)
    result = run_suites(model, [path], allow_unknown=allow_unknown)
    data = _checked_json(result)
    assert data["suites"][0]["cases"][0]["outcome"]["status"] == "unknown"
    assert data["counts"]["failures"] == int(not allow_unknown)
    assert data["counts"]["skipped"] == int(allow_unknown)
    assert result.status == ("pass" if allow_unknown else "fail")
    xml = fromstring(render_junit(result))
    tag = "skipped" if allow_unknown else "failure"
    entry = xml.find(f"./testsuite/testcase/{tag}")
    assert entry is not None
    assert "missing mass for left/base" in entry.attrib["message"]
    assert "missing mass for left/base" in render_text(result)


def test_suite_and_evaluation_errors_are_separate_from_failures(tmp_path: Path) -> None:
    malformed = _suite(tmp_path / "a.json", {"name": "bad", "assertion": "missing"})
    valid = _suite(
        tmp_path / "b.json",
        _position("bad subject", "missing", (0, 0, 0)),
        _position("bad expectation", "left/marker", (9, 0, 0)),
        _position("pass", "left/marker", (0.4, 0, 0)),
    )
    result = run_suites(_model(), [valid, malformed])
    assert result.status == "error"
    data = _checked_json(result)
    assert data["counts"] == {
        "tests": 4,
        "passed": 1,
        "failures": 1,
        "errors": 2,
        "skipped": 0,
    }
    assert data["suites"][0]["diagnostics"][0]["pointer"] == "/tests/0/assertion"

    root = fromstring(render_junit(result))
    assert root.attrib["errors"] == "2"
    invalid_suite, valid_suite = root.findall("testsuite")
    assert invalid_suite.attrib["tests"] == "1"
    assert valid_suite.attrib["tests"] == "3"
    errors = [element.attrib["message"] for element in root.findall(".//error")]
    assert "/tests/0/assertion" in errors[0]
    assert "/tests/0/subject" in errors[1]
    assert "/tests/0/assertion" in render_text(result)


def test_existing_assertion_report_and_xml_incompatible_name(tmp_path: Path) -> None:
    path = _suite(
        tmp_path / "suite.json", _position("name\x00", "left/marker", (0.4, 0, 0))
    )
    report = evaluate_assertions(_model(), load_assertions(path))
    result = RunResult((SuiteResult.from_report(path, report),))
    assert result.status == "pass"
    xml_case = fromstring(render_junit(result)).find("./testsuite/testcase")
    assert xml_case is not None
    assert xml_case.attrib["name"] == r"name\u0000"
    outcome = _checked_json(result)["suites"][0]["cases"][0]["outcome"]
    assert outcome["name"] == "name\x00"


@pytest.mark.parametrize("with_suite", [False, True])
def test_empty_run_is_an_error(tmp_path: Path, with_suite: bool) -> None:
    paths = [_suite(tmp_path / "empty.json")] if with_suite else []
    result = run_suites(_model(), paths)
    assert result.status == "error"
    assert render_text(result) == "ERROR — 0 tests collected\n"
    assert fromstring(render_junit(result)).attrib["tests"] == "0"
    assert _checked_json(result)["counts"]["tests"] == 0
