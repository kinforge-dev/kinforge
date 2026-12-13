"""Reading a URDF through `kinforge inspect`, and refusing what the subset cannot hold."""

import json
import subprocess  # nosec B404
import sys
from pathlib import Path

import pytest

from kinforge.errors import SchemaValidationError
from kinforge.importers.urdf import read_urdf

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests/fixtures/urdf/partial_robot.urdf"
GOLDEN = ROOT / "tests/golden"


def kinforge(*args):
    return subprocess.run(  # nosec B603
        [sys.executable, "-m", "kinforge.cli", *map(str, args)],
        capture_output=True,
        text=True,
    )


# --- the library --------------------------------------------------------------


def test_fixture_is_refused_without_allow_partial_and_names_the_joint():
    with pytest.raises(SchemaValidationError) as caught:
        read_urdf(FIXTURE)
    (issue,) = caught.value.diagnostics
    assert (issue.code, issue.severity, issue.pointer) == (
        "KF104",
        "error",
        "/robot/joint[2]/@type",
    )
    assert "'spin'" in issue.message and "continuous" in issue.message
    assert "allow_partial" in issue.message


def test_fixture_coverage_report_is_exact():
    result = read_urdf(FIXTURE, allow_partial=True)
    assert [(d.code, d.severity, d.pointer) for d in result.coverage] == [
        ("KF104", "warning", "/robot/gazebo"),
        ("KF104", "warning", "/robot/joint[1]/dynamics"),
        ("KF104", "warning", "/robot/joint[1]/limit/@effort"),
        ("KF104", "warning", "/robot/joint[1]/limit/@velocity"),
        ("KF104", "warning", "/robot/joint[2]/@type"),
        ("KF104", "warning", "/robot/joint[2]/mimic"),
    ]
    assert "continuous" in result.coverage[4].message
    # the inertia tensor and its origin are read, not dropped
    base = result.model.bodies["base"]
    assert base.inertial is not None and base.inertial.com.xyz == (0.0, 0.0, 0.05)
    assert (base.inertial.ixx, base.inertial.iyy, base.inertial.izz) == (
        0.02,
        0.03,
        0.04,
    )
    spin = result.model.joints["spin"]
    assert (spin.type, spin.limits) == ("revolute", None)


@pytest.mark.parametrize("kind", ["floating", "planar"])
def test_floating_and_planar_joints_are_errors_unless_partial_is_allowed(
    tmp_path, kind
):
    path = tmp_path / "j.urdf"
    path.write_text(
        '<robot name="r"><link name="a"/><link name="b"/>'
        '<joint name="j" type="'
        + kind
        + '"><parent link="a"/><child link="b"/></joint>'
        "</robot>",
        encoding="utf-8",
    )
    with pytest.raises(SchemaValidationError, match=kind) as caught:
        read_urdf(path)
    assert caught.value.diagnostics[0].pointer == "/robot/joint[1]/@type"
    # asked for, the joint is left out with a warning, and so are the two roots it leaves
    messages = [d.message for d in read_urdf(path, allow_partial=True).coverage]
    assert any(kind in m and "j" in m for m in messages)
    assert any("roots" in m for m in messages)


def test_supported_joint_types_need_no_flag():
    result = read_urdf(GOLDEN / "simple_arm.urdf")
    assert {j.type for j in result.model.joints.values()} == {"revolute"}


# --- kinforge inspect ----------------------------------------------------------


def test_inspect_reads_a_urdf_and_matches_the_json_source():
    urdf = kinforge("inspect", GOLDEN / "simple_arm.urdf", "--format", "json")
    assert urdf.returncode == 0
    assert "KF104" in urdf.stderr and "KF104" not in urdf.stdout
    data = json.loads(urdf.stdout)
    assert data["counts"] == {"bodies": 2, "frames": 1, "instances": 1, "joints": 1}
    source = json.loads(
        kinforge(
            "inspect",
            ROOT / "examples/simple_arm.json",
            "--format",
            "json",
            "--state",
            "zero",
        ).stdout
    )
    ours = {f["name"]: f["pose"]["translation"] for f in data["frames"]}
    theirs = {f["name"]: f["pose"]["translation"] for f in source["frames"]}
    assert ours.keys() == theirs.keys()
    for name in ours:
        assert ours[name] == pytest.approx(theirs[name], abs=1e-10)


def test_inspect_frame_relative_to_the_root_on_the_industrial_arm():
    args = (
        "--frame",
        "robot1/tool0",
        "--relative-to",
        "robot1/base",
        "--format",
        "json",
    )
    urdf = json.loads(kinforge("inspect", GOLDEN / "industrial_arm.urdf", *args).stdout)
    source = json.loads(
        kinforge(
            "inspect", ROOT / "examples/industrial_arm.json", "--state", "zero", *args
        ).stdout
    )
    (a,), (b,) = urdf["frames"], source["frames"]
    assert a["pose"]["translation"] == pytest.approx(
        b["pose"]["translation"], abs=1e-10
    )


def test_inspect_refuses_a_partial_urdf_unless_asked():
    refused = kinforge("inspect", FIXTURE)
    assert refused.returncode == 1 and refused.stdout == ""
    assert "KF104 /robot/joint[2]/@type" in refused.stderr
    assert "Traceback" not in refused.stderr
    allowed = kinforge("inspect", FIXTURE, "--allow-partial", "--format", "json")
    assert allowed.returncode == 0
    data = json.loads(allowed.stdout)  # stdout is the report and nothing else
    assert data["counts"]["joints"] == 2
    assert allowed.stderr.count("KF104") == 6  # the whole coverage report is visible


@pytest.mark.parametrize(
    "xml,needle",
    [
        (
            '<robot name="r" xmlns:xacro="http://www.ros.org/wiki/xacro">'
            '<xacro:macro name="m"/></robot>',
            "pre-expanded",
        ),
        ('<robot name="${name}"/>', "pre-expanded"),
        ('<!DOCTYPE robot SYSTEM "file:///not-read"><robot name="r"/>', "KF101"),
        (
            '<!DOCTYPE r [<!ENTITY x "y">]><robot name="&x;"/>',
            "KF101",
        ),
    ],
)
def test_inspect_rejects_xacro_dtds_and_entities_and_leaves_the_file_alone(
    tmp_path, xml, needle
):
    path = tmp_path / "bad.urdf"
    path.write_text(xml, encoding="utf-8")
    before = path.read_bytes()
    result = kinforge("inspect", path)
    assert result.returncode == 1 and result.stdout == ""
    assert needle in result.stderr and "Traceback" not in result.stderr
    assert path.read_bytes() == before


def test_inspect_still_reads_json_documents():
    result = kinforge("inspect", ROOT / "examples/dual_arm.json", "--format", "json")
    assert result.returncode == 0 and result.stderr == ""
    assert json.loads(result.stdout)["counts"]["instances"] == 2


# --- the viewer keeps accepting what it can draw ------------------------------


def test_the_viewer_loader_still_takes_a_continuous_joint_but_not_several_roots(
    tmp_path,
):
    from kinforge.viewer.inputs import load_urdf

    view = load_urdf(FIXTURE, {})
    assert view.skipped == 6 and "spin" in view.model.joints
    two = tmp_path / "two.urdf"
    two.write_text('<robot name="r"><link name="a"/><link name="b"/></robot>')
    with pytest.raises(SchemaValidationError, match=r"roots \['a', 'b'\]"):
        load_urdf(two, {})
