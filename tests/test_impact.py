"""Tests for impact analysis and the dependency index."""

import copy
import json
from math import pi
from pathlib import Path

import pytest

from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.model.body import Body
from kinforge.model.graph import KinematicGraph
from kinforge.model.joint import Joint
from kinforge.parser.loader import load_document
from kinforge.review.diff import DiffResult, Tolerance, compare
from kinforge.review.impact import analyze, dependency_index

ROOT = Path(__file__).resolve().parent.parent
DUAL = ROOT / "examples" / "dual_arm.json"
MOVED = ROOT / "tests" / "fixtures" / "dual_arm_moved.json"
SIMPLE = ROOT / "examples" / "simple_arm.json"
DEFAULT = Tolerance()


def load(path):
    return json.loads(Path(path).read_text())


def run(tmp_path, base, head, tol=DEFAULT):
    for name, data in (("base", base), ("head", head)):
        (tmp_path / f"{name}.json").write_text(json.dumps(data))
    result = analyze(compare(tmp_path / "base.json", tmp_path / "head.json", tol))
    assert all(i.causes for i in result.impacts), result.impacts
    return result


def edited(base, edit):
    head = copy.deepcopy(base)
    edit(head)
    return head


def by_entity(result):
    return {i.entity: i for i in result.impacts}


def approx(vec, abs_=1e-9):
    return pytest.approx(vec, abs=abs_)


# --- graph and dependency index ------------------------------------------


def chain():
    bodies = {n: Body(n) for n in "abcd"}
    joints = {
        "ab": Joint("ab", "fixed", "a", "b"),
        "bc": Joint("bc", "fixed", "b", "c"),
        "bd": Joint("bd", "fixed", "b", "d"),
    }
    return KinematicGraph(bodies, joints)


def test_descendants_are_preorder_and_exclude_the_body():
    graph = chain()
    assert graph.descendants("a") == ["b", "c", "d"]
    assert graph.descendants("b") == ["c", "d"]
    assert graph.descendants("c") == []
    assert graph.children["b"][0][0] == "bc"


def test_dependency_index_lists_bodies_and_frames():
    model = compile_v1(load_document(DUAL))
    index = dependency_index(model)
    assert index["right/base"].bodies == ("right/arm_link",)
    assert index["right/base"].frames == ("right/marker", "right/tool0")
    assert index["right/arm_link"].bodies == ()
    assert index["right/arm_link"].frames == ("right/tool0",)


# --- the issue's cases -----------------------------------------------------


def test_moved_fixture_moves_only_the_right_arm():
    result = analyze(compare(DUAL, MOVED))
    assert [i.entity for i in result.impacts] == [
        "right/arm_link",
        "right/base",
        "right/marker",
        "right/tool0",
    ]
    for impact in result.impacts:
        assert impact.status == "moved"
        assert impact.instance == "right"
        assert impact.geometry.translation == approx((0.25, 0, 0))
        assert impact.geometry.angle == approx(0.0)
        assert impact.state.distance == approx(0.0)
        assert impact.causes == ("instance/right/pose/xyz/0",)
    (cause,) = result.causes
    assert (cause.label, cause.pointer) == ("placement", "/instances/1/pose/xyz/0")
    assert (cause.change.before, cause.change.after) == (2.0, 2.25)


def test_template_marker_edit_gives_both_markers_one_shared_cause(tmp_path):
    def edit(doc):
        doc["model"]["frames"][1]["pose"]["xyz"] = [0.5, 0, 0]

    result = run(tmp_path, load(DUAL), edited(load(DUAL), edit))
    found = by_entity(result)
    assert set(found) == {"left/marker", "right/marker"}
    assert found["left/marker"].causes == found["right/marker"].causes
    assert found["left/marker"].causes == ("frame/marker/pose/xyz/0",)
    assert found["left/marker"].geometry.translation == approx((0.1, 0, 0))
    assert found["right/marker"].geometry.translation == approx((0, 0.1, 0))
    assert found["right/marker"].local_before.xyz == (0.4, 0, 0)
    assert found["right/marker"].local_after.xyz == (0.5, 0, 0)
    (cause,) = result.causes
    assert cause.label == "definition"


def test_compensating_edits_keep_world_pose_and_report_both_causes(tmp_path):
    def edit(doc):
        doc["instances"][0]["pose"]["xyz"] = [0, 0, 0.1]
        doc["model"]["joints"][0]["origin"]["xyz"] = [0, 0, -0.05]

    base = load(SIMPLE)
    result = run(tmp_path, base, edited(base, edit))
    assert [i.entity for i in result.impacts] == ["arm1/arm_base"]
    assert result.impacts[0].geometry.translation == approx((0, 0, 0.1))
    assert {c.id: c.label for c in result.causes} == {
        "instance/arm1/pose/xyz/2": "placement",
        "joint/shoulder/origin/xyz/2": "definition",
    }


def test_default_angle_change_is_state_impact_only(tmp_path):
    def edit(doc):
        doc["instances"][1]["initial_joints"]["shoulder"] = 0.0

    base = load(DUAL)
    result = run(tmp_path, base, edited(base, edit))
    found = by_entity(result)
    assert set(found) == {"right/arm_link", "right/tool0"}
    for impact in found.values():
        assert impact.geometry.distance == approx(0.0)
        assert impact.geometry.angle == approx(0.0)
        assert impact.state.angle == approx(pi / 2)
        assert impact.causes == ("instance/right/initial_joints/shoulder",)
    # tool0 sits on the rotation axis, so only the link orientation shows it
    assert found["right/tool0"].state.distance == approx(0.0)


def test_limit_only_change_moves_nothing(tmp_path):
    def edit(doc):
        doc["model"]["joints"][0]["limits"]["upper"] = 3.24

    base = load(DUAL)
    result = run(tmp_path, base, edited(base, edit))
    assert result.impacts == ()
    assert [c.id for c in result.causes] == ["joint/shoulder/limits/upper"]


def test_mass_change_moves_nothing(tmp_path):
    base = load(DUAL)
    head = edited(base, lambda d: d["model"]["bodies"][0].update(mass=9.0))
    result = run(tmp_path, base, head)
    assert result.impacts == () and len(result.causes) == 1


# --- joint, body, frame, assembly and instance structure -----------------


def test_joint_origin_and_axis_seed_the_child_subtree(tmp_path):
    def edit(doc):
        doc["model"]["joints"][0]["origin"]["xyz"] = [0.1, 0, 0.05]
        doc["model"]["joints"][0]["axis"] = [0, 1, 0]

    base = load(DUAL)
    result = run(tmp_path, base, edited(base, edit))
    found = by_entity(result)
    assert "left/base" not in found and "right/base" not in found
    assert {"left/arm_link", "right/arm_link", "left/tool0", "right/tool0"} <= set(
        found
    )
    assert all(
        "joint/shoulder/origin/xyz/0" in i.causes
        and "joint/shoulder/axis/1" in i.causes
        for i in found.values()
    )


def test_unattributed_motion_is_impossible_on_the_fixtures(tmp_path):
    base = load(DUAL)
    heads = [
        edited(base, lambda d: d["model"]["frames"][0]["pose"].update(xyz=[0, 0, 0.3])),
        edited(base, lambda d: d["instances"][0].update(namespace="l")),
        edited(base, lambda d: d["instances"][1]["pose"].update(rpy=[0, 0, 0])),
    ]
    for head in heads:
        for impact in run(tmp_path, base, head).impacts:
            assert impact.causes, impact


def test_rename_instance_reports_added_and_removed_entities(tmp_path):
    base = load(DUAL)
    head = edited(
        base, lambda d: d["instances"][1].update(name="right2", namespace="r2")
    )
    result = run(tmp_path, base, head)
    found = by_entity(result)
    assert found["right/base"].status == "removed"
    assert found["r2/base"].status == "added"
    assert found["right/base"].geometry is None and found["r2/base"].state is None
    assert found["right/base"].local_after is None
    assert found["r2/base"].local_before is None
    assert "instance/right#remove" in found["right/base"].causes
    assert "instance/right2#add" in found["r2/base"].causes
    assert "left/base" not in found


def test_added_and_removed_template_frame(tmp_path):
    base = load(DUAL)
    head = edited(
        base,
        lambda d: d["model"]["frames"].append(
            {"name": "extra", "attached_to": "base", "pose": {"xyz": [0, 0, 1]}}
        ),
    )
    added = by_entity(run(tmp_path, base, head))
    assert {k: v.status for k, v in added.items()} == {
        "left/extra": "added",
        "right/extra": "added",
    }
    assert added["left/extra"].causes == ("frame/extra#add",)
    removed = run(tmp_path, head, base)
    assert {i.status for i in removed.impacts} == {"removed"}
    assert removed.impacts[0].local_before.xyz == (0, 0, 1)


def test_assembly_root_change_attributes_to_the_assembly(tmp_path):
    def doc(parent, child):
        return {
            "version": "0.1",
            "model": {
                "bodies": [{"name": "a"}, {"name": "b"}],
                "joints": [
                    {
                        "name": "j",
                        "type": "fixed",
                        "parent": parent,
                        "child": child,
                        "origin": {"xyz": [1, 0, 0]},
                    }
                ],
            },
            "assemblies": [
                {"name": "asm", "root": parent, "bodies": ["a", "b"], "joints": ["j"]}
            ],
            "instances": [{"name": "i", "assembly": "asm"}],
        }

    result = run(tmp_path, doc("a", "b"), doc("b", "a"))
    found = by_entity(result)
    assert found["i/a"].geometry.translation == approx((1, 0, 0))
    assert found["i/b"].geometry.translation == approx((-1, 0, 0))
    assert "assembly/asm/root" in found["i/a"].causes
    assert any(c.label == "definition" for c in result.causes)


def test_implicit_model_uses_local_keys(tmp_path):
    def doc(x):
        return {
            "version": "0.1",
            "model": {
                "bodies": [{"name": "a"}, {"name": "b"}],
                "joints": [
                    {
                        "name": "j",
                        "type": "fixed",
                        "parent": "a",
                        "child": "b",
                        "origin": {"xyz": [x, 0, 0]},
                    }
                ],
                "frames": [{"name": "f", "attached_to": "b"}],
            },
        }

    result = run(tmp_path, doc(1), doc(2))
    assert [(i.entity, i.entity_kind) for i in result.impacts] == [
        ("b", "body"),
        ("f", "frame"),
    ]
    assert result.impacts[0].instance is None
    assert result.impacts[0].geometry.translation == approx((1, 0, 0))
    assert result.impacts[0].causes == ("joint/j/origin/xyz/0",)


# --- state carrying ---------------------------------------------------------


def test_tightened_limit_does_not_crash_and_is_noted(tmp_path):
    base = load(DUAL)

    def edit(doc):
        doc["model"]["joints"][0]["limits"] = {"lower": -1.0, "upper": 1.0}
        for inst in doc["instances"]:
            inst["initial_joints"]["shoulder"] = 0.5

    result = run(tmp_path, base, edited(base, edit))
    assert any("base position" in n and "invalid on head" in n for n in result.notes)
    assert result.impacts  # the head default is used instead
    cited = set(by_entity(result)["left/arm_link"].causes)
    assert cited == {
        "joint/shoulder/limits/lower",
        "joint/shoulder/limits/upper",
        "instance/left_arm/initial_joints/shoulder",
    }


def test_joint_changed_to_fixed_does_not_crash(tmp_path):
    base = load(DUAL)

    def edit(doc):
        joint = doc["model"]["joints"][0]
        joint["type"] = "fixed"
        joint.pop("axis")
        joint.pop("limits")
        for inst in doc["instances"]:
            inst["initial_joints"] = {}

    result = run(tmp_path, base, edited(base, edit))
    assert any("changed type" in n for n in result.notes)
    assert "joint/shoulder/type" in by_entity(result)["left/arm_link"].causes


def test_removed_joint_position_is_ignored(tmp_path):
    base = load(DUAL)
    head = edited(base, lambda d: d["instances"][1].pop("initial_joints"))
    result = run(tmp_path, base, head)
    assert not result.notes
    assert result.impacts


# --- tolerance, errors, JSON -----------------------------------------------


@pytest.mark.parametrize("scale, count", [(0.5, 0), (2.0, 4)])
def test_movement_threshold_uses_diff_tolerance(tmp_path, scale, count):
    tol = Tolerance(length=1e-3, angle=1e-3, mass=1e-3)

    def edit(doc):
        doc["instances"][1]["pose"]["xyz"][0] = 2 + scale * tol.length

    base = load(DUAL)
    assert len(run(tmp_path, base, edited(base, edit), tol).impacts) == count


def test_analyze_requires_compiled_models():
    with pytest.raises(ValueError, match="compiled models"):
        analyze(DiffResult())


def test_identical_models_have_no_impacts():
    result = analyze(compare(DUAL, DUAL))
    assert (result.impacts, result.causes, result.notes) == ((), (), ())


def test_json_is_deterministic_and_sorted():
    first = analyze(compare(DUAL, MOVED)).to_json()
    assert first == analyze(compare(DUAL, MOVED)).to_json()
    data = json.loads(first)
    assert data["format"] == "kinforge.impact/1"
    assert data["units"] == {"m": "metre", "rad": "radian"}
    assert [i["entity"] for i in data["impacts"]] == sorted(
        i["entity"] for i in data["impacts"]
    )
    assert data["causes"][0]["pointer"] == "/instances/1/pose/xyz/0"
    marker = next(i for i in data["impacts"] if i["entity"] == "right/marker")
    assert marker["geometry"]["translation"] == [0.25, 0.0, 0.0]
    assert marker["local_before"] == {"rpy": None, "xyz": [0.4, 0.0, 0.0]}
    assert "-0.0" not in first


def test_json_of_added_and_removed_entities_has_null_deltas(tmp_path):
    base = load(DUAL)
    head = edited(
        base, lambda d: d["instances"][1].update(name="right2", namespace="r2")
    )
    data = json.loads(run(tmp_path, base, head).to_json())
    rows = {i["entity"]: i for i in data["impacts"]}
    assert rows["right/base"]["geometry"] is None
    assert rows["right/base"]["local_after"] is None
    assert rows["r2/base"]["local_before"] is None
    assert rows["r2/base"]["status"] == "added"
    cause = next(c for c in data["causes"] if c["id"] == "instance/right#remove")
    assert (cause["pointer"], cause["base_pointer"]) == ("/instances/1", "/instances/1")


def test_dependency_index_matches_an_eager_walk_and_is_lazy(monkeypatch):
    from kinforge.model.graph import KinematicGraph

    model = compile_v1(load_document(DUAL))
    calls = []
    original = KinematicGraph.descendants

    def counting(self, body):
        calls.append(body)
        return original(self, body)

    monkeypatch.setattr(KinematicGraph, "descendants", counting)
    index = dependency_index(model)
    assert calls == []  # nothing is walked until an entry is read
    assert len(index) == len(model.bodies) and list(index) == list(model.bodies)
    graph = model.graph()
    for body in model.bodies:
        below = original(graph, body)
        frames = [
            key
            for member in (body, *below)
            for key, frame in model.frames.items()
            if frame.attached_to == member
        ]
        assert index[body].bodies == tuple(below)
        assert sorted(index[body].frames) == sorted(frames)
    assert len(calls) == len(model.bodies)
    index["right/base"]
    assert len(calls) == len(model.bodies)  # cached
    with pytest.raises(KeyError):
        index["missing"]


def test_analysis_walks_only_the_bodies_a_change_touches(monkeypatch, tmp_path):
    import json

    from kinforge.model.graph import KinematicGraph
    from kinforge.review.diff import compare

    def chain_document(n, shift=0.0):
        bodies = [{"name": f"b{i}", "mass": 1.0} for i in range(n + 1)]
        joints = [
            {
                "name": f"j{i}",
                "type": "fixed",
                "parent": f"b{i}",
                "child": f"b{i + 1}",
                "origin": {"xyz": [0, 0, 0.1 + (shift if i == 0 else 0.0)]},
            }
            for i in range(n)
        ]
        return {
            "version": "1.0",
            "model": {"bodies": bodies, "joints": joints, "frames": []},
            "assemblies": [
                {
                    "name": "chain",
                    "root": "b0",
                    "bodies": [b["name"] for b in bodies],
                    "joints": [j["name"] for j in joints],
                }
            ],
            "instances": [{"name": "c", "assembly": "chain"}],
        }

    walked = {}
    for n in (20, 40):
        base, head = tmp_path / f"b{n}.json", tmp_path / f"h{n}.json"
        base.write_text(json.dumps(chain_document(n)))
        head.write_text(json.dumps(chain_document(n, 0.05)))
        diff = compare(base, head)
        calls = []
        original = KinematicGraph.descendants
        monkeypatch.setattr(
            KinematicGraph,
            "descendants",
            lambda self, body, calls=calls, original=original: (
                calls.append(body) or original(self, body)
            ),
        )
        result = analyze(diff)
        walked[n] = len(calls)
        assert len(result.impacts) == n  # every body below the moved joint
        monkeypatch.undo()
    # the number of walks does not grow with the chain
    assert walked[20] == walked[40] < 20
