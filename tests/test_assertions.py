"""Test the assertion document and evaluator against independent expectations."""

import json
from dataclasses import FrozenInstanceError, replace
from math import pi
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from kinforge.assertions import AssertionDocument, evaluate_assertions, load_assertions
from kinforge.assertions.document import json_schema
from kinforge.assertions.evaluate import PoseValue, Range
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.errors import SchemaValidationError
from kinforge.parser.models_v1 import DocumentV1

ROOT = Path(__file__).resolve().parents[1]
DUAL_ARM = ROOT / "examples/dual_arm.json"
MOVED = ROOT / "tests/fixtures/dual_arm_moved.json"
UNITS = {"length": "m", "angle": "rad", "mass": "kg"}


def _model(path: Path = DUAL_ARM):
    return compile_v1(DocumentV1.model_validate_json(path.read_text()))


def _document(*tests: dict[str, Any], **fields: Any) -> dict[str, Any]:
    return {
        "version": "1.0",
        "model": "dual_arm.json",
        "units": UNITS,
        "tests": list(tests),
        **fields,
    }


def _pose(subject, xyz, yaw=0.0, *, relative_to=None, state="default"):
    return {
        "name": "pose",
        "assertion": "pose",
        "subject": subject,
        "relative_to": relative_to,
        "state": state,
        "expected": {"xyz": xyz, "rpy": [0, 0, yaw]},
        "tolerance": {"length": 1e-9, "angle": 1e-9},
    }


def _evaluate(*tests, path=DUAL_ARM, **fields):
    return evaluate_assertions(
        _model(path), AssertionDocument.model_validate(_document(*tests, **fields))
    )


@pytest.mark.parametrize("state", ["zero", "default"])
@pytest.mark.parametrize(
    "target,basis,baseline,moved,yaw",
    [
        ("left/marker", None, (0.4, 0, 0), (0.4, 0, 0), 0),
        ("right/base", None, (2, 0, 0), (2.25, 0, 0), pi / 2),
        ("right/marker", None, (2, 0.4, 0), (2.25, 0.4, 0), pi / 2),
        ("right/marker", "right/base", (0.4, 0, 0), (0.4, 0, 0), 0),
        ("right/marker", "left/marker", (1.6, 0.4, 0), (1.85, 0.4, 0), pi / 2),
    ],
)
def test_dual_arm_reference_table(state, target, basis, baseline, moved, yaw):
    """Match the README poses for both models and both built-in states."""
    for path, xyz in [(DUAL_ARM, baseline), (MOVED, moved)]:
        (outcome,) = _evaluate(
            _pose(target, xyz, yaw, relative_to=basis, state=state), path=path
        ).outcomes
        assert outcome.status == "pass"
        assert outcome.basis == (basis or "world")
        assert outcome.pointer == "/tests/0"


def test_failed_pose_reports_actual():
    """Report the marker's measured pose after moving the right arm."""
    (outcome,) = _evaluate(
        _pose("right/marker", [2, 0.4, 0], pi / 2), path=MOVED
    ).outcomes
    assert outcome.status == "fail"
    assert isinstance(outcome.actual, PoseValue)
    assert outcome.actual.xyz == pytest.approx((2.25, 0.4, 0))
    assert outcome.actual.rpy == pytest.approx((0, 0, pi / 2))


def test_separate_position_and_orientation_assertions():
    """Measure linear distance and rotation angle independently."""
    position = {
        "name": "position",
        "assertion": "frame_position",
        "subject": "right/marker",
        "expected": [2, 0.4, 0],
        "tolerance": 0.24,
    }
    orientation = {
        "name": "orientation",
        "assertion": "frame_orientation",
        "subject": "right/marker",
        "expected": [0, 0, 0],
        "tolerance": 1.5,
    }
    linear, angular = _evaluate(position, orientation, path=MOVED).outcomes
    assert (linear.status, angular.status) == ("fail", "fail")
    assert linear.actual == pytest.approx((2.25, 0.4, 0))
    assert angular.actual == pytest.approx((0, 0, pi / 2))
    position["tolerance"] = 0.25
    orientation["expected"] = [0, 0, -3 * pi / 2]
    orientation["tolerance"] = 1e-12
    assert all(
        item.status == "pass"
        for item in _evaluate(position, orientation, path=MOVED).outcomes
    )


def test_named_override_with_local_joint_and_body_names():
    """Resolve an industrial-arm joint via membership and its body by local name."""
    case = {
        "name": "source",
        "assertion": "joint_state_source",
        "subject": "joint_2_shoulder_pitch",
        "state": "parked",
    }
    report = _evaluate(
        case,
        {
            **_pose("upper_arm", [0, 0, 0.35], relative_to="shoulder", state="parked"),
            "expected": {"xyz": [0, 0, 0.35], "rpy": [0, 0.2, 0]},
        },
        path=ROOT / "examples/industrial_arm.json",
        states={
            "parked": {
                "mode": "zero",
                "overrides": {"arm1": {"joint_2_shoulder_pitch": 0.2}},
            }
        },
    )
    outcome, pose = report.outcomes
    assert (outcome.status, outcome.actual) == ("fail", "override")
    assert pose.status == "pass"


def test_named_override_changes_pose():
    """Use an override for one arm and the default initial state for the other."""
    both = _evaluate(
        {
            **_pose("right/tool0", [2, 0, 0.25], pi / 2, state="right_zero"),
            "name": "right",
        },
        {
            **_pose("left/tool0", [0, 0, 0.25], pi / 2, state="right_zero"),
            "name": "left",
        },
        states={"right_zero": {"overrides": {"right": {"shoulder": 0}}}},
    )
    assert [item.status for item in both.outcomes] == ["pass", "pass"]


def _mass(subject, lower=7, upper=7):
    return {
        "name": "mass",
        "assertion": "mass_total",
        "subject": subject,
        "expected": {"lower": lower, "upper": upper},
    }


def test_mass_selections_and_unknown():
    """Use physical bodies, count overlaps once and preserve unknown masses."""
    selection = _mass({"instances": ["left_arm"], "bodies": ["left/base"]})
    assert _evaluate(selection).outcomes[0].status == "pass"
    (body,) = _evaluate(_mass({"bodies": ["left/base"]}, 4, 4)).outcomes
    assert (body.status, body.actual) == ("fail", 5.0)
    assert (
        _evaluate(_mass({"bodies": ["left/base"]}, 5, 5)).outcomes[0].status == "pass"
    )

    model = _model()
    model.bodies["left/base"] = replace(model.bodies["left/base"], mass=None)
    (outcome,) = evaluate_assertions(
        model, AssertionDocument.model_validate(_document(selection))
    ).outcomes
    assert (outcome.status, outcome.actual) == ("unknown", None)
    assert outcome.missing_bodies == ("left/base",)


def test_joint_limits_modes_and_measured_failure():
    """Compare both bounds and include the measured range in the report."""
    case = {
        "name": "limits",
        "assertion": "joint_limits",
        "subject": "left/shoulder",
        "expected": {"lower": -3.0, "upper": 3.0},
    }
    assert _evaluate(case).outcomes[0].status == "pass"
    case["comparison"] = "equal"
    (outcome,) = _evaluate(case).outcomes
    assert outcome.status == "fail"
    assert outcome.actual == Range(-3.14, 3.14)
    case["tolerance"] = 0.15
    assert _evaluate(case).outcomes[0].status == "pass"


def test_joint_state_source_and_frozen_report():
    """Report initial, zero and overridden state sources separately."""
    case = {
        "name": "source",
        "assertion": "joint_state_source",
        "subject": "right/shoulder",
    }
    report = _evaluate(case, {**case, "name": "zero", "state": "zero"})
    initial, zero = report.outcomes
    assert (initial.status, initial.actual) == ("pass", "initial_joints")
    assert (zero.status, zero.actual) == ("fail", "zero")
    data = json.loads(report.to_json())
    assert data["units"] == UNITS
    assert report.to_json() == json.dumps(data, sort_keys=True, indent=2)
    with pytest.raises(FrozenInstanceError):
        initial.status = "fail"
    with pytest.raises(FrozenInstanceError):
        report.outcomes = ()


@pytest.mark.parametrize(
    "case,fields,code,location",
    [
        (_pose("marker", [0, 0, 0]), {}, "KF207", "/tests/0/subject"),
        (
            _pose("left/marker", [0, 0, 0], relative_to="missing"),
            {},
            "KF103",
            "/tests/0/relative_to",
        ),
        (
            _pose("left/marker", [0, 0, 0], state="missing"),
            {},
            "KF103",
            "/tests/0/state",
        ),
        (
            _mass({"instances": ["missing"]}),
            {},
            "KF103",
            "/tests/0/subject/instances/0",
        ),
        (
            _pose("left/marker", [0, 0, 0], state="bad"),
            {"states": {"bad": {"overrides": {"right": {"missing": 0}}}}},
            "KF103",
            "/states/bad/overrides/right/missing",
        ),
        (
            _pose("left/marker", [0, 0, 0], state="bad"),
            {"states": {"bad": {"overrides": {"right": {"shoulder": 5}}}}},
            "KF103",
            "/states/bad/overrides/right/shoulder",
        ),
    ],
)
def test_configuration_error(case, fields, code, location):
    """Report selector and override errors at the source field."""
    (outcome,) = _evaluate(case, **fields).outcomes
    assert outcome.status == "error"
    assert outcome.diagnostic is not None
    assert (outcome.diagnostic.code, outcome.diagnostic.pointer) == (code, location)


@pytest.mark.parametrize(
    "data,location",
    [
        (_document(version="2.0"), "/version"),
        (_document(model="/dual_arm.json"), "/model"),
        (_document(units={**UNITS, "angle": "deg"}), "/units/angle"),
        (_document(typo=True), "/typo"),
        (_document({**_pose("left/marker", [0, 0, 0]), "typo": True}), "/tests/0/typo"),
        (_document({"assertion": "typo"}), "/tests/0/assertion"),
        (
            _document(
                _pose("left/marker", [0, 0, 0]), _pose("right/marker", [0, 0, 0])
            ),
            "/tests/1/name",
        ),
        (_document(_mass({"instances": ["right"]}, 10, 2)), "/tests/0/expected/upper"),
        (_document(_mass({"instances": ["right"]}, -1, 2)), "/tests/0/expected/lower"),
        (_document(_mass({})), "/tests/0/subject"),
        (_document(states={"zero": {}}), "/states/zero"),
        (
            _document(
                {
                    **_pose("left/marker", [0, 0, 0]),
                    "tolerance": {"length": -1, "angle": 0},
                }
            ),
            "/tests/0/tolerance/length",
        ),
    ],
)
def test_malformed_files(tmp_path, data, location):
    """Translate Pydantic errors to KF103 with pointers into the JSON file."""
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(data))
    with pytest.raises(SchemaValidationError) as exc:
        load_assertions(path)
    assert [(item.code, item.pointer) for item in exc.value.diagnostics] == [
        ("KF103", location)
    ]


def test_checked_in_schema_matches_generator():
    """Detect drift between the validation model and the packaged schema."""
    path = ROOT / "kinforge/schema/test-v1.json"
    expected = (json.dumps(json_schema(), indent=2, sort_keys=True) + "\n").encode(
        "utf-8"
    )
    assert path.read_bytes() == expected, (
        "Regenerate from the repository root with "
        "`python -m kinforge.assertions.generate_schema`."
    )


def test_schema_and_file_round_trip(tmp_path):
    """Keep the bundled schema usable with the JSON file loader."""
    schema = json.loads((ROOT / "kinforge/schema/test-v1.json").read_text())
    Draft202012Validator.check_schema(schema)
    data = _document(_pose("left/marker", [0.4, 0, 0]))
    Draft202012Validator(schema).validate(data)
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(data))
    assert (
        evaluate_assertions(_model(), load_assertions(path)).outcomes[0].status
        == "pass"
    )


def test_mass_total_uses_the_inertial_mass_of_a_body_without_a_mass(tmp_path):
    from kinforge.api import compile, load

    model = tmp_path / "m.json"
    model.write_text(
        json.dumps(
            {
                "version": "1.1",
                "model": {
                    "bodies": [
                        {
                            "name": "b",
                            "collision": {"type": "box", "size": [1, 1, 1]},
                            "inertial": {"mass": 3.0, "from": "collision"},
                        }
                    ]
                },
            }
        )
    )
    suite = tmp_path / "s.json"
    suite.write_text(
        json.dumps(
            {
                "version": "1.0",
                "model": "m.json",
                "units": {"length": "m", "angle": "rad", "mass": "kg"},
                "tests": [
                    {
                        "name": "mass",
                        "assertion": "mass_total",
                        "subject": {"bodies": ["b"]},
                        "expected": {"lower": 3.0, "upper": 3.0},
                    }
                ],
            }
        )
    )
    outcome = evaluate_assertions(
        compile(load(model)), load_assertions(suite)
    ).outcomes[0]
    assert outcome.status == "pass" and outcome.actual == 3.0
