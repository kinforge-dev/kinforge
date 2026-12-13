"""Exercise semantic URDF comparison through the native reader."""

import json
from math import tau
from pathlib import Path

import pytest
from defusedxml.ElementTree import fromstring, tostring

from kinforge.importers.urdf import read_urdf
from kinforge.review.diff import Change, ComparisonInputError, Tolerance
from kinforge.review.native import compare_models, compare_urdf

SIMPLE_ARM = Path(__file__).resolve().parent / "golden/simple_arm.urdf"


def test_joint_origin_limit_and_link_rename(tmp_path: Path) -> None:
    """Match joint names and report a link rename as remove and add."""
    source = SIMPLE_ARM.read_text()
    head = tmp_path / "edited.urdf"
    head.write_text(
        source.replace('xyz="0.0 0.0 0.05"', 'xyz="0.0 0.0 0.15"')
        .replace('upper="3.14"', 'upper="2.0"')
        .replace("arm1/arm_link", "arm1/renamed"),
        encoding="utf-8",
    )
    before = head.read_bytes()
    report = compare_urdf(SIMPLE_ARM, head)
    assert report.changes == (
        Change(
            "joint", "arm1/shoulder", "change", "child", "arm1/arm_link", "arm1/renamed"
        ),
        Change("joint", "arm1/shoulder", "change", "limits/upper", 3.14, 2.0, "rad"),
        Change(
            "joint",
            "arm1/shoulder",
            "change",
            "origin/xyz",
            (0.0, 0.0, 0.05),
            (0.0, 0.0, 0.15),
            "m",
        ),
        Change(
            "joint",
            "arm1/tool0__fixed",
            "change",
            "parent",
            "arm1/arm_link",
            "arm1/renamed",
        ),
        Change("link", "arm1/arm_link", "remove"),
        Change("link", "arm1/renamed", "add"),
    )
    assert report.equivalent is False
    assert head.read_bytes() == before
    assert SIMPLE_ARM.read_text() == source
    assert list(tmp_path.iterdir()) == [head]


def test_identical_and_reordered_urdf(tmp_path: Path) -> None:
    """Ignore XML element order and preserve coverage for identical models."""
    same = compare_urdf(SIMPLE_ARM, SIMPLE_ARM)
    assert same.changes == ()
    assert (
        same.equivalent is None
    )  # The golden includes unsupported effort and velocity.
    robot = fromstring(SIMPLE_ARM.read_text())
    robot[:] = reversed(list(robot))
    reordered = tmp_path / "reordered.urdf"
    reordered.write_bytes(tostring(robot))
    assert compare_urdf(SIMPLE_ARM, reordered).changes == ()


def test_coverage_distinguishes_inconclusive_from_equivalent(tmp_path: Path) -> None:
    """Keep KF104 warnings with their original paths and input side."""
    complete = tmp_path / "base.urdf"
    partial = tmp_path / "head.urdf"
    robot = '<robot name="example"><link name="base"/></robot>'
    complete.write_text(robot)
    partial.write_text(robot.replace("</robot>", "<extension/></robot>"))
    assert compare_urdf(complete, complete).equivalent is True

    report = compare_urdf(complete, partial)
    assert report.changes == ()
    assert report.equivalent is None
    assert report.coverage.base.status == "complete"
    assert report.coverage.head.status == "partial"
    (warning,) = report.coverage.head.diagnostics
    assert (warning.code, warning.pointer, warning.severity) == (
        "KF104",
        "/robot/extension",
        "warning",
    )
    data = json.loads(report.to_json())
    assert data["equivalent"] is None
    assert data["coverage"]["head"]["diagnostics"][0]["code"] == "KF104"
    assert data["coverage"]["base"] == {"status": "complete", "diagnostics": []}
    assert compare_urdf(partial, complete).coverage.base.diagnostics == (warning,)

    golden = read_urdf(SIMPLE_ARM)
    assert golden.coverage
    assert (
        compare_urdf(SIMPLE_ARM, SIMPLE_ARM).coverage.base.diagnostics
        == golden.coverage
    )
    assert (
        compare_urdf(SIMPLE_ARM, SIMPLE_ARM).coverage.head.diagnostics
        == golden.coverage
    )
    assert (
        compare_models(
            golden.model, golden.model, base_coverage=golden.coverage
        ).equivalent
        is None
    )


def test_malformed_head_is_side_labelled(tmp_path: Path) -> None:
    """Preserve the reader diagnostic and label the failing input."""
    head = tmp_path / "broken.urdf"
    head.write_text("<robot")
    with pytest.raises(ComparisonInputError, match="^head:") as captured:
        compare_urdf(SIMPLE_ARM, head)
    assert captured.value.side == "head"
    (diagnostic,) = captured.value.diagnostics
    assert (diagnostic.code, diagnostic.pointer) == ("KF101", "/robot")


def test_origin_tolerance_uses_distance_and_relative_angle(tmp_path: Path) -> None:
    """Handle wrapped RPY and compare translation as Euclidean distance."""
    head = tmp_path / "head.urdf"
    source = SIMPLE_ARM.read_text()
    original = 'xyz="0.0 0.0 0.05" rpy="0.0 0.0 0.0"'
    head.write_text(
        source.replace(original, f'xyz="0.08 0.08 0.05" rpy="0 0 {tau + 0.02}"')
    )
    report = compare_urdf(SIMPLE_ARM, head, tolerance=Tolerance(length=0.1, angle=0.01))
    assert [(c.field, c.unit) for c in report.changes] == [
        ("origin/rpy", "rad"),
        ("origin/xyz", "m"),
    ]
    assert (
        compare_urdf(
            SIMPLE_ARM, head, tolerance=Tolerance(length=0.12, angle=0.03)
        ).changes
        == ()
    )
    head.write_text(source.replace(original, f'xyz="0 0 0.05" rpy="0 0 {tau}"'))
    assert compare_urdf(SIMPLE_ARM, head).changes == ()


def test_joint_type_axis_and_link_properties(tmp_path: Path) -> None:
    """Include axis, type, mass, visual dimensions and collision changes."""
    head = tmp_path / "head.urdf"
    source = SIMPLE_ARM.read_text()
    head.write_text(
        source.replace('type="revolute"', 'type="prismatic"')
        .replace('xyz="0.0 0.0 1.0"', 'xyz="1.0 0.0 0.0"')
        .replace('lower="-3.14"', 'lower="-1"')
        .replace('mass value="5.0"', 'mass value="6.0"')
        .replace('size="0.3 0.3 0.1"', 'size="0.4 0.3 0.1"', 1)
        .replace(
            '<collision><geometry><box size="0.3 0.3 0.1" /></geometry></collision>', ""
        ),
    )
    changes = {item.field: item for item in compare_urdf(SIMPLE_ARM, head).changes}
    assert set(changes) == {
        "axis/0",
        "axis/2",
        "type",
        "limits/lower",
        "mass",
        "visual/size/0",
        "collision",
    }
    assert (changes["mass"].before, changes["mass"].after, changes["mass"].unit) == (
        5,
        6,
        "kg",
    )
    assert (changes["limits/lower"].after, changes["limits/lower"].unit) == (-1, "m")
    assert (changes["visual/size/0"].after, changes["visual/size/0"].unit) == (0.4, "m")
    assert (changes["collision"].before, changes["collision"].after) == ("box", None)


def test_frame_link_becoming_body_preserves_native_identity(tmp_path: Path) -> None:
    """Keep the original link and joint keys when a bare tool link gains mass."""
    head = tmp_path / "head.urdf"
    head.write_text(
        SIMPLE_ARM.read_text().replace(
            '<link name="arm1/tool0" />',
            '<link name="arm1/tool0"><inertial><mass value="1"/></inertial></link>',
        )
    )
    assert compare_urdf(SIMPLE_ARM, head).changes == (
        Change("link", "arm1/tool0", "change", "mass", None, 1.0, "kg"),
    )
