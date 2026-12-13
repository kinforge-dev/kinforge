"""Name resolution and inspection reports over the dual-arm workcell."""

import json
from pathlib import Path

import pytest

from kinforge.compiler.compiled import CompiledInstance, CompiledModel
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.errors import KinforgeError
from kinforge.model.body import Body
from kinforge.parser.loader import load_document
from kinforge.review.query import inspect_model, resolve_name

ROOT = Path(__file__).parents[1]
BASELINE = ROOT / "examples/dual_arm.json"
MOVED = ROOT / "tests/fixtures/dual_arm_moved.json"


@pytest.fixture(scope="module")
def model():
    return compile_v1(load_document(BASELINE))


def test_qualified_and_unique_local_names(model):
    assert resolve_name(model, "left/tool0", "frame") == "left/tool0"


def test_ambiguous_local_name_lists_candidates(model):
    with pytest.raises(KinforgeError) as caught:
        resolve_name(model, "tool0", "frame")
    (issue,) = caught.value.diagnostics
    assert issue.code == "KF207"
    assert issue.related == ("left/tool0", "right/tool0")
    assert "left/tool0" in str(caught.value) and "right/tool0" in str(caught.value)


def test_unknown_name(model):
    with pytest.raises(ValueError, match="Unknown joint 'nope'"):
        resolve_name(model, "nope", "joint")


def test_unique_local_name_across_instances():
    bodies = {k: Body(name=k) for k in ("a/base", "b/base", "b/extra")}
    from kinforge.compiler.compiled import InstanceMembers

    insts = {
        "a": CompiledInstance(
            "a", "a", "a/base", members=InstanceMembers({"base": "a/base"}, {}, {})
        ),
        "b": CompiledInstance(
            "b",
            "b",
            "b/base",
            members=InstanceMembers({"base": "b/base", "extra": "b/extra"}, {}, {}),
        ),
    }
    m = CompiledModel(bodies, {}, {}, insts)
    assert resolve_name(m, "extra", "body") == "b/extra"
    with pytest.raises(KinforgeError):
        resolve_name(m, "base", "body")


@pytest.mark.parametrize("path", [BASELINE, MOVED])
def test_right_marker_in_its_base_basis(path):
    model = compile_v1(load_document(path))
    report = inspect_model(model, frame="right/marker", relative_to="right/base")
    (marker,) = report.frames
    assert marker.pose.translation == pytest.approx((0.4, 0, 0))
    assert report.bodies == ()


def test_overrides_use_local_names_and_report_source(model):
    joint = next(
        k
        for k in model.joints
        if k.startswith("right/") and model.joints[k].type != "fixed"
    )
    local = joint.split("/", 1)[1]
    with pytest.raises(KinforgeError):
        inspect_model(model, overrides={local: 0.0})
    report = inspect_model(model, overrides={joint: 0.1})
    row = next(j for j in report.joints if j.name == joint)
    assert (row.position, row.source, row.owner) == (0.1, "override", "right")


def test_report_contents(model):
    report = inspect_model(model, mode="zero")
    assert report.counts == {"bodies": 4, "frames": 4, "instances": 2, "joints": 2}
    assert [i.name for i in report.instances] == ["left_arm", "right"]
    assert report.instances[1].assembly is not None
    assert report.instances[1].source == "/instances/1"
    assert all(j.source == "zero" for j in report.joints)
    assert all(
        f.source and f.source.startswith("/model/frames/") for f in report.frames
    )
    assert {f.owner for f in report.frames} == {"left_arm", "right"}


def test_json_is_byte_stable_and_does_not_mutate(model):
    before = repr(model)
    first = inspect_model(model).to_json()
    second = inspect_model(model).to_json()
    assert first == second and repr(model) == before
    data = json.loads(first)
    assert data["units"] == {"angle": "rad", "length": "m"}
    assert "-0.0" not in first
    assert data["frames"][0]["pose"]["rpy"]


def test_report_is_frozen(model):
    report = inspect_model(model)
    with pytest.raises(AttributeError):
        report.version = "x"


def test_hand_built_model_without_sources():
    m = CompiledModel({"root": Body(name="root")}, {}, {}, {})
    report = inspect_model(m)
    assert report.bodies[0].owner is None and report.bodies[0].source is None
    assert report.instances == ()
