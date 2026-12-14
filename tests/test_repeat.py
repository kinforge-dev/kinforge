"""Bounded repeat of component members and of placements (#48)."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from kinforge import api
from kinforge.compiler.components import lower_placements
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.errors import KinforgeError
from kinforge.exporters.sdf import render_sdf
from kinforge.parser.loader import load_document
from kinforge.review.diff import compare
from kinforge.review.impact import analyze

ROOT = Path(__file__).resolve().parents[1]
FILE = "parts/rack.component.json"


def roller(name):
    return {
        "name": name,
        "mass": 0.5,
        "collision": {"type": "cylinder", "radius": 0.04, "length": 0.3},
    }


def roller_joint(name, parent, child, x):
    return {
        "name": name,
        "type": "revolute",
        "parent": parent,
        "child": child,
        "origin": {"xyz": [x, 0, 0.1]},
        "axis": [0, 0, 1],
        "limits": {"lower": -1.0, "upper": 1.0},
    }


COMPONENT = {
    "format": "kinforge.component/1",
    "name": "rack",
    "version": "1",
    "parameters": {
        "pitch": {"type": "length", "unit": "m", "default": 0.25},
        "n": {"type": "integer", "default": 3, "minimum": 1, "maximum": 5000},
    },
    "model": {"bodies": [{"name": "frame", "mass": 10.0}], "joints": [], "frames": []},
    "repeats": [
        {
            "count": {"param": "n"},
            "spacing": [{"param": "pitch"}, 0, 0],
            "bodies": [roller("roller_{i}")],
            "joints": [
                roller_joint(
                    "roller_{i}_joint",
                    "frame",
                    "roller_{i}",
                    {"param": "pitch", "scale": 0, "offset": -0.25},
                )
            ],
        }
    ],
    "assembly": {"root": "frame"},
}

HAND = {
    "format": "kinforge.component/1",
    "name": "rack",
    "version": "1",
    "parameters": {"pitch": {"type": "length", "unit": "m", "default": 0.25}},
    "model": {
        "bodies": [
            {"name": "frame", "mass": 10.0},
            *[roller(f"roller_{k:04d}") for k in range(3)],
        ],
        "joints": [
            roller_joint(
                f"roller_{k:04d}_joint",
                "frame",
                f"roller_{k:04d}",
                {"param": "pitch", "scale": 0, "offset": -0.25 + k * 0.25},
            )
            for k in range(3)
        ],
        "frames": [],
    },
    "assembly": {"root": "frame"},
}


def doc(*placements):
    return {
        "version": "1.1",
        "components": [{"name": "rack", "version": "1", "path": FILE}],
        "model": {"bodies": []},
        "instances": list(placements) or [{"name": "a", "component": "rack@1"}],
    }


def project(tmp_path, document, component=COMPONENT):
    (tmp_path / "parts").mkdir(exist_ok=True)
    (tmp_path / FILE).write_text(json.dumps(component))
    path = tmp_path / "cell.json"
    path.write_text(json.dumps(document))
    return path


def build(path):
    return api.compile(api.load(path))


def issues(path):
    with pytest.raises(KinforgeError) as caught:
        build(path)
    return [(d.code, d.pointer) for d in caught.value.diagnostics]


def edited(base, edit):
    out = deepcopy(base)
    edit(out)
    return out


# --- equivalence -------------------------------------------------------------------


def test_three_member_repeat_equals_a_hand_written_component(tmp_path):
    generated = build(project(tmp_path, doc({"name": "a", "component": "rack@1"})))
    hand_dir = tmp_path / "hand"
    hand_dir.mkdir()
    written = build(project(hand_dir, doc(), HAND))
    assert render_sdf(generated) == render_sdf(written)
    assert list(generated.bodies) == list(written.bodies)


def test_three_placement_repeat_equals_three_hand_written_instances(tmp_path):
    repeated = doc(
        {
            "name": "r",
            "component": "rack@1",
            "pose": {"xyz": [1, 0, 0], "rpy": [0, 0, 0.5]},
            "repeat": {"count": 3, "spacing": [0, 0.8, 0]},
        }
    )
    written = doc(
        *[
            {
                "name": f"r_{k:04d}",
                "component": "rack@1",
                "pose": {"xyz": [1, 0.8 * k, 0], "rpy": [0, 0, 0.5]},
            }
            for k in range(3)
        ]
    )
    one = build(project(tmp_path, repeated))
    other_dir = tmp_path / "other"
    other_dir.mkdir()
    two = build(project(other_dir, written))
    assert render_sdf(one) == render_sdf(two)


def test_an_assembly_placement_repeats_too(tmp_path):
    document = {
        "version": "1.1",
        "model": {"bodies": [{"name": "box", "mass": 1.0}]},
        "assemblies": [{"name": "unit", "root": "box", "bodies": ["box"]}],
        "instances": [
            {
                "name": "u",
                "assembly": "unit",
                "namespace": "cell",
                "repeat": {"count": 2, "spacing": [1, 0, 0]},
            }
        ],
    }
    path = tmp_path / "d.json"
    path.write_text(json.dumps(document))
    model = build(path)
    assert sorted(model.bodies) == ["cell_0000/box", "cell_0001/box"]
    assert sorted(model.instances) == ["u_0000", "u_0001"]


def test_generated_instances_record_their_source_and_index(tmp_path):
    model = build(
        project(
            tmp_path,
            doc(
                {"name": "x", "component": "rack@1"},
                {
                    "name": "r",
                    "component": "rack@1",
                    "repeat": {"count": 2, "spacing": [1, 0, 0]},
                },
            ),
        )
    )
    seen = [(n, i.source, i.repeat_index) for n, i in model.instances.items()]
    assert seen == [
        ("x", None, None),
        ("r_0000", "/instances/1", 0),
        ("r_0001", "/instances/1", 1),
    ]


# --- stability -------------------------------------------------------------------


def test_appending_a_member_or_placement_keeps_every_other_key(tmp_path):
    def keys(count, n):
        d = tmp_path / f"c{count}_{n}"
        d.mkdir()
        path = project(
            d,
            doc(
                {
                    "name": "r",
                    "component": "rack@1",
                    "parameters": {"n": n},
                    "repeat": {"count": count, "spacing": [0, 1, 0]},
                }
            ),
        )
        return build(path)

    small, big = keys(12, 3), keys(13, 3)
    assert set(small.bodies) < set(big.bodies)
    assert set(small.joints) < set(big.joints)
    assert len(big.bodies) - len(small.bodies) == 4
    fewer, more = keys(1, 11), keys(1, 12)
    assert set(fewer.bodies) < set(more.bodies)
    assert len(more.bodies) - len(fewer.bodies) == 1


def test_diff_of_an_appended_placement_is_one_added_instance(tmp_path):
    def write(name, count):
        d = tmp_path / name
        d.mkdir()
        return project(
            d,
            doc(
                {
                    "name": "r",
                    "component": "rack@1",
                    "repeat": {"count": count, "spacing": [0, 1, 0]},
                }
            ),
        )

    result = compare(write("a", 2), write("b", 3))
    (change,) = result.changes
    assert (change.kind, change.identity, change.field) == (
        "instance",
        "r",
        "repeat/count",
    )
    assert (change.before, change.after) == (2, 3)
    assert (change.base_pointer, change.head_pointer) == (
        "/instances/0/repeat/count",
    ) * 2


def test_a_spacing_edit_moves_every_copy_with_its_cause(tmp_path):
    def write(name, step):
        d = tmp_path / name
        d.mkdir()
        return project(
            d,
            doc(
                {
                    "name": "r",
                    "component": "rack@1",
                    "repeat": {"count": 3, "spacing": [0, step, 0]},
                }
            ),
        )

    result = compare(write("a", 1.0), write("b", 2.0))
    (change,) = result.changes
    assert (change.field, change.before, change.after, change.unit) == (
        "repeat/spacing/y",
        1.0,
        2.0,
        "m",
    )
    moved = {i.instance for i in analyze(result).impacts if i.status == "moved"}
    assert moved == {"r_0001", "r_0002"}


# --- limits ----------------------------------------------------------------------


@pytest.mark.parametrize("count", [-1, 0, 1.5, "3", True, 1025, None])
def test_bad_placement_counts_are_kf308_at_the_count(tmp_path, count):
    path = project(
        tmp_path,
        doc(
            {
                "name": "r",
                "component": "rack@1",
                "repeat": {"count": count, "spacing": [1, 0, 0]},
            }
        ),
    )
    assert issues(path) == [("KF308", "/instances/0/repeat/count")]


def test_an_offset_that_overflows_is_kf308_not_an_internal_error(tmp_path):
    path = project(
        tmp_path,
        doc(
            {
                "name": "r",
                "component": "rack@1",
                "pose": {"xyz": [1e308, 0, 0]},
                "repeat": {"count": 1024, "spacing": [1e308, 0, 0]},
            }
        ),
    )
    assert issues(path) == [("KF308", "/instances/0/repeat/spacing")]


def test_a_member_offset_that_overflows_is_a_located_diagnostic(tmp_path):
    path = project(
        tmp_path,
        doc(
            {
                "name": "a",
                "component": "rack@1",
                "parameters": {"pitch": 1e308, "n": 5},
            }
        ),
    )
    found = issues(path)
    assert found and all(code == "KF217" for code, _ in found)
    assert all("repeats/0/joints/0/origin/xyz/0" in ptr for _, ptr in found)


def test_the_limits_themselves_are_accepted(tmp_path):
    for count in (1, 1024):
        d = tmp_path / str(count)
        d.mkdir()
        path = project(
            d,
            {
                "version": "1.1",
                "model": {"bodies": [{"name": "b", "mass": 1.0}]},
                "assemblies": [{"name": "u", "root": "b", "bodies": ["b"]}],
                "instances": [
                    {
                        "name": "r",
                        "assembly": "u",
                        "repeat": {"count": count, "spacing": [0.1, 0, 0]},
                    }
                ],
            },
        )
        assert len(build(path).instances) == count


def test_the_total_number_of_bodies_is_bounded_before_expansion(tmp_path):
    path = project(
        tmp_path,
        doc(
            {
                "name": "r",
                "component": "rack@1",
                "parameters": {"n": 100},
                "repeat": {"count": 1024, "spacing": [0, 1, 0]},
            }
        ),
    )
    assert issues(path) == [("KF308", "/instances/0/repeat/count")]


def test_the_body_limit_counts_plain_placements_too(tmp_path, monkeypatch):
    monkeypatch.setattr("kinforge.compiler.repeat.MAX_GENERATED", 30)
    placements = [
        {"name": f"p{k}", "component": "rack@1", "parameters": {"n": 10}}
        for k in range(3)
    ]  # 11 bodies each: the third placement passes 30
    assert issues(project(tmp_path, doc(*placements))) == [("KF308", "/instances/2")]


def test_member_counts_are_kf308_at_the_component_count_with_the_binding(tmp_path):
    path = project(
        tmp_path,
        doc({"name": "a", "component": "rack@1", "parameters": {"n": 4000}}),
    )
    with pytest.raises(KinforgeError) as caught:
        build(path)
    (item,) = caught.value.diagnostics
    assert (item.code, item.pointer) == ("KF308", f"{FILE}#/repeats/0/count")
    assert item.related == ("/instances/0/parameters/n",)


def test_a_literal_member_count_out_of_range_is_kf308(tmp_path):
    component = edited(COMPONENT, lambda c: c["repeats"][0].update(count=0))
    path = project(tmp_path, doc(), component)
    assert issues(path) == [("KF308", f"{FILE}#/repeats/0/count")]


# --- names, collisions and shape ---------------------------------------------------


def test_a_generated_member_cannot_overwrite_a_hand_written_one(tmp_path):
    component = edited(
        COMPONENT,
        lambda c: c["model"]["bodies"].append(roller("roller_0001")),
    )
    path = project(tmp_path, doc(), component)
    codes = [code for code, _ in issues(path)]
    assert codes == ["KF205"]


def test_a_generated_instance_cannot_overwrite_a_hand_written_one(tmp_path):
    path = project(
        tmp_path,
        doc(
            {"name": "r_0001", "component": "rack@1", "namespace": "other"},
            {
                "name": "r",
                "component": "rack@1",
                "repeat": {"count": 2, "spacing": [0, 1, 0]},
            },
        ),
    )
    assert issues(path) == [("KF301", "/instances/1/name")]


def test_a_namespace_is_numbered_with_each_copy(tmp_path):
    path = project(
        tmp_path,
        doc(
            {
                "name": "r",
                "component": "rack@1",
                "namespace": "rows",
                "repeat": {"count": 2, "spacing": [0, 1, 0]},
            }
        ),
    )
    model = build(path)
    assert {i.namespace for i in model.instances.values()} == {"rows_0000", "rows_0001"}


@pytest.mark.parametrize(
    "edit,pointer_suffix",
    [
        (lambda g: g["bodies"][0].update(name="roller"), "/repeats/0/bodies/0/name"),
        (
            lambda g: g["bodies"][0].update(name="a_{i}_{i}"),
            "/repeats/0/bodies/0/name",
        ),
        (lambda g: g.update(spacing=[1, 0]), "/repeats/0/spacing"),
        (lambda g: g.update(spacing=[1, 0, "x"]), "/repeats/0/spacing/2"),
        (lambda g: g.update(index="9x"), "/repeats/0/index"),
        (lambda g: g.update(extra=1), "/repeats/0/extra"),
        (lambda g: g.update(count={"param": "n", "scale": 2}), "/repeats/0/count"),
        (lambda g: g.update(count={"param": "nope"}), "/repeats/0/count"),
        (lambda g: g.update(spacing=[{"param": "n"}, 0, 0]), "/repeats/0/spacing/0"),
        (lambda g: g.update(repeats=[]), "/repeats/0/repeats"),
    ],
)
def test_malformed_groups_are_reported_in_the_component_file(
    tmp_path, edit, pointer_suffix
):
    component = edited(COMPONENT, lambda c: edit(c["repeats"][0]))
    path = project(tmp_path, doc(), component)
    found = issues(path)
    assert any(ptr.endswith(pointer_suffix) for _, ptr in found), found
    assert all(code in ("KF103", "KF216") for code, _ in found)


def test_validation_errors_of_generated_members_point_at_the_template(tmp_path):
    component = edited(
        COMPONENT, lambda c: c["repeats"][0]["bodies"][0].update(mass=-1.0)
    )
    path = project(tmp_path, doc(), component)
    (found,) = {p for _, p in issues(path)}
    assert found == f"{FILE}#/repeats/0/bodies/0/mass"


def test_a_port_names_a_generated_frame_and_is_checked(tmp_path):
    def with_port(frame):
        def edit(c):
            c["repeats"][0]["frames"] = [
                {"name": "tag_{i}", "attached_to": "roller_{i}"}
            ]
            c["ports"] = {"last": frame}

        return edited(COMPONENT, edit)

    good = project(tmp_path, doc(), with_port("tag_0002"))
    assert "a/tag_0002" in build(good).frames
    d = tmp_path / "bad"
    d.mkdir()
    assert issues(project(d, doc(), with_port("tag_0007")))[0][0] == "KF201"
    e = tmp_path / "worse"
    e.mkdir()
    assert issues(project(e, doc(), with_port("other")))[0][0] == "KF201"


# --- offsets ---------------------------------------------------------------------


def test_only_members_attached_outside_the_group_are_offset(tmp_path):
    component = edited(
        COMPONENT,
        lambda c: (
            c["repeats"][0]["bodies"].append({"name": "tip_{i}", "mass": 0.1}),
            c["repeats"][0]["joints"].append(
                {
                    "name": "tip_{i}_joint",
                    "type": "fixed",
                    "parent": "roller_{i}",
                    "child": "tip_{i}",
                    "origin": {"xyz": [0, 0, 0.5]},
                }
            ),
            c["repeats"][0]
            .setdefault("frames", [])
            .append({"name": "mark_{i}", "attached_to": "frame", "pose": {}}),
        ),
    )
    model = build(project(tmp_path, doc(), component))
    fk = forward_kinematics(model)
    for k in range(3):
        base = fk.relative(f"a/roller_{k:04d}", "a/frame")
        tip = fk.relative(f"a/tip_{k:04d}", f"a/roller_{k:04d}")
        assert base.translation == pytest.approx((0.25 * k - 0.25, 0, 0.1), abs=1e-12)
        assert tip.translation == pytest.approx((0, 0, 0.5), abs=1e-12)
    mark = model.frames["a/mark_0002"].pose.xyz
    assert mark == pytest.approx((0.5, 0, 0), abs=1e-12)


# --- provenance ------------------------------------------------------------------


def test_the_lowered_component_keeps_name_source_and_index(tmp_path):
    loaded = load_document(project(tmp_path, doc()))
    (lowered,) = lower_placements(loaded).values()
    snapshot = sorted(
        (key, ptr.split("#")[1], index)
        for key, (ptr, index) in lowered.provenance.items()
    )
    assert snapshot == [
        ("bodies/roller_0000", "/repeats/0/bodies/0", 0),
        ("bodies/roller_0001", "/repeats/0/bodies/0", 1),
        ("bodies/roller_0002", "/repeats/0/bodies/0", 2),
        ("joints/roller_0000_joint", "/repeats/0/joints/0", 0),
        ("joints/roller_0001_joint", "/repeats/0/joints/0", 1),
        ("joints/roller_0002_joint", "/repeats/0/joints/0", 2),
    ]


# --- the shipped example and documents without repeat -------------------------------


def test_the_shipped_example_builds_with_the_expected_size():
    model = api.compile(api.load(ROOT / "examples" / "conveyor_line.json"))
    assert len(model.instances) == 3
    assert len(model.bodies) == 3 * (1 + 11)
    assert render_sdf(model) == render_sdf(
        api.compile(api.load(ROOT / "examples" / "conveyor_line.json"))
    )


@pytest.mark.parametrize("version", ["0.1", "1.0"])
def test_older_versions_reject_repeat(version):
    from kinforge.parser.loader import parse_object

    data = {
        "version": version,
        "model": {"bodies": [{"name": "b"}]},
        "assemblies": [{"name": "u", "root": "b", "bodies": ["b"]}],
        "instances": [
            {"name": "x", "assembly": "u", "repeat": {"count": 2, "spacing": [1, 0, 0]}}
        ],
    }
    with pytest.raises(KinforgeError):
        parse_object(data)
