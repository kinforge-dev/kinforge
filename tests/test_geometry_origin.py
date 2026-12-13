"""SDF and URDF place every geometry identically in its link frame."""

from pathlib import Path

import pytest
from defusedxml.ElementTree import fromstring

from kinforge.analysis import world_bounds
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.exporters.sdf import render_sdf
from kinforge.exporters.urdf import render_urdf
from kinforge.model.body import Geometry, geometry_origin
from kinforge.parser.loader import load_document
from kinforge.utils.names import ns_join

ROOT = Path(__file__).resolve().parents[1]
SOURCES = [
    "examples/simple_arm.json",
    "examples/industrial_arm.json",
    "examples/dual_arm.json",
    "examples/warehouse_world.json",
    "tests/fixtures/two_arms.json",
]
KINDS = ("visual", "collision")


def _xyz(text):
    return tuple(float(v) for v in text.split()[:3]) if text else (0.0, 0.0, 0.0)


def _sdf_placements(model):
    out = {}
    for sdf_model in fromstring(render_sdf(model)).iter("model"):
        for link in sdf_model.findall("link"):
            for kind in KINDS:
                node = link.find(kind)
                if node is not None:
                    shape = node.find("geometry")[0].tag
                    out[(link.get("name"), kind)] = (shape, _xyz(node.findtext("pose")))
    return out


def _urdf_placements(model, instance):
    out = {}
    for link in fromstring(render_urdf(model, instance=instance)).findall("link"):
        for kind in KINDS:
            node = link.find(kind)
            if node is not None:
                origin = node.find("origin")
                xyz = _xyz(origin.get("xyz") if origin is not None else None)
                out[(link.get("name"), kind)] = (node.find("geometry")[0].tag, xyz)
    return out


@pytest.mark.parametrize("source", SOURCES)
def test_sdf_and_urdf_place_every_geometry_identically(source):
    doc = load_document(ROOT / source)
    model = compile_v1(doc) if doc.version == "1.0" else compile_v0(doc)
    sdf = _sdf_placements(model)
    urdf = {}
    for name, inst in model.instances.items():
        links = _urdf_placements(model, name)
        for local, key in model.members_for(name).bodies.items():
            for kind in KINDS:
                if (key, kind) in links:
                    urdf[(ns_join(inst.namespace, local), kind)] = links[(key, kind)]
    assert urdf and urdf.keys() == sdf.keys()
    for key, (shape, xyz) in sdf.items():
        assert urdf[key][0] == shape
        assert urdf[key][1] == pytest.approx(xyz, abs=1e-12), key


def test_cylinders_extend_along_plus_z_and_boxes_are_centred():
    doc = load_document(ROOT / "examples/industrial_arm.json")
    model = compile_v0(doc) if doc.version == "0.1" else compile_v1(doc)
    placements = _sdf_placements(model)
    boxes = [v for v in placements.values() if v[0] == "box"]
    cylinders = [v for v in placements.values() if v[0] == "cylinder"]
    assert boxes and cylinders
    assert all(xyz == (0.0, 0.0, 0.0) for _, xyz in boxes)  # even on base links
    assert all(xyz[2] > 0 and xyz[:2] == (0.0, 0.0) for _, xyz in cylinders)


def test_geometry_origin_rule():
    assert geometry_origin(Geometry("cylinder", radius=0.1, length=0.4)) == (0, 0, 0.2)
    assert geometry_origin(Geometry("box", size=(1, 1, 1))) is None
    assert geometry_origin(Geometry("sphere", radius=1)) is None
    assert geometry_origin(Geometry("mesh", uri="file:///a.dae")) is None


@pytest.mark.parametrize("source", SOURCES)
def test_world_bounds_are_centred_where_the_exporters_place_geometry(source):
    """Each AABB centre is the exported geometry pose carried to world space."""
    doc = load_document(ROOT / source)
    model = compile_v1(doc) if doc.version == "1.0" else compile_v0(doc)
    kinematics = forward_kinematics(model, mode="default")
    sdf = _sdf_placements(model)
    checked = 0
    for record in world_bounds(model).bodies:
        if record.bounds is None or record.source is None:
            continue
        owner = model.instances[record.owner]
        name = next(
            ns_join(owner.namespace, local)
            for local, key in model.members_for(record.owner).bodies.items()
            if key == record.body
        )
        shape, xyz = sdf[(name, record.source)]
        expected = kinematics.world[record.body].apply_point(xyz)
        centre = tuple(
            (lo + hi) / 2
            for lo, hi in zip(record.bounds.minimum, record.bounds.maximum, strict=True)
        )
        assert centre == pytest.approx(expected, abs=1e-12), (record.body, shape)
        checked += 1
    assert checked
