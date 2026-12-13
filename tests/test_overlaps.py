"""Explain overlaps and clearance failures per component."""

import json
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from kinforge.analysis import OverlapReport, explain_overlaps
from kinforge.api import compile, load
from kinforge.compiler.compiled import CompiledModel

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
GOLDEN = ROOT / "tests" / "golden"


def model(path: str) -> CompiledModel:
    return compile(load(ROOT / path))


def moved(tmp_path: Path, x: float) -> CompiledModel:
    data = json.loads((FIXTURES / "pedestal_conveyor.json").read_text())
    data["instances"][1]["pose"]["xyz"][0] = x
    path = tmp_path / f"conveyor_{x}.json"
    path.write_text(json.dumps(data))
    return compile(load(path))


# --- the issue's acceptance matrix ---------------------------------------------


def test_82_mm_gap_against_150_mm_reports_68_mm_and_both_components() -> None:
    report = explain_overlaps(
        model("tests/fixtures/pedestal_conveyor.json"), required_clearance_m=0.15
    )
    (group,) = report.groups
    assert group.instances == ("conveyor", "pedestal")
    assert group.assemblies == ("conveyor", "pedestal")
    (finding,) = group.findings
    assert finding.kind == "too_close"
    assert finding.distance_m == pytest.approx(0.082, abs=1e-9)
    assert finding.required_m == 0.15
    assert finding.shortfall_m == pytest.approx(0.068, abs=1e-9)
    assert finding.penetration_m is None
    a, b = finding.a, finding.b
    assert (a.instance, a.local_name, a.body) == (
        "conveyor",
        "conveyor",
        "conveyor/conveyor",
    )
    assert (b.instance, b.local_name) == ("pedestal", "pedestal")
    # Source pointers: the template body and the placement to edit.
    assert (a.body_pointer, a.placement_pointer) == ("/model/bodies/1", "/instances/1")
    assert (b.body_pointer, b.placement_pointer) == ("/model/bodies/0", "/instances/0")
    assert finding.witness is not None


def test_the_suggested_translation_is_the_smallest_that_restores_the_gap() -> None:
    report = explain_overlaps(
        model("tests/fixtures/pedestal_conveyor.json"), required_clearance_m=0.15
    )
    (finding,) = report.findings
    move_b, move_a = finding.suggestions
    assert move_b.body == "pedestal/pedestal"
    assert move_b.translation_m == pytest.approx((-0.068, 0.0, 0.0), abs=1e-9)
    assert move_b.placement_pointer == "/instances/0"
    # The repair the issue describes: only the conveyor placement moves, by +0.068 m.
    assert move_a.body == "conveyor/conveyor"
    assert move_a.translation_m == pytest.approx((0.068, 0.0, 0.0), abs=1e-9)
    assert move_a.placement_pointer == "/instances/1"


def test_moving_the_conveyor_by_0_1_m_passes_without_changing_other_checks() -> None:
    before = explain_overlaps(
        model("tests/fixtures/pedestal_conveyor.json"), required_clearance_m=0.15
    )
    after = explain_overlaps(
        model("tests/fixtures/pedestal_conveyor_fixed.json"), required_clearance_m=0.15
    )
    assert len(before.findings) == 1 and after.findings == ()
    # The broad phase now clears the pair, so no narrow-phase query is needed.
    assert (before.checked_pairs, after.checked_pairs) == (1, 0)
    assert after.not_checked == before.not_checked == ()


def test_following_the_suggestion_clears_the_requirement(tmp_path: Path) -> None:
    report = explain_overlaps(moved(tmp_path, 1.082), required_clearance_m=0.15)
    shift = report.findings[0].suggestions[1].translation_m[0]
    again = explain_overlaps(moved(tmp_path, 1.082 + shift), required_clearance_m=0.15)
    assert again.findings == ()
    barely = explain_overlaps(
        moved(tmp_path, 1.082 + shift - 1e-4), required_clearance_m=0.15
    )
    assert len(barely.findings) == 1


def test_a_constructed_overlap_reports_penetration_and_its_repair(
    tmp_path: Path,
) -> None:
    report = explain_overlaps(moved(tmp_path, 0.9))
    (finding,) = report.findings
    assert finding.kind == "penetration"
    assert finding.penetration_m == pytest.approx(0.1, abs=1e-9)
    assert finding.shortfall_m == pytest.approx(0.1, abs=1e-9)
    assert finding.witness is None and finding.exact
    move_a = finding.suggestions[1]  # the conveyor, which sits at +x
    assert move_a.translation_m == pytest.approx((0.1, 0.0, 0.0), abs=1e-8)
    assert explain_overlaps(moved(tmp_path, 1.0)).findings == ()  # touching is allowed
    with_gap = explain_overlaps(moved(tmp_path, 0.9), required_clearance_m=0.05)
    assert with_gap.findings[0].shortfall_m == pytest.approx(0.15, abs=1e-9)
    assert with_gap.findings[0].suggestions[1].translation_m == pytest.approx(
        (0.15, 0.0, 0.0), abs=1e-8
    )


def test_an_excluded_pair_is_reported_and_unrelated_overlaps_stay_visible() -> None:
    cell = model("examples/warehouse_world.json")
    floor = "world/warehouse_floor"
    report = explain_overlaps(
        cell,
        required_clearance_m=0.01,
        exclude=[("robots/cart_1/cart_base", floor, "wheels rest on the floor")],
    )
    excluded = [n for n in report.not_checked if n.reason == "explicit_exclusion"]
    assert [(n.a, n.b, n.detail) for n in excluded] == [
        (
            "robots/cart_1/cart_base",
            floor,
            "wheels rest on the floor",
        )
    ]
    visible = {(f.a.body, f.b.body) for f in report.findings}
    assert ("robots/cart_1/cart_base", floor) not in visible
    assert ("robots/cart_2/cart_base", floor) in visible  # unrelated contact remains
    with pytest.raises(ValueError, match="needs a reason"):
        explain_overlaps(cell, exclude=[("robots/cart_1/cart_base", floor, " ")])
    with pytest.raises(ValueError, match="unknown bodies"):
        explain_overlaps(cell, exclude=[("ghost", floor, "why")])


# --- the shipped examples --------------------------------------------------------


def test_warehouse_contacts_group_by_owner_and_connected_links_are_not_checked() -> (
    None
):
    report = explain_overlaps(
        model("examples/warehouse_world.json"), required_clearance_m=0.01
    )
    assert {f.kind for f in report.findings} == {"contact"}
    assert all(f.shortfall_m == pytest.approx(0.01, abs=1e-9) for f in report.findings)
    assert {g.instances for g in report.groups} == {
        ("cart_1", "floor"),
        ("cart_2", "floor"),
        ("floor", "shelf_a"),
        ("floor", "shelf_b"),
    }
    reasons = {(n.a, n.b, n.reason) for n in report.not_checked}
    assert (
        "robots/cart_1/cart_base",
        "robots/cart_1/cart_payload",
        "adjacent_link",
    ) in reasons
    # Two carts from one template are named by instance, not conflated.
    cart_pointers = {
        f.a.placement_pointer or f.b.placement_pointer
        for f in report.findings
        if "cart" in (f.a.body + f.b.body)
    }
    assert len(cart_pointers) == 2
    assert explain_overlaps(model("examples/warehouse_world.json")).findings == ()


def test_dual_arm_has_no_overlap_but_a_wide_requirement_groups_by_instance_pair() -> (
    None
):
    cell = model("examples/dual_arm.json")
    assert explain_overlaps(cell).findings == ()
    wide = explain_overlaps(cell, required_clearance_m=5.0)
    assert wide.findings
    assert {g.instances for g in wide.groups} == {("left_arm", "right")}
    assert all(f.a.instance != f.b.instance for f in wide.findings)
    group = wide.groups[0]
    assert group.worst_shortfall_m == max(f.shortfall_m for f in group.findings)
    assert {n.reason for n in wide.not_checked} == {"adjacent_link"}


# --- records ----------------------------------------------------------------------


def test_records_are_frozen_and_the_json_is_deterministic_and_scoped() -> None:
    cell = model("tests/fixtures/pedestal_conveyor.json")
    report = explain_overlaps(cell, required_clearance_m=0.15)
    assert isinstance(report, OverlapReport)
    with pytest.raises(FrozenInstanceError):
        report.required_m = 1.0  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        report.findings[0].kind = "penetration"  # type: ignore[misc]
    data = json.loads(report.to_json())
    assert data["scope"] == "single configuration"
    assert data["units"] == {"length": "m"}
    assert data["checked_pairs"] == 1
    assert (
        report.to_json() == explain_overlaps(cell, required_clearance_m=0.15).to_json()
    )


def test_invalid_requirement_is_rejected() -> None:
    cell = model("tests/fixtures/pedestal_conveyor.json")
    for bad in (-0.1, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            explain_overlaps(cell, required_clearance_m=bad)


def _approx(value):
    """Compare parsed JSON with floats to 1e-9, everything else exactly."""
    if isinstance(value, float):
        return pytest.approx(value, abs=1e-9)
    if isinstance(value, list):
        return [_approx(v) for v in value]
    if isinstance(value, dict):
        return {k: _approx(v) for k, v in value.items()}
    return value


@pytest.mark.parametrize("name", ["pedestal_conveyor", "pedestal_conveyor_fixed"])
def test_committed_reports_match(name: str) -> None:
    """The reports under tests/golden are reviewed; CI never refreshes them."""
    report = explain_overlaps(
        model(f"tests/fixtures/{name}.json"), required_clearance_m=0.15
    )
    committed = json.loads((GOLDEN / f"{name}.overlaps.json").read_text("utf-8"))
    assert json.loads(report.to_json()) == _approx(committed)
