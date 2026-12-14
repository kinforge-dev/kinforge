"""The two-arm palletizing cell and its deliberate regression (#53)."""

import json
import shutil
from pathlib import Path

import pytest

from kinforge import api
from kinforge.analysis import explain_overlaps
from kinforge.assertions.report import render_text, run_suites
from kinforge.cli import main
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.review.diff import compare
from kinforge.review.impact import analyze

ROOT = Path(__file__).resolve().parents[1]
CELL = ROOT / "examples" / "palletizing_cell"
NAMES = ("cell", "cell_bad", "cell_fixed")
ARMS = ("arm_a", "arm_b")


def model(name):
    return api.compile(api.load(CELL / f"{name}.json"))


def suite_result(name):
    return run_suites(model(name), [CELL / f"{name}.tests.json"])


def authored(name):
    return json.loads((CELL / f"{name}.json").read_text())


def flatten(value, prefix=""):
    """Every leaf of a JSON value with its pointer, for a field-by-field diff."""
    if isinstance(value, dict):
        for key in sorted(value):
            yield from flatten(value[key], f"{prefix}/{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from flatten(item, f"{prefix}/{index}")
    else:
        yield prefix, value


def test_the_baseline_passes_every_test():
    result = suite_result("cell")
    assert result.status == "pass" and result.counts.tests == 5
    assert render_text(result).startswith("PASS")


def test_the_bad_variant_fails_exactly_the_named_clearance_at_the_moved_placement():
    result = suite_result("cell_bad")
    failed = [c for s in result.suites for c in s.cases if c.outcome.status != "pass"]
    (case,) = failed
    outcome = case.outcome
    assert outcome.name == "Outfeed clears the south arm"
    assert outcome.assertion == "clearance" and outcome.status == "fail"
    assert outcome.actual == pytest.approx(0.15) and outcome.expected == 0.2
    pair, repair = outcome.details[0], outcome.details[-1]
    assert "arm_b/pedestal and outfeed/frame are 0.1500 m apart" in pair
    assert "0.0500 m short of 0.2000 m" in pair
    # the arm is placement 6, the outfeed placement 3: the one that was edited
    assert "/instances/6 and /instances/3" in pair
    assert repair == (
        "smallest repair: move outfeed/frame by (0.0, 0.05, 0.0) m (edit /instances/3)"
    )
    assert case.owner_instances == ("arm_b", "outfeed")


def test_the_repaired_variant_passes_again():
    result = suite_result("cell_fixed")
    assert result.status == "pass"
    gap = [
        c for s in result.suites for c in s.cases if c.outcome.assertion == "clearance"
    ]
    assert gap[0].outcome.actual == pytest.approx(0.205)


def test_the_command_line_agrees(capsys):
    assert main(["test", str(CELL / "cell.tests.json")]) == 0
    assert main(["test", str(CELL / "cell_bad.tests.json")]) == 5
    assert "[Outfeed clears the south arm]" in capsys.readouterr().out
    assert main(["test", str(CELL / "cell_fixed.tests.json")]) == 0


@pytest.mark.parametrize(
    "variant,field,value",
    [
        ("cell_bad", "/instances/3/attach/mate/xyz/1", -0.12),
        ("cell_fixed", "/instances/3/attach/mate/xyz/1", -0.065),
    ],
)
def test_each_variant_differs_from_the_baseline_in_one_field(variant, field, value):
    base = dict(flatten(authored("cell")))
    other = dict(flatten(authored(variant)))
    changed = {
        key
        for key in base.keys() | other.keys()
        if base.get(key, "<absent>") != other.get(key, "<absent>")
    }
    # the baseline has no mate at all: the variant adds the xyz list (three leaves)
    assert changed == {
        "/instances/3/attach/mate/xyz/0",
        "/instances/3/attach/mate/xyz/1",
        "/instances/3/attach/mate/xyz/2",
    }
    assert other[field] == value


def test_the_semantic_diff_names_one_placement_and_only_the_outfeed_moves():
    result = compare(CELL / "cell.json", CELL / "cell_bad.json")
    changes = {(c.kind, c.identity, c.field) for c in result.changes}
    assert {c for c in changes if c[1] != "outfeed"} == set()
    assert {c[2] for c in changes} == {"attach/mate/xyz/1"}
    impact = analyze(result)
    moved = {i.instance for i in impact.impacts if i.status == "moved"}
    assert moved == {"outfeed"}


@pytest.mark.parametrize("variant", ["cell_bad", "cell_fixed"])
def test_every_tool_transform_is_identical_to_the_baseline(variant):
    base = forward_kinematics(model("cell"))
    other = forward_kinematics(model(variant))
    for arm in ARMS:
        keys = [k for k in base.world if k.startswith(f"{arm}/")]
        assert keys
        for key in keys:
            assert base.world[key] == other.world[key], key
    for stable in ("infeed/frame", "pallet_a/deck", "pallet_b/deck", "box_in_4/carton"):
        assert base.world[stable] == other.world[stable]


@pytest.mark.parametrize("name", NAMES)
def test_no_two_bodies_of_the_cell_interpenetrate(name):
    report = explain_overlaps(model(name))
    assert report.findings == ()


def test_the_cell_has_two_arms_two_conveyors_two_pallets_and_cartons():
    compiled = model("cell")
    instances = set(compiled.instances)
    assert {"arm_a", "arm_b", "infeed", "outfeed", "pallet_a", "pallet_b"} <= instances
    assert sum(1 for n in instances if n.startswith("box_in_")) == 4
    assert sum(1 for n in instances if n.startswith("box_out_")) == 3
    # the arms are anchored (static with movable joints), and cartons are not
    assert (
        compiled.instances["arm_a"].static and not compiled.instances["box_in_1"].static
    )


def test_the_masses_follow_the_parameters():
    compiled = model("cell")
    carton = compiled.bodies["box_in_1/carton"].inertial
    assert carton.mass == pytest.approx(120.0 * 0.4 * 0.3 * 0.25)
    assert carton.source == "computed:collision"
    roller = compiled.bodies["infeed/roller_0000"].inertial
    assert roller.mass == pytest.approx(2000.0 * 3.141592653589793 * 0.04**2 * 0.56)


def test_the_mated_cartons_and_conveyor_sit_where_the_arithmetic_says():
    fk = forward_kinematics(model("cell"))
    assert fk.relative("outfeed/entry", "infeed/exit").translation == pytest.approx(
        (0, 0, 0), abs=1e-12
    )
    # a carton stands on the transport surface: its bottom port is on it
    surface = fk.world["infeed/surface"].translation[2]
    assert fk.world["box_in_4/carton"].translation[2] - 0.125 == pytest.approx(surface)
    # the second pallet's cartons stand on its deck
    top = fk.world["pallet_b/top"].translation[2]
    assert fk.world["box_out_1/carton"].translation[2] - 0.125 == pytest.approx(top)


def test_the_conveyor_copy_equals_the_shared_component_canonically():
    shared = json.loads(
        (ROOT / "examples/parts/parametric_conveyor.component.json").read_text()
    )
    copy = json.loads((CELL / "parts/parametric_conveyor.component.json").read_text())
    assert shared == copy  # canonically equal; the confinement rule forbids sharing


def test_the_sdf_is_deterministic_and_every_variant_builds(tmp_path):
    outputs = {}
    for name in NAMES:
        out = tmp_path / f"{name}.sdf"
        assert main(["build", str(CELL / f"{name}.json"), "--out", str(out)]) == 0
        outputs[name] = out.read_bytes()
    again = tmp_path / "again.sdf"
    main(["build", str(CELL / "cell.json"), "--out", str(again)])
    assert again.read_bytes() == outputs["cell"]
    assert outputs["cell"] != outputs["cell_bad"] != outputs["cell_fixed"]
    # one anchored joint per arm: the static articulated placements are not frozen
    assert outputs["cell"].count(b"__fixed") >= 2


def test_the_cell_can_be_locked_and_built_frozen(tmp_path):
    shutil.copytree(CELL, tmp_path / "cell dir")
    document = tmp_path / "cell dir" / "cell.json"
    assert main(["lock", str(document)]) == 0
    lock = json.loads((tmp_path / "cell dir" / "cell.lock.json").read_text())
    assert {c["id"] for c in lock["components"]} == {
        "carton@1",
        "conveyor_stand@1",
        "palletizing_arm@1",
        "parametric_conveyor@1",
        "pallet@1",
    }
    out = tmp_path / "out.sdf"
    assert main(["build", str(document), "--out", str(out), "--frozen"]) == 0


def test_the_three_suites_differ_only_in_their_model():
    suites = {n: json.loads((CELL / f"{n}.tests.json").read_text()) for n in NAMES}
    for name, suite in suites.items():
        assert suite.pop("model") == f"{name}.json"
    assert suites["cell"] == suites["cell_bad"] == suites["cell_fixed"]
