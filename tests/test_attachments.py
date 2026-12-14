"""Mating placements by named ports (#49)."""

import json
from copy import deepcopy
from math import pi

import pytest

from kinforge import api
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.errors import KinforgeError
from kinforge.exporters.sdf import render_sdf
from kinforge.model.pose import Pose, Transform
from kinforge.parser.loader import parse_object
from kinforge.review.diff import compare
from kinforge.review.impact import analyze

UNIT = {
    "version": "1.1",
    "model": {
        "bodies": [{"name": "base", "mass": 1.0}, {"name": "arm", "mass": 1.0}],
        "joints": [
            {
                "name": "swing",
                "type": "revolute",
                "parent": "base",
                "child": "arm",
                "origin": {"xyz": [0.2, 0, 0]},
                "axis": [0, 0, 1],
                "limits": {"lower": -3.0, "upper": 3.0},
            }
        ],
        "frames": [
            {"name": "out", "attached_to": "arm", "pose": {"xyz": [0.3, 0, 0]}},
            {"name": "in", "attached_to": "base", "pose": {"xyz": [0.5, 0, 0]}},
            {
                "name": "tilted",
                "attached_to": "base",
                "pose": {"xyz": [0, 0.1, 0.2], "rpy": [0.4, -0.3, 0.2]},
            },
        ],
    },
    "assemblies": [
        {"name": "unit", "root": "base", "bodies": ["base", "arm"], "joints": ["swing"]}
    ],
    "instances": [],
}


def doc(*instances):
    out = deepcopy(UNIT)
    out["instances"] = list(instances)
    return out


def build(data, tmp_path=None):
    return api.compile(parse_object(data))


def attach(name, parent, port="in", mate=None, **extra):
    spec = {"parent": parent, "port": port}
    if mate is not None:
        spec["mate"] = mate
    return {"name": name, "assembly": "unit", "attach": spec, **extra}


def issues(data):
    with pytest.raises(KinforgeError) as caught:
        build(data)
    return [(d.code, d.pointer) for d in caught.value.diagnostics]


def closure(model, child, child_port, parent, parent_port):
    fk = forward_kinematics(model)
    return fk.relative(f"{child}/{child_port}", f"{parent}/{parent_port}")


def close(got, want, abs_=1e-12):
    assert got.translation == pytest.approx(want.translation, abs=abs_)
    for g, w in zip(got.rotation, want.rotation, strict=True):
        assert g == pytest.approx(w, abs=abs_)


# --- hand calculation --------------------------------------------------------------


def test_a_mate_under_a_yawed_parent_matches_the_hand_calculation():
    parent = {
        "name": "a",
        "assembly": "unit",
        "pose": {"xyz": [2, 3, 0], "rpy": [0, 0, pi / 2]},
    }
    model = build(
        doc(parent, attach("b", "a/out", mate={"xyz": [0, 0, 0.1]})),
    )
    # 'out' is 0.3 along the arm, which hangs 0.2 from the base: (0.5, 0, 0) in the
    # parent's root, so the port is at (2, 3.5, 0) with basis yaw pi/2; the mate
    # lifts it to z = 0.1, and the child's own 'in' (0.5 along its x) sits 0.5
    # behind that along the port's x, which is world +y: root (2, 3.0, 0.1).
    pose = model.instances["b"].pose
    assert pose.xyz == pytest.approx((2.0, 3.0, 0.1), abs=1e-12)
    assert pose.rpy == pytest.approx((0.0, 0.0, pi / 2), abs=1e-12)
    close(
        closure(model, "b", "in", "a", "out"),
        Transform.from_pose(Pose(xyz=(0, 0, 0.1))),
    )


def test_hand_computed_translation_and_yaw():
    # parent root at (2, 3, 0) yawed pi/2; its frame 'in' is 0.5 along its x,
    # which is world +y: port at (2, 3.5, 0), basis yaw pi/2. The child port 'in' is
    # 0.5 along the child's x, so the child root sits 0.5 behind the port along the
    # port's x: (2, 3.5, 0) - 0.5 * (0, 1, 0) = (2, 3.0, 0), yaw pi/2.
    parent = {
        "name": "a",
        "assembly": "unit",
        "pose": {"xyz": [2, 3, 0], "rpy": [0, 0, pi / 2]},
    }
    model = build(doc(parent, attach("b", "a/in")))
    pose = model.instances["b"].pose
    assert pose.xyz == pytest.approx((2.0, 3.0, 0.0), abs=1e-12)
    assert pose.rpy == pytest.approx((0.0, 0.0, pi / 2), abs=1e-12)
    assert model.instances["b"].attached_to == "a/in"


# --- closure ---------------------------------------------------------------------


@pytest.mark.parametrize("state", [0.0, 0.7, -2.0])
@pytest.mark.parametrize("port", ["out", "in", "tilted"])
def test_closure_holds_for_rotated_ports_and_joint_states(state, port):
    mate = {"xyz": [0.01, -0.02, 0.03], "rpy": [0.1, 0.2, -0.3]}
    parent = {
        "name": "a",
        "assembly": "unit",
        "pose": {"xyz": [1, -2, 0.5], "rpy": [0.2, -0.1, 1.1]},
        "initial_joints": {"swing": state},
    }
    child = attach("b", f"a/{port}", port="tilted", mate=mate)
    model = build(doc(parent, child))
    want = Transform.from_pose(Pose(xyz=tuple(mate["xyz"]), rpy=tuple(mate["rpy"])))
    close(closure(model, "b", "tilted", "a", port), want)


def test_a_chain_resolves_in_dependency_order_whatever_the_authored_order():
    first = attach("c", "b/out", mate={"xyz": [0, 0, 0.1]})
    second = attach("b", "a/out", mate={"rpy": [0, 0, 0.3]})
    root = {"name": "a", "assembly": "unit", "pose": {"xyz": [0, 1, 0]}}
    model = build(doc(first, second, root))
    close(
        closure(model, "b", "in", "a", "out"),
        Transform.from_pose(Pose(rpy=(0, 0, 0.3))),
    )
    close(
        closure(model, "c", "in", "b", "out"),
        Transform.from_pose(Pose(xyz=(0, 0, 0.1))),
    )
    ordered = build(doc(root, second, first))
    for name in ("a", "b", "c"):
        assert ordered.instances[name].pose == model.instances[name].pose


# --- diagnostics -----------------------------------------------------------------


def test_attach_and_pose_or_repeat_together_are_kf309():
    both = attach("b", "a/in", pose={"xyz": [1, 0, 0]})
    other = attach("c", "a/in", repeat={"count": 2, "spacing": [0, 1, 0]})
    a = {"name": "a", "assembly": "unit"}
    assert issues(doc(a, both)) == [("KF309", "/instances/1/attach")]
    assert issues(doc(a, other)) == [("KF309", "/instances/1/attach")]


@pytest.mark.parametrize(
    "parent,port,pointer",
    [
        ("missing/in", "in", "/instances/1/attach/parent"),
        ("a", "in", "/instances/1/attach/parent"),
        ("a/nothing", "in", "/instances/1/attach/parent"),
        ("a/in", "nothing", "/instances/1/attach/port"),
    ],
)
def test_unknown_parents_and_ports_are_kf310_at_the_field(parent, port, pointer):
    a = {"name": "a", "assembly": "unit"}
    assert issues(doc(a, attach("b", parent, port=port))) == [("KF310", pointer)]


def test_cycles_and_self_attachment_are_kf311_with_the_witness():
    data = doc(attach("a", "b/in"), attach("b", "a/in"))
    with pytest.raises(KinforgeError) as caught:
        build(data)
    (item,) = caught.value.diagnostics
    assert item.code == "KF311" and item.pointer == "/instances/0/attach/parent"
    assert "a -> b -> a" in item.message
    assert issues(doc(attach("a", "a/in")))[0][0] == "KF311"


def test_older_versions_reject_attach():
    for version in ("0.1", "1.0"):
        data = {
            "version": version,
            "model": {"bodies": [{"name": "b"}]},
            "assemblies": [{"name": "u", "root": "b", "bodies": ["b"]}],
            "instances": [
                {"name": "x", "assembly": "u", "attach": {"parent": "y/f", "port": "f"}}
            ],
        }
        with pytest.raises(KinforgeError):
            parse_object(data)


# --- components, repeats, exports --------------------------------------------------

BELT = {
    "format": "kinforge.component/1",
    "name": "belt",
    "version": "1",
    "parameters": {"length": {"type": "length", "unit": "m", "default": 2.0}},
    "model": {
        "bodies": [{"name": "frame", "mass": 5.0}],
        "joints": [],
        "frames": [
            {
                "name": "in_port",
                "attached_to": "frame",
                "pose": {"xyz": [{"param": "length", "scale": -0.5}, 0, 0]},
            },
            {
                "name": "out_port",
                "attached_to": "frame",
                "pose": {"xyz": [{"param": "length", "scale": 0.5}, 0, 0]},
            },
        ],
    },
    "assembly": {"root": "frame"},
    "ports": {"in": "in_port", "out": "out_port"},
}


def belts(tmp_path, *instances):
    (tmp_path / "parts").mkdir(exist_ok=True)
    (tmp_path / "parts/belt.component.json").write_text(json.dumps(BELT))
    path = tmp_path / "line.json"
    path.write_text(
        json.dumps(
            {
                "version": "1.1",
                "components": [
                    {
                        "name": "belt",
                        "version": "1",
                        "path": "parts/belt.component.json",
                    }
                ],
                "model": {"bodies": []},
                "instances": list(instances),
            }
        )
    )
    return path


def test_component_ports_butt_two_belts_end_to_end(tmp_path):
    path = belts(
        tmp_path,
        {"name": "one", "component": "belt@1", "parameters": {"length": 4.0}},
        {
            "name": "two",
            "component": "belt@1",
            "attach": {"parent": "one/out", "port": "in"},
        },
    )
    model = api.compile(api.load(path))
    # one ends at x = 2; two (default length 2) has its 'in' 1.0 behind its centre
    assert model.instances["two"].pose.xyz == pytest.approx((3.0, 0.0, 0.0), abs=1e-12)
    # the same line written with an explicit pose gives the same transform
    explicit = belts(
        tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path,
        {"name": "one", "component": "belt@1", "parameters": {"length": 4.0}},
        {"name": "two", "component": "belt@1", "pose": {"xyz": [3.0, 0, 0]}},
    )
    other = api.compile(api.load(explicit))
    assert model.instances["two"].pose.rpy == (0.0, 0.0, 0.0)
    assert forward_kinematics(model).world == forward_kinematics(other).world


def test_a_copy_of_a_repeated_placement_can_be_a_parent():
    data = doc(
        {
            "name": "r",
            "assembly": "unit",
            "repeat": {"count": 2, "spacing": [0, 1, 0]},
        },
        attach("tail", "r_0001/out", mate={"xyz": [0, 0, 0.5]}),
    )
    model = build(data)
    close(
        closure(model, "tail", "in", "r_0001", "out"),
        Transform.from_pose(Pose(xyz=(0, 0, 0.5))),
    )


def test_sdf_bytes_are_deterministic_and_carry_the_resolved_pose():
    data = doc(
        {"name": "a", "assembly": "unit", "pose": {"xyz": [0, 0, 1]}},
        attach("b", "a/out", mate={"xyz": [0, 0, 0.2]}),
    )
    one, two = render_sdf(build(data)), render_sdf(build(deepcopy(data)))
    assert one == two
    pose = build(data).instances["b"].pose
    assert pose.xyz == pytest.approx((0.0, 0.0, 1.2), abs=1e-12)


# --- review ----------------------------------------------------------------------


def write(tmp_path, name, data):
    path = tmp_path / name
    path.write_text(json.dumps(data))
    return path


def test_a_mate_edit_is_one_direct_change_with_units(tmp_path):
    a = {"name": "a", "assembly": "unit"}
    base = write(tmp_path, "b.json", doc(a, attach("b", "a/out")))
    head = write(
        tmp_path, "h.json", doc(a, attach("b", "a/out", mate={"xyz": [0, 0, 0.1]}))
    )
    (change,) = compare(base, head).changes
    assert (change.kind, change.identity, change.field, change.unit) == (
        "instance",
        "b",
        "attach/mate/xyz/2",
        "m",
    )


def test_moving_the_parent_cites_the_pose_change_for_the_mated_child(tmp_path):
    def data(x):
        return doc(
            {"name": "a", "assembly": "unit", "pose": {"xyz": [x, 0, 0]}},
            attach("b", "a/out"),
        )

    result = compare(
        write(tmp_path, "b.json", data(0)), write(tmp_path, "h.json", data(1))
    )
    impact = analyze(result)
    moved = {i.entity: i.causes for i in impact.impacts if i.status == "moved"}
    assert moved["b/base"] == ("instance/a/pose/xyz/0",)
    assert moved["b/arm"] == ("instance/a/pose/xyz/0",)


def test_a_state_change_above_the_port_moves_the_child_with_its_cause(tmp_path):
    def data(angle):
        return doc(
            {
                "name": "a",
                "assembly": "unit",
                "initial_joints": {"swing": angle},
            },
            attach("b", "a/out"),
        )

    result = compare(
        write(tmp_path, "b.json", data(0.0)), write(tmp_path, "h.json", data(0.5))
    )
    impact = analyze(result)
    moved = {i.entity: i.causes for i in impact.impacts if i.status == "moved"}
    assert moved["b/base"] == ("instance/a/initial_joints/swing",)


# --- lint ------------------------------------------------------------------------


def test_lint_warns_when_the_parent_port_is_below_a_movable_joint():
    from kinforge.lint import run_rules

    def findings(port):
        model = build(doc({"name": "a", "assembly": "unit"}, attach("b", f"a/{port}")))
        return [d for d in run_rules(model).findings if d.code == "KFL514"]

    (found,) = findings("out")  # 'out' hangs from 'arm', below the swing joint
    assert "swing" in found.message and "'b'" in found.message
    assert findings("in") == []  # 'in' is on the base, above every joint


# --- overflow ----------------------------------------------------------------------


def test_a_mate_that_overflows_is_a_located_diagnostic_not_an_internal_error(
    tmp_path, capsys
):
    from kinforge.cli import main

    data = doc(
        {"name": "a", "assembly": "unit", "pose": {"xyz": [1e308, 0, 0]}},
        attach("b", "a/in", mate={"xyz": [1e308, 0, 0]}),
    )
    assert issues(data) == [("KF310", "/instances/1/attach/mate")]
    path = tmp_path / "overflow.json"
    path.write_text(json.dumps(data))
    assert main(["validate", str(path)]) == 1
    assert "not finite" in capsys.readouterr().err


def test_a_chain_reports_the_mate_that_first_overflows():
    data = doc(
        {"name": "a", "assembly": "unit"},
        attach("b", "a/in", mate={"xyz": [1e308, 0, 0]}),  # 1e308 is still finite
        attach("c", "b/in", mate={"xyz": [1e308, 0, 0]}),  # 2e308 is not
    )
    assert issues(data) == [("KF310", "/instances/2/attach/mate")]
