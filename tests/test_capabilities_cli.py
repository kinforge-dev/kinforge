"""CLI tests for capability checks: check, build --strict and --allow."""

import json
from pathlib import Path

import pytest

from kinforge.cli import _compile_file as _compile
from kinforge.cli import main
from kinforge.errors import Diagnostic
from kinforge.exporters.capabilities import (
    FEATURES,
    capabilities_markdown,
    preflight,
    violations,
)

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


def test_committed_target_capabilities_match_generator():
    doc = ROOT / "docs" / "target-capabilities.md"
    if not doc.exists():
        pytest.skip("docs are not shipped in the source distribution")
    assert doc.read_text(encoding="utf-8") == capabilities_markdown()


def test_check_text_reports_without_writing(tmp_path, capsys):
    status = main(["check", str(EXAMPLES / "dual_arm.json"), "--target", "urdf"])
    out = capsys.readouterr().out
    assert status == 1  # URDF cannot hold this model, so there are errors
    assert "error KF404" in out and "error KF403 /instances/right/pose" in out
    assert "warning KF405" in out
    assert list(tmp_path.iterdir()) == []


def test_check_json_is_the_findings_array(capsys):
    status = main(
        [
            "check",
            str(EXAMPLES / "industrial_arm.json"),
            "--target",
            "sdf",
            "--format",
            "json",
        ]
    )
    data = json.loads(capsys.readouterr().out)
    assert status == 0  # warnings only
    assert {d["code"] for d in data} >= {"KF405"}
    assert all(d["severity"] == "warning" for d in data)
    initial = next(d for d in data if d["code"] == "KF405")
    assert len(initial["related"]) == 3


def test_check_clean_model_and_invalid_input(tmp_path, capsys):
    clean = tmp_path / "clean.json"
    clean.write_text(
        json.dumps(
            {
                "version": "1.1",
                "model": {
                    "bodies": [
                        {
                            "name": "base",
                            "inertial": {"mass": 1.0, "ixx": 1, "iyy": 1, "izz": 1},
                        }
                    ],
                    "joints": [],
                    "frames": [],
                },
                "assemblies": [{"name": "r", "root": "base", "bodies": ["base"]}],
                "instances": [{"name": "r", "assembly": "r"}],
            }
        )
    )
    assert main(["check", str(clean), "--target", "urdf"]) == 0
    assert "maps exactly to urdf" in capsys.readouterr().out
    clean.write_text("{")
    assert main(["check", str(clean), "--target", "urdf", "--format", "json"]) == 1
    (diagnostic,) = json.loads(capsys.readouterr().out)
    assert diagnostic["code"] == "KF101"


def test_implicit_model_check_for_sdf(capsys):
    status = main(
        ["check", str(ROOT / "tests/fixtures/implicit.json"), "--target", "sdf"]
    )
    assert status == 1
    assert "error KF401 /instances" in capsys.readouterr().out


def test_strict_urdf_of_a_cell_needs_an_instance_and_leaves_existing_file(
    tmp_path, capsys, caplog
):
    cell = tmp_path / "cell.urdf"
    cell.write_bytes(b"previous")
    src = str(EXAMPLES / "dual_arm.json")
    assert main(["build", src, "--out", str(cell), "--strict"]) == 1
    assert "KF402" in caplog.text + capsys.readouterr().err
    assert cell.read_bytes() == b"previous"
    assert [p.name for p in tmp_path.iterdir()] == ["cell.urdf"]


def test_strict_dual_arm_instance_fails_naming_its_pose_only(tmp_path, capsys, caplog):
    cell = tmp_path / "cell.urdf"
    cell.write_bytes(b"previous")
    status = main(
        [
            "build",
            str(EXAMPLES / "dual_arm.json"),
            "--out",
            str(cell),
            "--instance",
            "right",
            "--strict",
        ]
    )
    assert status == 1
    err = caplog.text + capsys.readouterr().err
    assert "KF403 /instances/right/pose" in err
    assert "left" not in err.replace("left_arm", "")
    assert "KF404" not in err and "KF402" not in err
    roots = [
        d
        for d in preflight(_compile(EXAMPLES / "dual_arm.json"), "urdf")
        if d.code == "KF404"
    ]
    assert [d.related for d in roots] == [("/bodies/left~1base", "/bodies/right~1base")]
    assert cell.read_bytes() == b"previous"
    assert [p.name for p in tmp_path.iterdir()] == ["cell.urdf"]


def test_strict_allow_covers_findings_and_matches_default_bytes(tmp_path):
    plain = tmp_path / "plain" / "cell.urdf"
    strict = tmp_path / "strict" / "cell.urdf"
    src = str(EXAMPLES / "dual_arm.json")
    assert main(["build", src, "--out", str(plain), "--instance", "right"]) == 0
    args = ["build", src, "--out", str(strict), "--instance", "right", "--strict"]
    for feature in FEATURES:
        args += ["--allow", feature]
    assert main(args) == 0
    assert strict.read_bytes() == plain.read_bytes()
    assert sorted(p.name for p in strict.parent.iterdir()) == [
        "cell.right.joint_states.json",
        "cell.urdf",
    ]


def test_strict_with_an_instance_checks_only_that_instance(tmp_path):
    src = str(EXAMPLES / "dual_arm.json")
    out = tmp_path / "left.urdf"
    base = ["build", src, "--out", str(out), "--instance", "left_arm", "--strict"]
    # the right arm's dropped pose (an error) is out of scope for the left arm
    assert main(base) == 1
    assert not out.exists()
    allowed = ["initial-joints", "frames", "limit-defaults", "unknown-inertia"]
    args = base + [x for f in allowed for x in ("--allow", f)]
    assert main(args) == 0
    assert out.exists()
    # the same allowances do not cover the right arm, whose pose is dropped
    right = tmp_path / "right.urdf"
    swapped = [a if a != "left_arm" else "right" for a in args]
    swapped[swapped.index(str(out))] = str(right)
    assert main(swapped) == 1
    assert not right.exists()


def test_instance_with_sdf_is_a_usage_error_even_under_strict(tmp_path, capsys):
    out = tmp_path / "cell.sdf"
    src = str(EXAMPLES / "dual_arm.json")
    status = main(["build", src, "--out", str(out), "--instance", "right", "--strict"])
    assert status == 2
    assert not out.exists()


def test_allow_without_strict_is_a_usage_error(tmp_path, capsys):
    out = tmp_path / "cell.urdf"
    src = str(EXAMPLES / "dual_arm.json")
    assert main(["build", src, "--out", str(out), "--allow", "several-roots"]) == 2
    assert "--allow requires --strict" in capsys.readouterr().err
    assert not out.exists()


def test_strict_allow_partial_still_fails(tmp_path):
    out = tmp_path / "cell.urdf"
    src = str(EXAMPLES / "dual_arm.json")
    args = ["build", src, "--out", str(out), "--strict", "--allow", "several-roots"]
    assert main(args) == 1
    assert not out.exists()


def test_strict_sdf_needs_every_finding_allowed(tmp_path):
    out = tmp_path / "arm.sdf"
    src = str(EXAMPLES / "simple_arm.json")
    base = ["build", src, "--out", str(out), "--strict"]
    assert main(base) == 1  # the tool frame is lowered to a link and a fixed joint
    assert not out.exists()
    # Geometry placement is the same in both targets, so it is no longer a finding.
    assert main(base + ["--allow", "frames"]) == 1  # the mass-only body is reported
    assert main(base + ["--allow", "frames", "--allow", "unknown-inertia"]) == 0
    assert out.exists()


def test_unknown_allow_is_a_usage_error():
    with pytest.raises(SystemExit) as error:
        main(["build", "x.json", "--out", "x.sdf", "--allow", "nope"])
    assert error.value.code == 2
    with pytest.raises(ValueError):
        violations([Diagnostic("/a", "KF402", "m")], ["nope"])
