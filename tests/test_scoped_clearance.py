"""``min_clearance`` and ``collision_free``: every pair in scope, less the allowed pairs."""

import json
import shutil
from pathlib import Path

import pytest

from kinforge.api import compile, load
from kinforge.assertions import evaluate_assertions, load_assertions
from kinforge.assertions.report import render_text, run_suites
from kinforge.cli import main
from kinforge.errors import SchemaValidationError

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "pedestal_conveyor.json"  # a gap of 0.082 m
UNITS = {"length": "m", "angle": "rad", "mass": "kg"}
PAIR = ("pedestal/pedestal", "conveyor/conveyor")


def write(tmp_path, tests, model=FIXTURE):
    if model.parent != tmp_path:
        shutil.copy(model, tmp_path / model.name)
    path = tmp_path / "cell.tests.json"
    path.write_text(
        json.dumps(
            {"version": "1.0", "model": model.name, "units": UNITS, "tests": tests}
        )
    )
    return path


def run(tmp_path, test, model=FIXTURE):
    path = write(tmp_path, [test], model)
    compiled = compile(load(tmp_path / model.name))
    return evaluate_assertions(compiled, load_assertions(path)).outcomes[0]


def min_clearance(expected, **subject):
    return {
        "name": "min",
        "assertion": "min_clearance",
        "subject": subject,
        "expected": expected,
    }


def collision_free(**subject):
    return {"name": "free", "assertion": "collision_free", "subject": subject}


def allowed(reason="the cell is built this tight on purpose"):
    return [{"a": PAIR[0], "b": PAIR[1], "reason": reason}]


def cubes(tmp_path, gap):
    """Two unit boxes whose faces are ``gap`` metres apart (negative: they overlap)."""
    body = lambda name: {  # noqa: E731
        "name": name,
        "mass": 1.0,
        "collision": {"type": "box", "size": [1, 1, 1]},
    }
    doc = {
        "version": "1.0",
        "model": {"bodies": [body("a"), body("b")], "joints": [], "frames": []},
        "assemblies": [
            {"name": n, "root": n, "bodies": [n], "joints": []} for n in ("a", "b")
        ],
        "instances": [
            {"name": "left", "assembly": "a"},
            {"name": "right", "assembly": "b", "pose": {"xyz": [1 + gap, 0, 0]}},
        ],
    }
    path = tmp_path / f"cubes_{gap}.json"
    path.write_text(json.dumps(doc))
    return path


# --- min_clearance -------------------------------------------------------------------


def test_the_closest_pair_is_measured_and_reported_like_clearance(tmp_path):
    ok = run(tmp_path, min_clearance(0.05))
    assert ok.status == "pass" and ok.actual == pytest.approx(0.082)
    bad = run(tmp_path, min_clearance(0.15))
    assert bad.status == "fail" and bad.actual == pytest.approx(0.082)
    first, repair = bad.details
    assert "conveyor/conveyor and pedestal/pedestal are 0.0820 m apart" in first
    assert "0.0680 m short of 0.1500 m" in first
    assert "placements /instances/1 and /instances/0" in first
    assert repair.startswith("smallest repair: move ")


def test_an_allowed_pair_is_excused_and_a_reason_is_mandatory(tmp_path):
    result = run(tmp_path, min_clearance(0.15, allowed_pairs=allowed()))
    assert result.status == "pass"
    # the excused pair is not measured, so nothing else is closer than the search range
    assert result.actual is None
    blank = write(tmp_path, [min_clearance(0.15, allowed_pairs=allowed(reason="  "))])
    with pytest.raises(SchemaValidationError) as caught:
        load_assertions(blank)
    (issue,) = caught.value.diagnostics
    assert issue.code == "KF103" and "needs a reason" in issue.message
    assert issue.pointer.endswith("/allowed_pairs/0/reason")


def test_the_scope_selects_placements_and_unknown_names_are_located(tmp_path):
    only_pedestal = run(tmp_path, min_clearance(0.15, instances=["pedestal"]))
    assert only_pedestal.status == "fail"  # one side of the pair is in scope
    missing = run(tmp_path, min_clearance(0.15, instances=["nope"]))
    assert missing.status == "error"
    assert missing.diagnostic.pointer == "/tests/0/subject/instances/0"
    ghost = run(
        tmp_path,
        min_clearance(
            0.0, allowed_pairs=[{"a": "pedestal/pedestal", "b": "ghost", "reason": "x"}]
        ),
    )
    assert ghost.status == "error"
    assert ghost.diagnostic.pointer == "/tests/0/subject/allowed_pairs/0/b"


@pytest.mark.parametrize(
    "minimum,tolerance,status",
    [(0.082, 0.0, "pass"), (0.0821, 0.001, "pass"), (0.0841, 0.001, "fail")],
)
def test_the_boundary_and_the_tolerance(tmp_path, minimum, tolerance, status):
    test = {**min_clearance(minimum), "tolerance": tolerance}
    assert run(tmp_path, test).status == status


# --- collision_free ------------------------------------------------------------------


@pytest.mark.parametrize("gap,status", [(0.082, "pass"), (0.0, "pass"), (-0.1, "fail")])
def test_touching_is_free_and_penetration_is_not(tmp_path, gap, status):
    model = cubes(tmp_path, gap)
    result = run(tmp_path, collision_free(), model=model)
    assert result.status == status
    assert result.expected == 0.0
    if status == "fail":
        assert result.actual == pytest.approx(-0.1)
        assert "m apart" in result.details[0]
        assert "0.1000 m short of 0.0000 m" in result.details[0]


def test_collision_free_takes_the_same_allowed_pairs(tmp_path):
    model = cubes(tmp_path, -0.1)
    bad = run(tmp_path, collision_free(), model=model)
    assert bad.status == "fail"
    pair = [{"a": "left/a", "b": "right/b", "reason": "the bin sits in the slot"}]
    assert (
        run(tmp_path, collision_free(allowed_pairs=pair), model=model).status == "pass"
    )


def test_the_warehouse_contacts_are_free_but_not_cleared(tmp_path):
    model = ROOT / "examples" / "warehouse_world.json"
    free = run(tmp_path, collision_free(), model=model)
    assert (free.status, free.actual) == ("pass", 0.0)  # touching is allowed
    assert run(tmp_path, min_clearance(0.0), model=model).status == "pass"
    cleared = run(tmp_path, min_clearance(0.01), model=model)
    assert (
        cleared.status == "fail" and cleared.actual == 0.0
    )  # contacts are not clearance


# --- unknown, reports, CLI -----------------------------------------------------------


def test_a_mesh_in_scope_makes_a_passing_result_unknown(tmp_path):
    doc = json.loads(FIXTURE.read_text())
    doc["model"]["bodies"][1]["collision"] = {"type": "mesh", "uri": "x.stl"}
    doc["model"]["bodies"][1].pop("visual", None)
    model = tmp_path / "with_mesh.json"
    model.write_text(json.dumps(doc))
    result = run(tmp_path, collision_free(), model=model)
    assert result.status == "unknown" and result.missing_bodies
    path = tmp_path / "cell.tests.json"
    text = render_text(run_suites(compile(load(model)), [path]))
    assert "missing geometry for" in text


def test_the_command_line_fails_with_status_5_and_names_the_requirement(
    tmp_path, capsys
):
    path = write(tmp_path, [min_clearance(0.15)])
    assert main(["test", str(path)]) == 5
    out = capsys.readouterr().out
    assert "FAIL" in out and "0.0680 m short of 0.1500 m" in out
    assert "subject every placement" in out
    ok = write(tmp_path, [min_clearance(0.15, allowed_pairs=allowed())])
    assert main(["test", str(ok)]) == 0
    assert main(["test", str(ok), "--format", "json"]) == 0
