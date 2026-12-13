"""Tests for the typed semantic diff."""

import copy
import json
from math import pi
from pathlib import Path

import pytest

from kinforge.errors import KinforgeError
from kinforge.review.diff import (
    DEFAULT_TOLERANCE,
    Change,
    ComparisonInputError,
    DiffResult,
    Tolerance,
    compare,
)

ROOT = Path(__file__).resolve().parent.parent
DUAL = ROOT / "examples" / "dual_arm.json"
MOVED = ROOT / "tests" / "fixtures" / "dual_arm_moved.json"
BROKEN = ROOT / "tests" / "fixtures" / "dual_arm_broken.json"


@pytest.fixture
def dual():
    return json.loads(DUAL.read_text())


def write(tmp_path, data, name="doc.json", indent=None):
    path = tmp_path / name
    path.write_text(json.dumps(data, indent=indent))
    return path


def run(tmp_path, base, head, tol=DEFAULT_TOLERANCE):
    return compare(
        write(tmp_path, base, "base.json"), write(tmp_path, head, "head.json"), tol
    )


def only(result):
    assert len(result.changes) == 1, result.changes
    return result.changes[0]


def edited(base, edit):
    head = copy.deepcopy(base)
    edit(head)
    return head


def test_identical_models_have_no_changes():
    result = compare(DUAL, DUAL)
    assert result.changes == ()
    assert not result.has_changes


def test_reordering_and_whitespace_produce_no_records(tmp_path, dual):
    def reverse(doc):
        model = doc["model"]
        for key in ("bodies", "joints", "frames"):
            model[key].reverse()
        doc["assemblies"].reverse()
        doc["instances"].reverse()
        doc["assemblies"][0]["bodies"].reverse()

    base = write(tmp_path, dual, "base.json")
    head = write(tmp_path, edited(dual, reverse), "head.json", indent=4)
    assert compare(base, head).changes == ()


def test_explicit_zero_pose_equals_omitted(tmp_path, dual):
    def explicit(doc):
        for frame in doc["model"]["frames"]:
            if frame["name"] == "marker":
                frame["pose"]["rpy"] = [0, 0, 0]
        doc["model"]["joints"][0]["origin"]["rpy"] = [0, 0, 0]

    assert run(tmp_path, dual, edited(dual, explicit)).changes == ()


def test_yaw_of_two_pi_equals_zero(tmp_path, dual):
    def wrap(doc):
        doc["instances"][0]["pose"]["rpy"] = [0, 0, 2 * pi]

    assert run(tmp_path, dual, edited(dual, wrap)).changes == ()


def test_upper_limit_change_is_one_joint_record(tmp_path, dual):
    def raise_upper(doc):
        doc["model"]["joints"][0]["limits"]["upper"] = 3.24

    change = only(run(tmp_path, dual, edited(dual, raise_upper)))
    assert (change.kind, change.identity, change.op) == ("joint", "shoulder", "change")
    assert change.field == "limits/upper"
    assert (change.before, change.after, change.unit) == (3.14, 3.24, "rad")
    assert change.base_pointer == "/model/joints/0/limits/upper"
    assert change.head_pointer == "/model/joints/0/limits/upper"


def test_rename_is_one_removal_and_one_addition(tmp_path, dual):
    def rename(doc):
        doc["model"]["frames"][1]["name"] = "marker2"

    result = run(tmp_path, dual, edited(dual, rename))
    assert [(c.kind, c.identity, c.op) for c in result.changes] == [
        ("frame", "marker", "remove"),
        ("frame", "marker2", "add"),
    ]
    removed, added = result.changes
    assert (removed.base_pointer, removed.head_pointer) == ("/model/frames/1", None)
    assert (added.base_pointer, added.head_pointer) == (None, "/model/frames/1")


def test_moved_instance_fixture():
    change = only(compare(DUAL, MOVED))
    assert (change.kind, change.identity, change.field) == (
        "instance",
        "right",
        "pose/xyz/0",
    )
    assert (change.before, change.after, change.unit) == (2.0, 2.25, "m")
    assert change.base_pointer == change.head_pointer == "/instances/1/pose/xyz/0"


def test_json_example_is_deterministic():
    first = compare(DUAL, MOVED).to_json()
    assert first == compare(DUAL, MOVED).to_json()
    data = json.loads(first)
    assert list(data) == sorted(data)
    assert data["format"] == "kinforge.diff/1"
    assert data["units"] == {"kg": "kilogram", "m": "metre", "rad": "radian"}
    assert data["tolerance"] == {"angle": 1e-9, "length": 1e-9, "mass": 1e-9}
    assert data["changes"] == [
        {
            "after": 2.25,
            "base_pointer": "/instances/1/pose/xyz/0",
            "before": 2.0,
            "field": "pose/xyz/0",
            "head_pointer": "/instances/1/pose/xyz/0",
            "identity": "right",
            "kind": "instance",
            "op": "change",
            "unit": "m",
        }
    ]


def test_json_normalizes_signed_zero_and_sorts_keys():
    change = Change("frame", "f", "change", "x", -0.0, (0.0, -0.0), "m")
    text = DiffResult((change,)).to_json()
    assert "-0.0" not in text
    assert text.index('"after"') < text.index('"before"')


def test_records_are_sorted_by_identity_and_field(tmp_path, dual):
    def edit(doc):
        doc["model"]["bodies"][1]["mass"] = 9.0
        doc["model"]["bodies"][0]["mass"] = 9.0
        doc["instances"][1]["pose"]["xyz"] = [3, 1, 0]

    result = run(tmp_path, dual, edited(dual, edit))
    keys = [(c.kind, c.identity, c.field) for c in result.changes]
    assert keys == [
        ("body", "arm_link", "mass"),
        ("body", "base", "mass"),
        ("instance", "right", "pose/xyz/0"),
        ("instance", "right", "pose/xyz/1"),
    ]


def test_shared_template_edit_counts_once(tmp_path, dual):
    def edit(doc):
        doc["model"]["bodies"][0]["mass"] = 6.0

    result = run(tmp_path, dual, edited(dual, edit))
    assert [(c.kind, c.identity) for c in result.changes] == [("body", "base")]


# Tolerance boundaries: each value is checked at 0.5x and 2x the threshold.

TOL = Tolerance(length=1e-3, angle=1e-3, mass=1e-3)


@pytest.mark.parametrize("scale, expected", [(0.5, 0), (2.0, 1)])
def test_length_tolerance(tmp_path, dual, scale, expected):
    def edit(doc):
        doc["instances"][0]["pose"]["xyz"] = [scale * TOL.length, 0, 0]

    assert len(run(tmp_path, dual, edited(dual, edit), TOL).changes) == expected


@pytest.mark.parametrize("scale, expected", [(0.5, 0), (2.0, 1)])
def test_angle_tolerance(tmp_path, dual, scale, expected):
    def edit(doc):
        doc["instances"][0]["pose"]["rpy"] = [0, 0, scale * TOL.angle]

    result = run(tmp_path, dual, edited(dual, edit), TOL)
    assert len(result.changes) == expected
    if expected:
        change = only(result)
        assert (change.field, change.unit) == ("pose/rpy", "rad")
        assert change.before == (0.0, 0.0, 0.0)
        assert change.after == (0.0, 0.0, 2 * TOL.angle)


@pytest.mark.parametrize("scale, expected", [(0.5, 0), (2.0, 1)])
def test_mass_tolerance(tmp_path, dual, scale, expected):
    def edit(doc):
        doc["model"]["bodies"][0]["mass"] = 5.0 + scale * TOL.mass

    result = run(tmp_path, dual, edited(dual, edit), TOL)
    assert len(result.changes) == expected
    if expected:
        assert only(result).unit == "kg"


@pytest.mark.parametrize("scale, expected", [(0.5, 0), (2.0, 1)])
def test_limit_tolerance_follows_joint_type(tmp_path, dual, scale, expected):
    def edit(doc):
        joint = doc["model"]["joints"][0]
        joint["type"] = "prismatic"
        joint["limits"] = {"lower": -1.0, "upper": 1.0}
        for inst in doc["instances"]:
            inst.pop("initial_joints")

    prismatic = edited(dual, edit)
    moved = edited(
        prismatic,
        lambda d: d["model"]["joints"][0]["limits"].update(upper=1.0 + scale * 1e-3),
    )
    result = run(tmp_path, prismatic, moved, TOL)
    assert len(result.changes) == expected
    if expected:
        assert only(result).unit == "m"


def test_size_and_radius_use_length_tolerance(tmp_path, dual):
    def edit(doc):
        doc["model"]["bodies"][0]["visual"]["size"][2] = 0.1 + 5e-4
        doc["model"]["bodies"][1]["visual"]["radius"] = 0.04 + 2e-3

    result = run(tmp_path, dual, edited(dual, edit), TOL)
    assert [(c.identity, c.field) for c in result.changes] == [
        ("arm_link", "visual/radius")
    ]


def test_geometry_changes(tmp_path, dual):
    def edit(doc):
        base = doc["model"]["bodies"][0]
        base["visual"] = {"type": "mesh", "uri": "a.stl"}
        base.pop("collision")
        doc["model"]["bodies"][1]["collision"]["length"] = 0.5

    result = run(tmp_path, dual, edited(dual, edit))
    got = {(c.identity, c.field): (c.before, c.after) for c in result.changes}
    assert got == {
        ("arm_link", "collision/length"): (0.4, 0.5),
        ("base", "collision"): ("box", None),
        ("base", "visual/size"): ((0.3, 0.3, 0.1), None),
        ("base", "visual/type"): ("box", "mesh"),
        ("base", "visual/uri"): (None, "a.stl"),
    }
    visual = next(c for c in result.changes if c.field == "visual/size")
    assert visual.head_pointer == "/model/bodies/0/visual"


def test_geometry_added_and_mesh_scale_is_not_normalized(tmp_path, dual):
    mesh = {"type": "mesh", "uri": "a.stl"}
    base = edited(dual, lambda d: d["model"]["bodies"][0].update(visual=mesh))
    head = edited(
        base, lambda d: d["model"]["bodies"][0]["visual"].update(scale=[1, 1, 1])
    )
    change = only(run(tmp_path, base, head))
    assert (change.field, change.before, change.after) == (
        "visual/scale",
        None,
        (1.0, 1.0, 1.0),
    )
    assert change.base_pointer == "/model/bodies/0/visual"
    assert change.head_pointer == "/model/bodies/0/visual/scale"
    none = edited(dual, lambda d: d["model"]["bodies"][1].pop("visual"))
    added = only(run(tmp_path, none, dual))
    assert (added.field, added.before, added.after) == ("visual", None, "cylinder")


def test_missing_mass_is_not_normalized(tmp_path, dual):
    head = edited(dual, lambda d: d["model"]["bodies"][0].pop("mass"))
    change = only(run(tmp_path, dual, head))
    assert (change.before, change.after) == (5.0, None)
    assert change.head_pointer == "/model/bodies/0"


def test_axis_scale_is_not_normalized(tmp_path, dual):
    head = edited(dual, lambda d: d["model"]["joints"][0].update(axis=[0, 0, 2]))
    change = only(run(tmp_path, dual, head))
    assert (change.field, change.before, change.after) == ("axis/2", 1.0, 2.0)


def two_bodies(parent, child, joint_type="revolute"):
    joint = {"name": "j", "type": joint_type, "parent": parent, "child": child}
    if joint_type != "fixed":
        joint["axis"] = [0, 0, 1]
    return {
        "version": "0.1",
        "model": {"bodies": [{"name": "a"}, {"name": "b"}], "joints": [joint]},
        "assemblies": [
            {"name": "asm", "root": parent, "bodies": ["a", "b"], "joints": ["j"]}
        ],
    }


def test_joint_endpoints_type_axis_and_assembly_root(tmp_path):
    base = two_bodies("a", "b")
    head = two_bodies("b", "a", "fixed")
    result = run(tmp_path, base, head)
    got = {(c.kind, c.field): (c.before, c.after) for c in result.changes}
    assert got == {
        ("assembly", "root"): ("a", "b"),
        ("joint", "child"): ("b", "a"),
        ("joint", "parent"): ("a", "b"),
        ("joint", "type"): ("revolute", "fixed"),
        ("joint", "axis"): ((0.0, 0.0, 1.0), None),
    }


def test_joint_origin_rotation(tmp_path, dual):
    def edit(doc):
        doc["model"]["joints"][0]["origin"]["rpy"] = [0, 0.5, 0]

    change = only(run(tmp_path, dual, edited(dual, edit)))
    assert (change.field, change.unit) == ("origin/rpy", "rad")


def test_limits_added_and_removed(tmp_path, dual):
    head = edited(dual, lambda d: d["model"]["joints"][0].pop("limits"))
    result = run(tmp_path, dual, head)
    assert [(c.field, c.before, c.after) for c in result.changes] == [
        ("limits/lower", -3.14, None),
        ("limits/upper", 3.14, None),
    ]
    assert result.changes[0].head_pointer == "/model/joints/0"


def test_frame_attachment_and_pose(tmp_path, dual):
    def edit(doc):
        frame = doc["model"]["frames"][0]
        frame["attached_to"] = "base"
        del frame["pose"]

    result = run(tmp_path, dual, edited(dual, edit))
    assert [c.field for c in result.changes] == ["attached_to", "pose/xyz/2"]
    assert result.changes[1].head_pointer == "/model/frames/0"


def test_assembly_membership_is_a_set(tmp_path, dual):
    def edit(doc):
        doc["model"]["bodies"].append({"name": "extra"})
        doc["model"]["joints"].append(
            {"name": "wrist", "type": "fixed", "parent": "base", "child": "extra"}
        )
        doc["assemblies"][0]["bodies"].append("extra")
        doc["assemblies"][0]["joints"].append("wrist")

    result = run(tmp_path, dual, edited(dual, edit))
    got = {(c.kind, c.identity, c.field) for c in result.changes}
    assert got == {
        ("assembly", "arm", "bodies"),
        ("assembly", "arm", "joints"),
        ("joint", "wrist", ""),
        ("body", "extra", ""),
    }
    bodies = next(c for c in result.changes if c.field == "bodies")
    assert bodies.after == ("arm_link", "base", "extra")


def test_instance_fields_and_initial_joints(tmp_path, dual):
    def edit(doc):
        doc["instances"][0]["namespace"] = "l"
        doc["instances"][0]["initial_joints"]["shoulder"] = 0.5
        doc["instances"][1]["initial_joints"] = {}

    result = run(tmp_path, dual, edited(dual, edit))
    got = {(c.identity, c.field): (c.before, c.after) for c in result.changes}
    assert got[("left_arm", "namespace")] == ("left", "l")
    assert got[("left_arm", "initial_joints/shoulder")] == (pi / 2, 0.5)
    assert got[("right", "initial_joints/shoulder")] == (-pi / 2, None)
    unit = {c.field: c.unit for c in result.changes if "initial" in c.field}
    assert set(unit.values()) == {"rad"}
    right = next(c for c in result.changes if c.identity == "right")
    assert right.head_pointer == "/instances/1/initial_joints"


def test_prismatic_initial_joint_unit(tmp_path):
    def doc(value):
        return {
            "version": "1.0",
            "model": {
                "bodies": [{"name": "a"}, {"name": "b"}],
                "joints": [
                    {
                        "name": "slide",
                        "type": "prismatic",
                        "parent": "a",
                        "child": "b",
                        "axis": [1, 0, 0],
                        "limits": {"lower": 0, "upper": 1},
                    }
                ],
            },
            "assemblies": [
                {"name": "asm", "root": "a", "bodies": ["a", "b"], "joints": ["slide"]}
            ],
            "instances": [
                {"name": "i", "assembly": "asm", "initial_joints": {"slide": value}}
            ],
        }

    change = only(run(tmp_path, doc(0.25), doc(0.5)))
    assert change.unit == "m"
    assert change.field == "initial_joints/slide"


def test_entities_added_and_removed(tmp_path, dual):
    head = edited(dual, lambda d: d.update(instances=d["instances"][:1]))
    result = run(tmp_path, dual, head)
    assert [(c.kind, c.identity, c.op) for c in result.changes] == [
        ("instance", "right", "remove")
    ]
    assert run(tmp_path, head, dual).changes[0].op == "add"


def test_version_change_between_v0_and_v1(tmp_path):
    v0 = {"version": "0.1", "model": {"bodies": [{"name": "base", "mass": 1.0}]}}
    v1 = {**v0, "version": "1.0"}
    change = only(run(tmp_path, v0, v1))
    assert (change.kind, change.field) == ("document", "version")
    assert (change.before, change.after) == ("0.1", "1.0")
    assert run(tmp_path, v0, v0).changes == ()


def test_v0_instances_compare_without_initial_joints(tmp_path):
    def doc(x):
        return {
            "version": "0.1",
            "model": {"bodies": [{"name": "a"}]},
            "assemblies": [{"name": "asm", "root": "a", "bodies": ["a"]}],
            "instances": [{"name": "i", "assembly": "asm", "pose": {"xyz": [x, 0, 0]}}],
        }

    change = only(run(tmp_path, doc(0), doc(1)))
    assert change.field == "pose/xyz/0"


def test_invalid_head_reports_side_and_diagnostics():
    with pytest.raises(ComparisonInputError) as caught:
        compare(DUAL, BROKEN)
    error = caught.value
    assert error.side == "head"
    assert "KF201" in {d.code for d in error.diagnostics}
    assert isinstance(error, KinforgeError)
    assert str(error).startswith("head: ")


def test_invalid_base_reports_side():
    with pytest.raises(ComparisonInputError) as caught:
        compare(BROKEN, DUAL)
    assert caught.value.side == "base"


def test_unreadable_file_reports_side(tmp_path):
    with pytest.raises(ComparisonInputError) as caught:
        compare(DUAL, tmp_path / "missing.json")
    assert caught.value.side == "head"
    assert caught.value.diagnostics[0].code == "KF101"


def test_compile_failure_reports_side(tmp_path, dual):
    def clash(doc):
        doc["instances"][1]["namespace"] = "left"

    with pytest.raises(ComparisonInputError) as caught:
        compare(DUAL, write(tmp_path, edited(dual, clash)))
    assert caught.value.side == "head"
    assert caught.value.diagnostics[0].code == "KF303"


def test_tolerance_is_frozen():
    with pytest.raises(AttributeError):
        Tolerance().length = 1.0  # type: ignore[misc]
    with pytest.raises(AttributeError):
        Change("body", "b", "add").op = "remove"  # type: ignore[misc]


def test_pointer_ignores_fields_filled_by_defaults(tmp_path, dual):
    base = edited(dual, lambda d: d["instances"][1].pop("initial_joints"))
    head = edited(
        base, lambda d: d["instances"][1].update(initial_joints={"shoulder": 0.5})
    )
    change = only(run(tmp_path, base, head))
    assert (change.field, change.before, change.after) == (
        "initial_joints/shoulder",
        None,
        0.5,
    )
    assert change.base_pointer == "/instances/1"
    assert change.head_pointer == "/instances/1/initial_joints/shoulder"


def test_instance_rename_is_one_removal_and_one_addition(tmp_path, dual):
    head = edited(dual, lambda d: d["instances"][1].update(name="right2"))
    result = run(tmp_path, dual, head)
    assert [(c.kind, c.identity, c.op) for c in result.changes] == [
        ("instance", "right", "remove"),
        ("instance", "right2", "add"),
    ]


def test_result_carries_compiled_models_outside_equality_and_json():
    result = compare(DUAL, MOVED)
    assert result.base.instances["right"].pose.xyz == (2.0, 0.0, 0.0)
    assert result.head.instances["right"].pose.xyz == (2.25, 0.0, 0.0)
    assert result == DiffResult(result.changes, result.tolerance)
    assert "CompiledModel" not in repr(result)
    assert "instances" not in json.loads(result.to_json())
