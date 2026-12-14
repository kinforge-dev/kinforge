"""The conformance manifest, the committed sample results and the generated page."""

import importlib.util
import json
from pathlib import Path

import pytest

from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.parser.loader import load_document

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "tests" / "conformance" / "sample_results"
spec = importlib.util.spec_from_file_location(
    "conformance_report", ROOT / "scripts" / "conformance_report.py"
)
assert spec is not None and spec.loader is not None
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)

MANIFEST = report.load_manifest()


@pytest.mark.parametrize("case", MANIFEST["cases"], ids=lambda c: c["id"])
def test_expected_marker_poses_equal_forward_kinematics(case):
    """A kinematics change must show up as a reviewed manifest change."""
    model = compile_v1(load_document(ROOT / case["input"]))
    world = forward_kinematics(model, mode=case["state"]).world
    assert sorted(case["markers"]) == sorted(model.frames)
    for name, expected in case["markers"].items():
        pose = world[name]
        assert pose.translation == pytest.approx(expected["translation"], abs=1e-9)
        flat = [v for row in pose.rotation for v in row]
        assert flat == pytest.approx(expected["rotation"], abs=1e-9)


def test_every_unsupported_or_excluded_difference_has_a_rationale():
    for case in MANIFEST["cases"]:
        for target, support in case["targets"].items():
            if "unsupported" in support:
                assert support["unsupported"].strip(), (case["id"], target)
        for item in case["exclusions"]:
            assert item["reason"].strip() and item["feature"].strip(), case["id"]


def test_the_committed_page_is_what_the_sample_results_generate():
    """The goldens rule: regenerate into memory, compare, never refresh here."""
    reports = report.collect(SAMPLES, MANIFEST)
    assert set(reports) == set(report.TARGETS), "both targets need sample results"
    expected = report.render(MANIFEST, reports)
    actual = (ROOT / "docs" / "conformance.md").read_text(encoding="utf-8")
    assert actual == expected, (
        "docs/conformance.md is stale; run python scripts/conformance_report.py "
        "--reports tests/conformance/sample_results --out docs/conformance.md and review"
    )


def test_sample_results_are_real_measurements_not_passes_by_default():
    for target in report.TARGETS:
        data = json.loads((SAMPLES / f"conformance-{target}.json").read_text())
        assert data["tools"], f"{target}: the sample must record the tool versions"
        measured = [
            c for c in data["cases"].values() if c["translation_error_m"] is not None
        ]
        assert measured, f"{target}: the sample has no measured case"
