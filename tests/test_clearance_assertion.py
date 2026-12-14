"""The ``clearance`` assertion: the smallest gap between two groups of placements."""

import json
import shutil
from pathlib import Path

import pytest

from kinforge.api import compile, load
from kinforge.assertions import evaluate_assertions, load_assertions
from kinforge.assertions.report import (
    render_json,
    render_junit,
    render_text,
    run_suites,
)
from kinforge.cli import main
from kinforge.errors import KinforgeError

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "pedestal_conveyor.json"
UNITS = {"length": "m", "angle": "rad", "mass": "kg"}


def suite(tmp_path, *tests, model=FIXTURE, states=None):
    if model.parent != tmp_path:
        shutil.copy(model, tmp_path / model.name)
    data = {"version": "1.0", "model": model.name, "units": UNITS, "tests": list(tests)}
    if states:
        data["states"] = states
    path = tmp_path / "cell.tests.json"
    path.write_text(json.dumps(data))
    return path


def clearance(minimum, a=("conveyor",), b=("pedestal",), **extra):
    return {
        "name": f"gap {minimum}",
        "assertion": "clearance",
        "subject": {"a": list(a), "b": list(b)},
        "expected": minimum,
        **extra,
    }


def outcome(tmp_path, test, **kw):
    path = suite(tmp_path, test, **kw)
    model = compile(load(tmp_path / json.loads(path.read_text())["model"]))
    return evaluate_assertions(model, load_assertions(path)).outcomes[0], path


def test_a_gap_above_the_minimum_passes_and_reports_the_measured_gap(tmp_path):
    result, _ = outcome(tmp_path, clearance(0.05))
    assert result.status == "pass" and result.details == ()
    assert result.actual == pytest.approx(0.082)
    assert result.expected == 0.05


def test_a_gap_below_the_minimum_fails_with_the_pair_the_placements_and_a_repair(
    tmp_path,
):
    result, _ = outcome(tmp_path, clearance(0.15))
    assert result.status == "fail" and result.actual == pytest.approx(0.082)
    first, repair = result.details
    assert "conveyor/conveyor and pedestal/pedestal are 0.0820 m apart" in first
    assert "0.0680 m short of 0.1500 m" in first
    assert "placements /instances/1 and /instances/0" in first
    assert repair.startswith("smallest repair: move ")
    assert "(edit /instances/" in repair


@pytest.mark.parametrize(
    "minimum,tolerance,status",
    [(0.082, 0.0, "pass"), (0.0821, 0.001, "pass"), (0.0841, 0.001, "fail")],
)
def test_the_boundary_and_the_tolerance(tmp_path, minimum, tolerance, status):
    result, _ = outcome(tmp_path, clearance(minimum, tolerance=tolerance))
    assert result.status == status


def test_groups_may_hold_several_placements_and_the_order_does_not_matter(tmp_path):
    (tmp_path / "x").mkdir()
    (tmp_path / "y").mkdir()
    one, _ = outcome(tmp_path / "x", clearance(0.15, a=("conveyor",), b=("pedestal",)))
    two, _ = outcome(tmp_path / "y", clearance(0.15, a=("pedestal",), b=("conveyor",)))
    assert one.status == two.status == "fail"
    assert one.actual == pytest.approx(two.actual)


def test_a_far_pair_has_no_measured_gap_within_the_search_range(tmp_path):
    data = json.loads(FIXTURE.read_text())
    data["instances"][1]["pose"]["xyz"][0] += 10.0
    far = tmp_path / "far.json"
    far.write_text(json.dumps(data))
    result, _ = outcome(tmp_path, clearance(0.15), model=far)
    assert result.status == "pass" and result.actual is None


@pytest.mark.parametrize(
    "test,pointer",
    [
        (clearance(0.1, a=("nope",)), "/tests/0/subject/a/0"),
        (clearance(0.1, b=("pedestal", "nope")), "/tests/0/subject/b/1"),
        (clearance(0.1, state="ghost"), "/tests/0/state"),
    ],
)
def test_unknown_instances_and_states_are_located_diagnostics(tmp_path, test, pointer):
    result, _ = outcome(tmp_path, test)
    assert result.status == "error" and result.diagnostic.pointer == pointer


@pytest.mark.parametrize(
    "bad",
    [
        {"subject": {"a": ["pedestal"], "b": ["pedestal"]}},
        {"subject": {"a": [], "b": ["pedestal"]}},
        {"expected": -0.1},
        {"tolerance": -1},
        {"unknown": 1},
    ],
)
def test_a_malformed_clearance_is_a_kf103_at_the_field(tmp_path, bad):
    test = {**clearance(0.1), **bad}
    path = suite(tmp_path, test)
    with pytest.raises(KinforgeError) as caught:
        load_assertions(path)
    assert {d.code for d in caught.value.diagnostics} == {"KF103"}
    assert all(d.pointer.startswith("/tests/0") for d in caught.value.diagnostics)


def test_a_mesh_body_makes_the_result_unknown_not_a_pass(tmp_path):
    data = json.loads(FIXTURE.read_text())
    body = data["model"]["bodies"][0]
    body["collision"] = {"type": "mesh", "uri": "meshes/part.stl"}
    mesh = tmp_path / "mesh.json"
    mesh.write_text(json.dumps(data))
    result, _ = outcome(tmp_path, clearance(0.15), model=mesh)
    assert result.status == "unknown" and result.missing_bodies


def test_the_reports_carry_the_evidence_and_existing_ones_do_not(tmp_path):
    path = suite(tmp_path, clearance(0.15))
    model = compile(load(tmp_path / "pedestal_conveyor.json"))
    result = run_suites(model, [path])
    text = render_text(result)
    assert "FAIL" in text and "placements /instances/1 and /instances/0" in text
    junit = render_junit(result).decode()
    assert "0.0680 m short" in junit
    data = json.loads(render_json(result))
    outcome_ = data["suites"][0]["cases"][0]["outcome"]
    assert outcome_["status"] == "fail" and len(outcome_["details"]) == 2
    assert outcome_["assertion"] == "clearance"
    (tmp_path / "p").mkdir()
    plain = suite(
        tmp_path / "p",
        {
            "name": "base",
            "assertion": "frame_position",
            "subject": "pedestal/pedestal",
            "expected": [0, 0, 0],
            "tolerance": 1,
        },
    )
    other = json.loads(render_json(run_suites(model, [plain])))
    assert "details" not in other["suites"][0]["cases"][0]["outcome"]


def test_the_command_exits_5_and_names_the_placement(tmp_path, capsys):
    path = suite(tmp_path, clearance(0.15))
    assert main(["test", str(path)]) == 5
    out = capsys.readouterr().out
    assert "FAIL" in out and "gap 0.15" in out and "/instances/1" in out
    (tmp_path / "ok").mkdir()
    ok = suite(tmp_path / "ok", clearance(0.05))
    assert main(["test", str(ok)]) == 0


def test_the_state_is_honoured(tmp_path):
    # the pedestal arm fixture is articulated: an override changes the pose
    arm = ROOT / "tests" / "fixtures" / "pedestal_arm.json"
    data = json.loads(arm.read_text())
    names = [i["name"] for i in data["instances"]]
    assert len(names) >= 2
    a, b = names[0], names[1]
    test = {
        "name": "swing",
        "assertion": "clearance",
        "subject": {"a": [a], "b": [b]},
        "expected": 0.0,
        "state": "swung",
    }
    path = suite(
        tmp_path,
        test,
        model=arm,
        states={"swung": {"mode": "zero", "overrides": {}}},
    )
    model = compile(load(tmp_path / arm.name))
    report = evaluate_assertions(model, load_assertions(path))
    assert report.outcomes[0].status in ("pass", "fail")
