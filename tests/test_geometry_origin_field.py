"""An optional geometry origin: schema 1.1 only, lowered, imported and exported."""

import json
from copy import deepcopy
from math import pi
from pathlib import Path

import pytest
from defusedxml.ElementTree import fromstring

from kinforge import api
from kinforge.analysis import world_bounds
from kinforge.compiler.compiled import CompiledInstance, CompiledModel
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.errors import ExportError, SchemaValidationError
from kinforge.exporters.mjcf import render_mjcf
from kinforge.exporters.sdf import render_sdf
from kinforge.exporters.urdf import render_urdf
from kinforge.importers.urdf import read_urdf
from kinforge.model.body import Body, Geometry, geometry_placement
from kinforge.model.pose import Pose, Transform
from kinforge.parser.loader import parse_object
from kinforge.review.diff import compare

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = {"xyz": [0.1, 0.2, 0.3], "rpy": [0.0, 0.0, pi / 2]}


def dual_arm(version: str = "1.1") -> dict:
    data = json.loads((ROOT / "examples" / "dual_arm.json").read_text())
    data["version"] = version
    return data


def with_origin(data: dict, role: str = "visual", body: int = 1) -> dict:
    data = deepcopy(data)
    data["model"]["bodies"][body][role]["origin"] = deepcopy(ORIGIN)
    return data


def write(tmp_path: Path, data: dict, name: str = "doc.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(data))
    return path


# --- schema ------------------------------------------------------------------


@pytest.mark.parametrize("version", ["0.1", "1.0"])
def test_older_documents_reject_a_geometry_origin(version: str) -> None:
    data = with_origin(dual_arm(version))
    if version == "0.1":
        data["instances"] = [
            {"name": i["name"], "assembly": i["assembly"], "pose": i.get("pose")}
            for i in data["instances"]
        ]
        for inst in data["instances"]:
            if inst["pose"] is None:
                del inst["pose"]
    with pytest.raises(SchemaValidationError) as exc:
        parse_object(data)
    assert "/model/bodies/1/visual/origin" in [d.pointer for d in exc.value.diagnostics]


def test_schema_11_accepts_an_origin_and_checks_its_shape() -> None:
    parse_object(with_origin(dual_arm()))
    bad = with_origin(dual_arm())
    bad["model"]["bodies"][1]["visual"]["origin"]["xyz"] = [1, 2]
    with pytest.raises(SchemaValidationError):
        parse_object(bad)
    extra = with_origin(dual_arm())
    extra["model"]["bodies"][1]["visual"]["origin"]["zzz"] = 1
    with pytest.raises(SchemaValidationError):
        parse_object(extra)


# --- lowering ----------------------------------------------------------------


def test_origin_lowers_onto_every_instantiated_body(tmp_path: Path) -> None:
    data = with_origin(with_origin(dual_arm(), "collision"), "visual")
    model = api.compile(api.load(write(tmp_path, data)))
    expected = Pose(xyz=(0.1, 0.2, 0.3), rpy=(0.0, 0.0, pi / 2))
    for key in ("left/arm_link", "right/arm_link"):
        assert model.bodies[key].visual.origin == expected
        assert model.bodies[key].collision.origin == expected
    assert model.bodies["left/base"].visual.origin is None
    model.validate()


def test_a_document_without_origins_compiles_exactly_as_before(tmp_path: Path) -> None:
    old = api.compile(api.load(write(tmp_path, dual_arm("1.0"), "a.json")))
    new = api.compile(api.load(write(tmp_path, dual_arm("1.1"), "b.json")))
    assert render_sdf(old) == render_sdf(new)
    assert render_urdf(old, instance="right") == render_urdf(new, instance="right")
    assert all(
        g is None or g.origin is None
        for b in new.bodies.values()
        for g in (b.visual, b.collision)
    )


def test_an_implicit_model_keeps_its_origins(tmp_path: Path) -> None:
    data = {
        "version": "1.1",
        "model": {
            "bodies": [
                {
                    "name": "a",
                    "mass": 1.0,
                    "visual": {"type": "sphere", "radius": 0.1, "origin": ORIGIN},
                }
            ]
        },
    }
    model = api.compile(api.load(write(tmp_path, data)))
    assert model.bodies["a"].visual.origin.xyz == (0.1, 0.2, 0.3)


# --- exporters ---------------------------------------------------------------


def _model_with(geometry: Geometry) -> CompiledModel:
    body = Body("a", mass=1.0, visual=geometry, collision=geometry)
    return CompiledModel({"a": body}, {}, {}, {"r": CompiledInstance("r", None, "a")})


def test_geometry_placement_prefers_the_origin_then_the_rule() -> None:
    cylinder = Geometry("cylinder", radius=0.1, length=0.6)
    assert geometry_placement(cylinder) == ((0.0, 0.0, 0.3), (0.0, 0.0, 0.0))
    placed = Geometry(
        "cylinder", radius=0.1, length=0.6, origin=Pose(xyz=(1.0, 0.0, 0.0), rpy=None)
    )
    assert geometry_placement(placed) == ((1.0, 0.0, 0.0), (0.0, 0.0, 0.0))
    assert geometry_placement(Geometry("sphere", radius=1.0, origin=Pose())) == (
        (0.0, 0.0, 0.0),
        (0.0, 0.0, 0.0),
    )


def test_urdf_and_sdf_write_the_origin_for_visual_and_collision() -> None:
    geometry = Geometry(
        "box", size=(1.0, 1.0, 1.0), origin=Pose((0.1, 0.2, 0.3), (0.0, 0.0, 1.5))
    )
    model = _model_with(geometry)
    urdf = fromstring(render_urdf(model))
    for role in ("visual", "collision"):
        origin = urdf.find(f"link/{role}/origin")
        assert origin.get("xyz") == "0.1 0.2 0.3" and origin.get("rpy") == "0.0 0.0 1.5"
    sdf = fromstring(render_sdf(model))
    for role in ("visual", "collision"):
        assert sdf.find(f"model/link/{role}/pose").text == "0.1 0.2 0.3 0.0 0.0 1.5"


def test_an_origin_replaces_the_cylinder_rule() -> None:
    geometry = Geometry(
        "cylinder", radius=0.1, length=0.6, origin=Pose(xyz=(0.0, 0.0, 0.0), rpy=None)
    )
    urdf = fromstring(render_urdf(_model_with(geometry)))
    assert urdf.find("link/visual/origin").get("xyz") == "0.0 0.0 0.0"
    bare = fromstring(
        render_urdf(_model_with(Geometry("cylinder", radius=0.1, length=0.6)))
    )
    assert (
        bare.find("link/visual/origin").get("xyz") == "0 0 0.3"
    )  # the rule, unchanged


def test_mjcf_refuses_a_placed_geometry() -> None:
    placed = Geometry("sphere", radius=0.1, origin=Pose(xyz=(1.0, 0.0, 0.0), rpy=None))
    with pytest.raises(ExportError, match="origin"):
        render_mjcf(_model_with(placed))


def _box_bounds(geometry: Geometry):
    (body,) = world_bounds(_model_with(geometry)).bodies
    return body.bounds


def test_bounds_follow_the_origin() -> None:
    plain = _box_bounds(Geometry("box", size=(1.0, 1.0, 1.0)))
    moved = _box_bounds(
        Geometry(
            "box", size=(1.0, 1.0, 1.0), origin=Pose(xyz=(2.0, 0.0, 0.0), rpy=None)
        )
    )
    assert moved.minimum[0] - plain.minimum[0] == pytest.approx(2.0)
    turned = _box_bounds(
        Geometry(
            "box", size=(1.0, 3.0, 1.0), origin=Pose(xyz=None, rpy=(0.0, 0.0, pi / 2))
        )
    )
    assert turned.maximum[0] - turned.minimum[0] == pytest.approx(3.0)  # turned about z
    assert turned.maximum[1] - turned.minimum[1] == pytest.approx(1.0)


# --- URDF import and round trip ----------------------------------------------

URDF = """<robot name="r">
  <link name="a"><inertial><mass value="1"/></inertial>
    <visual><origin xyz="0.1 0 0" rpy="0 0 1.5707963267948966"/>
      <geometry><mesh filename="m.dae" scale="2 2 2"/></geometry></visual>
    <collision><geometry><cylinder radius="0.1" length="0.4"/></geometry></collision>
  </link>
  <link name="b"><inertial><mass value="1"/></inertial>
    <visual><origin rpy="1.5707963267948966 0 0"/><geometry><box size="1 2 3"/></geometry></visual>
    <collision><origin xyz="0 0 0.2"/><geometry><cylinder radius="0.1" length="0.4"/></geometry></collision>
  </link>
  <joint name="j" type="fixed"><parent link="a"/><child link="b"/><origin xyz="0 0 1"/></joint>
</robot>"""


def test_the_importer_keeps_origins_and_the_rule_stays_implicit(tmp_path: Path) -> None:
    path = tmp_path / "r.urdf"
    path.write_text(URDF)
    result = read_urdf(path)
    a, b = result.model.bodies["a"], result.model.bodies["b"]
    assert a.visual.origin == Pose((0.1, 0.0, 0.0), (0.0, 0.0, pi / 2))
    assert a.visual.scale == (2.0, 2.0, 2.0)
    assert a.collision.origin == Pose(xyz=(0.0, 0.0, 0.0))  # a URDF cylinder is centred
    assert b.visual.origin == Pose(None, (pi / 2, 0.0, 0.0))
    assert b.collision.origin is None  # equal to the cylinder rule, so implicit
    assert not [d for d in result.coverage if "origin" in d.pointer]


def test_a_urdf_survives_a_kinforge_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "r.urdf"
    path.write_text(URDF)
    first = read_urdf(path).model
    again = tmp_path / "again.urdf"
    again.write_bytes(render_urdf(first, robot_name="r"))
    second = read_urdf(again).model
    for key, body in first.bodies.items():
        for role in ("visual", "collision"):
            before, after = getattr(body, role), getattr(second.bodies[key], role)
            assert sum(geometry_placement(before), ()) == pytest.approx(
                sum(geometry_placement(after), ())
            )
            assert before.type == after.type and before.uri == after.uri
            assert before.scale == after.scale


def test_the_diff_reports_a_moved_geometry(tmp_path: Path) -> None:
    base = write(tmp_path, with_origin(dual_arm()), "a.json")
    moved = with_origin(dual_arm())
    moved["model"]["bodies"][1]["visual"]["origin"]["xyz"] = [0.1, 0.2, 0.5]
    head = write(tmp_path, moved, "b.json")
    pointers = {c.base_pointer or c.head_pointer for c in compare(base, head).changes}
    assert "/model/bodies/1/visual/origin/xyz/2" in pointers


def test_a_component_body_keeps_its_geometry_origin(tmp_path: Path) -> None:
    component = {
        "format": "kinforge.component/1",
        "name": "part",
        "version": "1",
        "model": {
            "bodies": [
                {
                    "name": "frame",
                    "mass": 1.0,
                    "visual": {"type": "sphere", "radius": 0.1, "origin": ORIGIN},
                    "collision": {"type": "sphere", "radius": 0.1},
                }
            ]
        },
        "assembly": {"root": "frame"},
    }
    (tmp_path / "part.component.json").write_text(json.dumps(component))
    doc = {
        "version": "1.1",
        "components": [{"name": "part", "version": "1", "path": "part.component.json"}],
        "model": {"bodies": []},
        "instances": [
            {"name": "a", "component": "part@1"},
            {"name": "b", "component": "part@1", "namespace": "b"},
        ],
    }
    model = api.compile(api.load(write(tmp_path, doc)))
    assert len(model.bodies) == 2
    for body in model.bodies.values():
        assert body.visual.origin == Pose(xyz=(0.1, 0.2, 0.3), rpy=(0.0, 0.0, pi / 2))
        assert body.collision.origin is None
