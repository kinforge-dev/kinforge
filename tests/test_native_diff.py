"""`kinforge diff` on two URDF files: limits, motion, coverage and exit statuses."""

import json
import shutil
import subprocess  # nosec B404
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NATIVE = ROOT / "tests/fixtures/native"
BASE = NATIVE / "arm_base.urdf"
LIMIT = NATIVE / "arm_limit.urdf"
MOVED = NATIVE / "arm_moved.urdf"
GAZEBO = NATIVE / "arm_gazebo.urdf"
CONTINUOUS = NATIVE / "arm_continuous.urdf"
GOLDEN = ROOT / "tests/golden/simple_arm.urdf"


def kinforge(*args, cwd=None):
    return subprocess.run(  # nosec B603
        [sys.executable, "-m", "kinforge.cli", "diff", *map(str, args)],
        capture_output=True,
        text=True,
        cwd=cwd,
    )


def report(result):
    return json.loads(result.stdout)


def test_one_joint_limit_change_is_one_direct_edit_with_units():
    r = kinforge(BASE, LIMIT, "--format", "json")
    assert r.returncode == 4 and r.stderr == ""
    data = report(r)
    (change,) = data["diff"]["changes"]
    assert (change["kind"], change["identity"], change["field"]) == (
        "joint",
        "elbow",
        "limits/upper",
    )
    assert (change["before"], change["after"], change["unit"]) == (2.0, 1.5, "rad")
    assert data["impact"]["impacts"] == []  # a limit moves nothing
    assert data["diff"]["format"] == "kinforge.native-urdf-diff/1"
    assert data["diff"]["equivalent"] is False


def test_identical_complete_files_are_the_only_clean_pass():
    r = kinforge(BASE, BASE)
    assert (r.returncode, r.stderr) == (0, "")
    assert "No changes." in r.stdout and "coverage" not in r.stdout
    data = report(kinforge(BASE, BASE, "--format", "json"))
    assert data["diff"]["equivalent"] is True
    assert data["diff"]["coverage"]["base"]["status"] == "complete"


def test_an_unread_extension_on_one_side_gives_a_distinct_status():
    r = kinforge(BASE, GAZEBO)
    assert r.returncode == 7  # not 0 (clean) and not 4 (changes)
    assert "No visible changes." in r.stdout and "No changes." not in r.stdout
    assert "coverage: head partial, 1 item(s)" in r.stdout
    assert "equivalence is unproven" in r.stdout
    data = report(kinforge(BASE, GAZEBO, "--format", "json"))
    coverage = data["diff"]["coverage"]
    assert (coverage["base"]["status"], coverage["head"]["status"]) == (
        "complete",
        "partial",
    )
    assert coverage["head"]["diagnostics"][0]["pointer"] == "/robot/gazebo"
    assert data["diff"]["equivalent"] is None


def test_two_identical_exported_urdfs_exit_zero():
    # The exporter writes effort and velocity and the reader reads them, so an
    # exported file is fully covered and an unchanged pair is a clean pass.
    r = kinforge(GOLDEN, GOLDEN)
    assert (r.returncode, r.stderr) == (0, "")
    assert "No changes." in r.stdout and "coverage" not in r.stdout
    industrial = ROOT / "tests/golden/industrial_arm.urdf"
    assert kinforge(industrial, industrial).returncode == 0


def test_changes_still_win_over_partial_coverage_and_the_report_shows_both():
    r = kinforge(GAZEBO, LIMIT)
    assert r.returncode == 4 and "coverage: base partial" in r.stdout


def test_an_effort_or_velocity_edit_is_a_direct_change_with_units(tmp_path):
    head = tmp_path / "head.urdf"
    head.write_text(
        GOLDEN.read_text(encoding="utf-8").replace('effort="1.0"', 'effort="9.0"'),
        encoding="utf-8",
    )
    data = report(kinforge(GOLDEN, head, "--format", "json"))
    (change,) = data["diff"]["changes"]
    assert (change["field"], change["before"], change["after"], change["unit"]) == (
        "limits/effort",
        1.0,
        9.0,
        "N*m",
    )
    assert data["diff"]["units"]["N*m"] == "newton metre"


def test_fail_on_selects_changes_but_partial_coverage_still_reports_7():
    assert kinforge(BASE, LIMIT, "--fail-on", "derived").returncode == 0
    assert kinforge(GAZEBO, GAZEBO, "--fail-on", "derived").returncode == 7
    assert kinforge(GOLDEN, GOLDEN, "--fail-on", "derived").returncode == 0


def test_origin_change_moves_the_child_links_and_names_the_cause():
    r = kinforge(BASE, MOVED, "--units", "mm")
    assert r.returncode == 4
    assert "joint elbow  origin/xyz: (0, 0, 50) -> (0, 100, 50) mm" in r.stdout
    assert "forearm moved  geometry (0, 100, 0) mm" in r.stdout
    assert "tool moved  geometry (0, 100, 0) mm" in r.stdout
    assert "<- joint/elbow/origin/xyz" in r.stdout


def test_markdown_carries_the_coverage_status():
    r = kinforge(BASE, GAZEBO, "--format", "markdown")
    assert r.returncode == 7
    assert "Coverage: coverage: head partial" in r.stdout
    assert "No visible changes." in r.stdout


def test_mixed_formats_are_a_usage_error_and_from_forces_the_reader():
    r = kinforge(BASE, ROOT / "examples/dual_arm.json")
    assert r.returncode == 2 and "same format" in r.stderr and r.stdout == ""
    forced = kinforge(BASE, BASE, "--from", "urdf")
    assert forced.returncode == 0
    wrong = kinforge(BASE, BASE, "--from", "json")
    assert wrong.returncode == 1 and "base: " in wrong.stderr  # not JSON


def test_a_malformed_side_is_labelled_and_never_a_report(tmp_path):
    bad = tmp_path / "bad.urdf"
    bad.write_text("<robot", encoding="utf-8")
    r = kinforge(BASE, bad)
    assert r.returncode == 1 and r.stdout == ""
    assert "head: error KF101" in r.stderr and "Traceback" not in r.stderr
    r = kinforge(bad, BASE, "--format", "json")
    assert r.returncode == 1 and r.stdout == "" and "base: error KF101" in r.stderr


def test_allow_partial_reads_a_continuous_joint(tmp_path):
    r = kinforge(BASE, CONTINUOUS, "--allow-partial", "--format", "json")
    assert r.returncode == 4  # the limit is gone, so there are changes
    data = report(r)
    assert data["diff"]["coverage"]["head"]["status"] == "partial"
    messages = [d["message"] for d in data["diff"]["coverage"]["head"]["diagnostics"]]
    assert any("continuous" in m for m in messages)


def test_the_command_writes_nothing_unless_out_is_given(tmp_path):
    work = tmp_path / "work"
    shutil.copytree(NATIVE, work / "native")
    before = {p: p.read_bytes() for p in work.rglob("*") if p.is_file()}
    kinforge(work / "native/arm_base.urdf", work / "native/arm_limit.urdf", cwd=work)
    assert {p: p.read_bytes() for p in work.rglob("*") if p.is_file()} == before
    out = tmp_path / "reports" / "diff.json"
    r = kinforge(BASE, LIMIT, "--format", "json", "--out", out)
    assert r.returncode == 4
    assert out.read_text(encoding="utf-8") == r.stdout
    assert report(r)["format"] == "kinforge.report/1"


def test_json_documents_are_unchanged_by_the_new_options():
    moved = ROOT / "tests/fixtures/dual_arm_moved.json"
    r = kinforge(ROOT / "examples/dual_arm.json", moved)
    assert r.returncode == 4 and "No visible changes" not in r.stdout
    same = kinforge(ROOT / "examples/dual_arm.json", ROOT / "examples/dual_arm.json")
    assert same.returncode == 0 and "No changes." in same.stdout
    assert "coverage" not in same.stdout


@pytest.mark.parametrize("fmt", ["text", "markdown", "json"])
def test_every_format_reports_the_same_partial_status(fmt):
    assert kinforge(BASE, GAZEBO, "--format", fmt).returncode == 7
