"""Resolve emitted SDF 1.8 poses by the SDF frame rules and compare with FK.

The resolver below is written from the SDF specification, not from the
emitter: a link pose without ``relative_to`` is relative to the model frame, a
joint pose without ``relative_to`` is relative to its child link, and any
``relative_to`` names another link, joint or frame in the same model.
"""

import copy
import json
from math import pi
from pathlib import Path

import pytest
from defusedxml.ElementTree import fromstring

from kinforge import api
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.errors import ExportError, SchemaValidationError
from kinforge.exporters.sdf import render_sdf
from kinforge.model.pose import Pose, Transform
from kinforge.parser.loader import load_document
from kinforge.utils.names import ns_join

ROOT = Path(__file__).resolve().parents[1]
TOL = 1e-9

EXAMPLES = [
    "examples/simple_arm.json",
    "examples/industrial_arm.json",
    "examples/dual_arm.json",
    "examples/warehouse_world.json",
    "tests/fixtures/two_arms.json",
    "tests/fixtures/dual_arm_moved.json",
    "tests/fixtures/dual_arm_rotated.json",
    "tests/fixtures/pedestal_arm.json",
]


def _pose(el):
    if el is None or not (el.text or "").strip():
        return Transform()
    vals = [float(v) for v in el.text.split()]
    return Transform.from_pose(Pose(tuple(vals[:3]), tuple(vals[3:])))


class ModelFrames:
    """Frame graph of one <model>, resolved into the model frame."""

    def __init__(self, model):
        self.elements = {}
        for tag in ("link", "joint", "frame"):
            for el in model.findall(tag):
                self.elements[el.get("name")] = el

    def resolve(self, name, stack=()):
        if name in stack:
            raise AssertionError(f"frame cycle: {' -> '.join(stack + (name,))}")
        el = self.elements[name]
        pose = el.find("pose")
        base = pose.get("relative_to") if pose is not None else None
        if not base:
            if el.tag == "joint":
                base = el.findtext("child")
            elif el.tag == "frame":
                base = el.get("attached_to")
        parent = self.resolve(base, stack + (name,)) if base else Transform()
        return parent.compose(_pose(pose))


def _models(sdf):
    return sdf.findall("model") + sdf.findall("world/model")


def _compiled(path):
    return api.compile(api.load(ROOT / path))


def _check(compiled):
    sdf = fromstring(render_sdf(compiled))
    fk = forward_kinematics(compiled, mode="zero")
    checked = 0
    for sdf_model in _models(sdf):
        inst = compiled.instances[sdf_model.get("name")]
        members = compiled.members_for(inst.name)
        model_world = _pose(sdf_model.find("pose"))
        frames = ModelFrames(sdf_model)
        keys = {**members.bodies, **members.frames}
        for local, key in keys.items():
            got = model_world.compose(frames.resolve(ns_join(inst.namespace, local)))
            want = fk.world[key]
            assert got.translation == pytest.approx(want.translation, abs=TOL), key
            for row_g, row_w in zip(got.rotation, want.rotation, strict=True):
                assert row_g == pytest.approx(row_w, abs=TOL), key
            checked += 1
        for local, key in members.joints.items():
            joint = compiled.joints[key]
            name = ns_join(inst.namespace, local)
            el = frames.elements[name]
            xyz = el.findtext("axis/xyz")
            if xyz is None:
                continue
            assert el.find("axis/xyz").get("expressed_in") is None
            got_dir = model_world.compose(frames.resolve(name)).apply_direction(
                tuple(float(v) for v in xyz.split())
            )
            pivot = fk.world[joint.parent].compose(Transform.from_pose(joint.origin))
            assert got_dir == pytest.approx(
                pivot.apply_direction(joint.axis), abs=TOL
            ), key
            checked += 1
    return checked


@pytest.mark.parametrize("path", EXAMPLES)
def test_links_frames_and_axes_match_forward_kinematics(path):
    assert _check(_compiled(path)) > 0


def test_dual_arm_right_tool0_is_not_at_model_origin():
    sdf = fromstring(render_sdf(_compiled("examples/dual_arm.json")))
    right = next(m for m in _models(sdf) if m.get("name") == "right")
    tool0 = ModelFrames(right).resolve("right/tool0")
    assert tool0.translation == pytest.approx((0, 0, 0.25), abs=TOL)


def test_rotated_parent_with_x_axis_child(tmp_path):
    data = json.loads((ROOT / "examples/dual_arm.json").read_text())
    data = copy.deepcopy(data)
    data["model"]["joints"][0]["origin"] = {"xyz": [0.3, 0, 0.05], "rpy": [0, 0, 0.5]}
    data["model"]["joints"][0]["axis"] = [1, 0, 0]
    data["instances"][1]["pose"] = {"xyz": [2, 1, 0], "rpy": [0, 0, pi / 2]}
    path = tmp_path / "rotated.json"
    path.write_text(json.dumps(data))
    assert _check(compile_v1(load_document(path))) > 0


def test_frame_without_pose_sits_at_its_attached_link(tmp_path):
    data = json.loads((ROOT / "examples/dual_arm.json").read_text())
    del data["model"]["frames"][0]["pose"]
    path = tmp_path / "no_pose.json"
    path.write_text(json.dumps(data))
    compiled = compile_v1(load_document(path))
    assert _check(compiled) > 0
    sdf = fromstring(render_sdf(compiled))
    link = sdf.find("world/model/link[@name='right/tool0']")
    assert link.find("pose").text == "0 0 0 0 0 0"


@pytest.mark.parametrize("path", EXAMPLES)
def test_generated_names_have_no_scope_delimiter(path):
    sdf = fromstring(render_sdf(_compiled(path)))
    for el in sdf.iter():
        assert "::" not in (el.get("name") or ""), el.get("name")


@pytest.mark.parametrize(
    "kind, pointer_path",
    [
        ("frames", "/model/frames/2/name"),
        ("bodies", "/model/bodies/2/name"),
        ("joints", "/model/joints/1/name"),
    ],
)
def test_reserved_suffix_is_rejected_at_load(tmp_path, kind, pointer_path):
    data = json.loads((ROOT / "examples/dual_arm.json").read_text())
    if kind == "joints":
        data["model"]["joints"].append(
            {**data["model"]["joints"][0], "name": "tool0__fixed"}
        )
    elif kind == "frames":
        data["model"]["frames"].append(
            {"name": "tool0__fixed", "attached_to": "base", "pose": {}}
        )
    else:
        data["model"]["bodies"].append({"name": "tool0__fixed", "mass": 1.0})
    path = tmp_path / "clash.json"
    path.write_text(json.dumps(data))
    with pytest.raises(SchemaValidationError) as raised:
        load_document(path)
    found = [(d.code, d.pointer) for d in raised.value.diagnostics]
    assert ("KF204", pointer_path) in found


def test_exporters_reject_generated_name_collisions_in_handbuilt_models():
    from kinforge.compiler.compiled import CompiledInstance, CompiledModel
    from kinforge.exporters.urdf import render_urdf
    from kinforge.model.body import Body
    from kinforge.model.frame import Frame

    for extra in ("body", "frame"):
        bodies = {"base": Body(name="base", mass=1.0)}
        frames = {"tool0": Frame(name="tool0", attached_to="base")}
        if extra == "body":
            bodies["tool0__fixed"] = Body(name="tool0__fixed", mass=1.0)
        else:
            frames["tool0__fixed"] = Frame(name="tool0__fixed", attached_to="base")
        model = CompiledModel(
            bodies=bodies,
            joints={},
            frames=frames,
            instances={},
        )
        if extra == "body":  # a second root; give SDF an instance instead
            model = CompiledModel(
                bodies={"base": bodies["base"]},
                joints={},
                frames={**frames, "tool0__fixed": Frame("tool0__fixed", "base")},
                instances={
                    "r": CompiledInstance(name="r", namespace=None, root_body="base")
                },
            )
        with pytest.raises(ExportError) as raised:
            render_urdf(model)
        assert raised.value.diagnostics[0].code == "KF204"
        assert raised.value.diagnostics[0].pointer == "/frames/tool0"
