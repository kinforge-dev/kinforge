"""Verify the experimental MJCF mapping without a simulator dependency."""

from dataclasses import replace
from math import dist, hypot
from pathlib import Path
from xml.etree.ElementTree import Element  # nosec B405

import pytest
from defusedxml.ElementTree import fromstring

from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.errors import ExportError
from kinforge.exporters.mjcf import render_mjcf
from kinforge.model.body import Geometry
from kinforge.model.joint import JointLimits
from kinforge.model.pose import Transform
from kinforge.parser.loader import load_document

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/mjcf_arm.json"
EXAMPLES = [
    ROOT / "examples" / f"{name}.json"
    for name in ("simple_arm", "industrial_arm", "dual_arm")
]


def compile_file(path: Path) -> CompiledModel:
    document = load_document(path)
    if document.version == "1.0":
        return compile_v1(document)
    return compile_v0(document)


def xml_pose(node: Element) -> Transform:
    px, py, pz = map(float, node.attrib["pos"].split())
    w, x, y, z = map(float, node.attrib["quat"].split())
    assert hypot(w, x, y, z) == pytest.approx(1.0, rel=0, abs=1e-14)
    return Transform(
        rotation=(
            (1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)),
            (2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)),
            (2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)),
        ),
        translation=(px, py, pz),
    )


@pytest.mark.parametrize("source", [*EXAMPLES, FIXTURE], ids=lambda path: path.stem)
def test_well_formed_deterministic_output_and_world_poses(source: Path) -> None:
    model = compile_file(source)
    first = render_mjcf(model)
    reordered = replace(
        model,
        bodies=dict(reversed(model.bodies.items())),
        joints=dict(reversed(model.joints.items())),
        frames=dict(reversed(model.frames.items())),
        instances=dict(reversed(model.instances.items())),
    )
    assert first == render_mjcf(reordered) == render_mjcf(compile_file(source))
    xml = fromstring(first)
    assert xml.tag == "mujoco"
    assert xml.find("compiler").attrib["angle"] == "radian"
    world = xml.find("worldbody")
    assert world is not None
    assert len(world.findall("body")) == len(model.graph().roots())
    assert len(world.findall(".//joint")) == len(model.joints)
    assert xml.find("keyframe") is None

    bodies = {}
    sites = {}
    pending = [(node, Transform()) for node in world.findall("body")]
    while pending:
        node, parent_pose = pending.pop()
        name = node.attrib["name"]
        assert name not in bodies
        pose = parent_pose.compose(xml_pose(node))
        bodies[name] = pose
        (geom,) = node.findall("geom")
        assert float(geom.attrib["mass"]) == model.bodies[name].mass
        for site in node.findall("site"):
            site_name = site.attrib["name"]
            assert site_name not in sites
            sites[site_name] = pose.compose(xml_pose(site))
        pending.extend((child, pose) for child in node.findall("body"))

    assert bodies.keys() == model.bodies.keys()
    assert sites.keys() == model.frames.keys()
    oracle = forward_kinematics(model, mode="zero")
    for name, actual in (bodies | sites).items():
        expected = oracle.world[name]
        assert dist(actual.translation, expected.translation) <= 1e-9
        for actual_row, expected_row in zip(
            actual.rotation, expected.rotation, strict=True
        ):
            assert actual_row == pytest.approx(expected_row, rel=0, abs=1e-12)


def test_geometry_and_joint_conventions() -> None:
    xml = fromstring(render_mjcf(compile_file(FIXTURE)))
    geoms = {
        body.attrib["name"]: body.find("geom").attrib for body in xml.findall(".//body")
    }
    assert geoms == {
        "arm1/base": {"type": "box", "size": "0.3 0.2 0.1", "mass": "4.0"},
        "arm1/arm": {"type": "cylinder", "size": "0.1 0.25", "mass": "2.0"},
        "arm1/slider": {"type": "sphere", "size": "0.08", "mass": "1.0"},
    }
    joints = {node.attrib["name"]: node.attrib for node in xml.findall(".//joint")}
    assert joints == {
        "arm1/swing": {
            "name": "arm1/swing",
            "type": "hinge",
            "axis": "0.0 0.0 1.0",
            "limited": "true",
            "range": "-1.5 1.0",
        },
        "arm1/extend": {
            "name": "arm1/extend",
            "type": "slide",
            "axis": "0.6666666666666666 -0.6666666666666666 0.3333333333333333",
            "limited": "true",
            "range": "-0.1 0.3",
        },
    }


def test_fixed_and_unlimited_joint() -> None:
    model = compile_file(FIXTURE)
    swing = model.joints["arm1/swing"]
    model.joints["arm1/swing"] = replace(swing, type="fixed", axis=None, limits=None)
    extend = model.joints["arm1/extend"]
    model.joints["arm1/extend"] = replace(extend, limits=None)
    xml = fromstring(render_mjcf(model))
    arm = xml.find("./worldbody/body/body")
    assert arm is not None
    assert arm.attrib["name"] == "arm1/arm"
    assert arm.find("joint") is None
    joint = arm.find("./body/joint")
    assert joint is not None
    assert joint.attrib["limited"] == "false"
    assert "range" not in joint.attrib


def test_visual_only_has_no_contacts() -> None:
    model = compile_file(FIXTURE)
    root = model.bodies["arm1/base"]
    model.bodies["arm1/base"] = replace(root, collision=None, visual=root.collision)
    geom = fromstring(render_mjcf(model)).find("./worldbody/body/geom")
    assert geom is not None
    assert geom.attrib["contype"] == geom.attrib["conaffinity"] == "0"
    assert float(geom.attrib["mass"]) == root.mass


@pytest.mark.parametrize(
    "changes,message",
    [
        ({"mass": None}, "positive mass"),
        ({"mass": 0}, "positive mass"),
        ({"collision": None}, "requires primitive geometry"),
        ({"visual": Geometry("mesh", uri="part.stl")}, "unsupported mesh"),
        ({"visual": Geometry("sphere", radius=1)}, "different visual and collision"),
    ],
)
def test_unsupported_body(changes: dict[str, object], message: str) -> None:
    model = compile_file(FIXTURE)
    model.bodies["arm1/base"] = replace(model.bodies["arm1/base"], **changes)
    with pytest.raises(ExportError, match=f"arm1/base.*{message}"):
        render_mjcf(model)


@pytest.mark.parametrize("limits", [JointLimits(None, 1), JointLimits(1, 1)])
def test_unsupported_joint_range(limits: JointLimits) -> None:
    model = compile_file(FIXTURE)
    model.joints["arm1/swing"] = replace(model.joints["arm1/swing"], limits=limits)
    with pytest.raises(ExportError, match="arm1/swing.*two increasing range bounds"):
        render_mjcf(model)


def test_rejects_missing_root_placement() -> None:
    model = compile_file(ROOT / "examples/dual_arm.json")
    model.instances = {
        "left_arm": replace(
            model.instances["left_arm"], members=None, initial_joints=None
        )
    }
    with pytest.raises(ExportError, match="one instance placement per root"):
        render_mjcf(model)


def test_implicit_root_and_invalid_graph() -> None:
    model = compile_file(FIXTURE)
    model.instances.clear()
    root = fromstring(render_mjcf(model)).find("./worldbody/body")
    assert root is not None
    assert root.attrib["name"] == "arm1/base"
    assert xml_pose(root) == Transform()

    swing = model.joints["arm1/swing"]
    model.joints["arm1/swing"] = replace(swing, child="missing")
    with pytest.raises(ExportError, match="Invalid model for MJCF.*unknown child"):
        render_mjcf(model)
