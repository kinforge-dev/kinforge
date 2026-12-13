"""Both exporters write an authored inertial and never an inertial without inertia."""

import json
import logging
from copy import deepcopy
from pathlib import Path

import pytest
from defusedxml.ElementTree import fromstring

from kinforge import api
from kinforge.exporters.sdf import render_sdf
from kinforge.exporters.urdf import render_urdf
from kinforge.model.body import Body
from kinforge.model.inertia import Inertial
from kinforge.model.pose import Pose
from kinforge.parser.loader import parse_object

ROOT = Path(__file__).resolve().parents[1]
TENSOR = ("ixx", "ixy", "ixz", "iyy", "iyz", "izz")
INERTIAL = {
    "mass": 5.0,
    "pose": {"xyz": [0, 0, 0.05], "rpy": [0, 0, 0.5]},
    "ixx": 0.02,
    "iyy": 0.03,
    "izz": 0.04,
    "ixy": 0.001,
    "ixz": -0.002,
    "iyz": 0.003,
}


def dual_arm(**inertial) -> dict:
    """The dual-arm example as a 1.1 document with an inertial on the base body."""
    data = json.loads((ROOT / "examples/dual_arm.json").read_text())
    data["version"] = "1.1"
    data["model"]["bodies"][0]["inertial"] = {**deepcopy(INERTIAL), **inertial}
    return data


def floats(text):
    return [float(v) for v in text.split()]


def compiled(data):
    return api.compile(parse_object(data))


def link(root, name):
    return next(e for e in root.iter("link") if e.get("name") == name)


def sdf_link(xml: bytes, name: str):
    return link(fromstring(xml), name)


# --- SDF ----------------------------------------------------------------------


def test_sdf_writes_pose_mass_and_tensor_for_every_instance_of_the_body():
    root = fromstring(render_sdf(compiled(dual_arm())))
    for name in ("left/base", "right/base"):
        inertial = link(root, name).find("inertial")
        assert [child.tag for child in inertial] == ["pose", "mass", "inertia"]
        assert floats(inertial.findtext("pose")) == [0, 0, 0.05, 0, 0, 0.5]
        assert inertial.findtext("mass") == "5.0"
        assert [child.tag for child in inertial.find("inertia")] == list(TENSOR)
        assert [float(inertial.find("inertia").findtext(t)) for t in TENSOR] == [
            0.02,
            0.001,
            -0.002,
            0.03,
            0.003,
            0.04,
        ]


def test_sdf_tensor_is_written_in_the_axes_of_the_pose_without_rotation():
    # Rotating the centre-of-mass frame must not change the written numbers.
    for rpy in ([0, 0, 0], [0.3, -0.2, 1.1]):
        data = dual_arm(pose={"xyz": [0.1, 0, 0], "rpy": rpy})
        inertial = sdf_link(render_sdf(compiled(data)), "left/base").find("inertial")
        assert inertial.find("inertia").findtext("ixx") == "0.02"
        assert floats(inertial.findtext("pose")) == [0.1, 0, 0, *rpy]


def test_sdf_without_a_pose_puts_the_centre_of_mass_at_the_body_frame():
    data = dual_arm()
    del data["model"]["bodies"][0]["inertial"]["pose"]
    inertial = sdf_link(render_sdf(compiled(data)), "left/base").find("inertial")
    assert floats(inertial.findtext("pose")) == [0] * 6


def test_the_inertial_mass_is_used_when_the_body_has_no_mass_of_its_own():
    data = dual_arm()
    del data["model"]["bodies"][0]["mass"]
    root = fromstring(render_sdf(compiled(data)))
    assert link(root, "left/base").find("inertial/mass").text == "5.0"


def test_a_mass_only_body_keeps_the_legacy_sdf_output():
    root = fromstring(render_sdf(compiled(dual_arm())))
    inertial = link(root, "left/arm_link").find("inertial")  # mass only, no tensor
    assert [child.tag for child in inertial] == ["mass"]
    assert inertial.findtext("mass") == "2.0"


# --- URDF ---------------------------------------------------------------------


def urdf(data, instance="left_arm"):
    return fromstring(render_urdf(compiled(data), instance=instance))


def test_urdf_writes_origin_mass_and_inertia():
    inertial = link(urdf(dual_arm()), "left/base").find("inertial")
    assert [child.tag for child in inertial] == ["origin", "mass", "inertia"]
    origin = inertial.find("origin")
    assert floats(origin.get("xyz")) == [0, 0, 0.05]
    assert floats(origin.get("rpy")) == [0, 0, 0.5]
    assert inertial.find("mass").get("value") == "5.0"
    assert {k: float(v) for k, v in inertial.find("inertia").attrib.items()} == {
        "ixx": 0.02,
        "ixy": 0.001,
        "ixz": -0.002,
        "iyy": 0.03,
        "iyz": 0.003,
        "izz": 0.04,
    }


def test_urdf_derives_a_uniform_tensor_for_a_mass_only_body_with_one_primitive():
    # `left/arm_link`: 2 kg cylinder, radius 0.04, length 0.4, mass only.
    # radial = m r^2 / 2 = 0.0016; transverse = m (3 r^2 + L^2) / 12 = 0.0274667;
    # the centre is at L / 2 on +Z (the cylinder starts at the link origin).
    inertial = link(urdf(dual_arm()), "left/arm_link").find("inertial")
    assert floats(inertial.find("origin").get("xyz")) == [0, 0, 0.2]
    assert inertial.find("mass").get("value") == "2.0"
    tensor = {k: float(v) for k, v in inertial.find("inertia").attrib.items()}
    assert tensor["izz"] == pytest.approx(0.0016)
    assert tensor["ixx"] == tensor["iyy"] == pytest.approx(0.0274666667)
    assert tensor["ixy"] == tensor["ixz"] == tensor["iyz"] == 0


def test_urdf_writes_no_inertial_for_a_mass_without_one_primitive_geometry():
    data = dual_arm()
    arm = data["model"]["bodies"][1]
    del arm["visual"], arm["collision"]
    assert link(urdf(data), "left/arm_link").find("inertial") is None
    arm["collision"] = {"type": "mesh", "uri": "package://m/arm.stl"}
    arm["visual"] = {"type": "box", "size": [0.1, 0.1, 0.1]}
    assert link(urdf(data), "left/arm_link").find("inertial") is None  # mesh wins


def test_urdf_never_writes_an_inertial_without_inertia():
    root = urdf(dual_arm())
    assert list(root.iter("inertial"))
    for element in root.iter("inertial"):
        assert element.find("inertia") is not None


@pytest.mark.parametrize(
    "path", sorted((ROOT / "examples").glob("*.json")), ids=lambda p: p.stem
)
def test_no_example_produces_an_inertial_without_inertia(path):
    model = api.compile(api.load(path))
    for instance in sorted(model.instances):
        for element in fromstring(render_urdf(model, instance=instance)).iter(
            "inertial"
        ):
            assert element.find("inertia") is not None


def test_urdf_origin_defaults_to_the_body_frame():
    data = dual_arm()
    del data["model"]["bodies"][0]["inertial"]["pose"]
    origin = link(urdf(data), "left/base").find("inertial/origin")
    assert floats(origin.get("xyz")) == floats(origin.get("rpy")) == [0, 0, 0]


# --- 1.0 documents -------------------------------------------------------------


def test_sdf_of_version_1_0_documents_is_unchanged_by_this_feature():
    # The SDF goldens cover bytes; this pins that no tensor appears without an inertial.
    xml = render_sdf(api.compile(api.load(ROOT / "examples/dual_arm.json")))
    assert b"<inertia>" not in xml and b"<inertial><pose>" not in xml


def test_hand_built_body_exports_like_a_compiled_one():
    from xml.etree.ElementTree import Element, tostring  # nosec B405

    from kinforge.exporters.sdf import _emit_inertial

    link_element = Element("link")
    body = Body(
        "b", inertial=Inertial(2.0, 1 / 3, 1 / 3, 1 / 3, com=Pose((0, 0, 0), (0, 0, 0)))
    )
    _emit_inertial(link_element, body)
    text = tostring(link_element, encoding="unicode")
    assert "<mass>2.0</mass>" in text and f"<ixx>{1 / 3}</ixx>" in text


# --- reporting ------------------------------------------------------------------


def test_preflight_reports_each_mass_only_body_once_for_the_exported_robot(caplog):
    with caplog.at_level(logging.WARNING, logger="kinforge.exporters.capabilities"):
        render_urdf(compiled(dual_arm()), instance="left_arm")
    lines = [r.getMessage() for r in caplog.records if "KF414" in r.getMessage()]
    assert len(lines) == 1
    assert "left/arm_link" in lines[0] and "uniform density" in lines[0]
    assert "collision cylinder" in lines[0] and "approximate" in lines[0]
    assert not any("left/base" in line for line in lines)  # it has an inertial
    assert not any("right/" in line for line in lines)  # not part of this robot


def test_preflight_says_when_the_mass_is_dropped(caplog):
    data = dual_arm()
    del data["model"]["bodies"][1]["visual"], data["model"]["bodies"][1]["collision"]
    with caplog.at_level(logging.WARNING, logger="kinforge.exporters.capabilities"):
        render_urdf(compiled(data), instance="left_arm")
    (line,) = [r.getMessage() for r in caplog.records if "KF414" in r.getMessage()]
    assert "the mass is dropped" in line and "left/arm_link" in line
