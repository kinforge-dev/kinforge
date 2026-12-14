"""Uniform-density inertia of primitives: formulas, placement, rotation and ``from``."""

import json
from math import pi

import pytest
from defusedxml.ElementTree import fromstring

from kinforge import api
from kinforge.errors import CompileError, SchemaValidationError
from kinforge.exporters.capabilities import preflight
from kinforge.exporters.sdf import render_sdf
from kinforge.exporters.urdf import render_urdf
from kinforge.model.body import Body, Geometry
from kinforge.model.inertia import (
    Inertial,
    box,
    derive_for,
    derive_uniform,
    rotate_inertia,
    solid_cylinder_z,
    solid_sphere,
)
from kinforge.model.pose import Pose, Transform


def diag(tensor):
    return tuple(tensor[i][i] for i in range(3))


# --- formulas, with sides that differ so a swapped axis cannot pass ------------


def test_box_formula_table():
    assert diag(box(12.0, 1.0, 2.0, 3.0)) == pytest.approx((13.0, 10.0, 5.0))
    assert diag(box(6.0, 0.5, 0.25, 4.0)) == pytest.approx(
        (6 * (0.25**2 + 16) / 12, 6 * (0.25 + 16) / 12, 6 * (0.25 + 0.0625) / 12)
    )


def test_sphere_2_kg_half_a_metre_is_0_2_on_every_axis():
    assert diag(solid_sphere(2.0, 0.5)) == pytest.approx((0.2, 0.2, 0.2))


def test_z_cylinder_2_kg_radius_0_1_has_axial_moment_0_01():
    tensor = solid_cylinder_z(2.0, 0.1, 0.4)
    assert tensor[2][2] == pytest.approx(0.01)
    assert tensor[0][0] == pytest.approx(2 * (3 * 0.01 + 0.16) / 12)
    assert tensor[0][0] == tensor[1][1]


@pytest.mark.parametrize(
    "make", [lambda m: box(m, 1, 2, 3), lambda m: solid_sphere(m, 0.5),
             lambda m: solid_cylinder_z(m, 0.1, 0.4)],
)  # fmt: skip
def test_moments_scale_with_mass(make):
    assert diag(make(4.0)) == pytest.approx(tuple(2 * v for v in diag(make(2.0))))


@pytest.mark.parametrize("k", [0.5, 3.0])
def test_moments_scale_with_the_square_of_a_length_scale(k):
    base = diag(box(2.0, 1, 2, 3)), diag(solid_cylinder_z(2.0, 0.1, 0.4))
    scaled = diag(box(2.0, k, 2 * k, 3 * k)), diag(
        solid_cylinder_z(2.0, 0.1 * k, 0.4 * k)
    )
    for before, after in zip(base, scaled, strict=True):
        assert after == pytest.approx(tuple(k * k * v for v in before))


# --- rotation ----------------------------------------------------------------------


def yaw(angle):
    return Transform.from_pose(Pose(xyz=None, rpy=(0, 0, angle))).rotation


def test_a_box_turned_90_degrees_about_z_swaps_its_x_and_y_moments():
    swapped = rotate_inertia(box(12.0, 1, 2, 3), yaw(pi / 2))
    assert diag(swapped) == pytest.approx((10.0, 13.0, 5.0))
    assert swapped[0][1] == pytest.approx(0.0, abs=1e-12)


def test_rotation_keeps_the_trace_symmetry_and_the_invariants():
    original = box(12.0, 1, 2, 3)
    turned = rotate_inertia(original, yaw(0.7))
    assert sum(diag(turned)) == pytest.approx(sum(diag(original)))
    assert turned[0][1] == turned[1][0] and turned[0][2] == turned[2][0]
    assert turned[0][1] != 0.0  # a general angle produces a product of inertia
    assert rotate_inertia(turned, yaw(-0.7)) == tuple(
        tuple(pytest.approx(v, abs=1e-12) for v in row) for row in original
    )


def test_a_tensor_in_a_rotated_com_frame_is_turned_into_the_body_axes():
    inertial = Inertial(
        12.0, 13.0, 10.0, 5.0, com=Pose(xyz=(1, 0, 0), rpy=(0, 0, pi / 2))
    )
    assert diag(inertial.tensor_in_body_axes()) == pytest.approx((10.0, 13.0, 5.0))
    assert Inertial(1.0, 1.0, 2.0, 3.0).tensor_in_body_axes() == (
        (1.0, 0.0, 0.0),
        (0.0, 2.0, 0.0),
        (0.0, 0.0, 3.0),
    )


# --- derive_for: placement and refusals --------------------------------------------


def test_a_cylinder_is_centred_half_its_length_up_and_a_box_on_the_origin():
    cylinder = derive_for(
        Body("c", mass=2.0, collision=Geometry("cylinder", radius=0.1, length=0.4)),
        "collision",
    )
    assert cylinder.com.xyz == pytest.approx((0, 0, 0.2)) and cylinder.com.rpy is None
    assert (cylinder.source, cylinder.izz) == (
        "computed:collision",
        pytest.approx(0.01),
    )
    block = derive_for(
        Body("b", mass=12.0, visual=Geometry("box", size=(1, 2, 3))), "visual"
    )
    assert block.com.xyz == (0.0, 0.0, 0.0) and block.source == "computed:visual"


def test_a_geometry_origin_moves_the_centre_and_turns_the_axes():
    """Regression: the derived inertial ignored the geometry's own origin."""
    placed = Geometry(
        "box",
        size=(1.0, 2.0, 3.0),
        origin=Pose(xyz=(1.0, 0.0, 0.0), rpy=(0, 0, pi / 2)),
    )
    body = Body("b", mass=12.0, collision=placed)
    derived, which = derive_uniform(body)
    assert which == "collision box"
    assert derived.com.xyz == (1.0, 0.0, 0.0) and derived.com.rpy == (0, 0, pi / 2)
    assert (derived.ixx, derived.iyy, derived.izz) == pytest.approx((13.0, 10.0, 5.0))
    assert diag(derived.tensor_in_body_axes()) == pytest.approx((10.0, 13.0, 5.0))


@pytest.mark.parametrize(
    "body, role, phrase",
    [
        (Body("m", mass=1.0, collision=Geometry("mesh", uri="a.stl")), "collision", "mesh"),
        (Body("n", mass=1.0), "collision", "no collision geometry"),
        (Body("v", mass=1.0, collision=Geometry("box", size=(1, 1, 1))), "visual", "no visual"),
        (Body("z", collision=Geometry("box", size=(1, 1, 1))), "collision", "positive mass"),
        (Body("s", mass=1.0, collision=Geometry("box", size=(1, 1, 1), scale=(2, 1, 1))),
         "collision", "scale"),
        (Body("d", mass=1.0, collision=Geometry("box")), "collision", "missing its dimensions"),
        (Body("r", mass=1.0, collision=Geometry("sphere")), "collision", "missing its dimensions"),
        (Body("o", mass=1.0, collision=Geometry("box", size=(1, 1, 1))),
         "everything", "unknown geometry role"),
    ],
)  # fmt: skip
def test_what_cannot_supply_a_uniform_distribution_is_refused(body, role, phrase):
    with pytest.raises(ValueError, match=phrase):
        derive_for(body, role)


def test_a_scaled_primitive_keeps_its_mass_in_the_urdf_fallback(tmp_path):
    """The exporters write the unscaled primitive, so the fallback derives from it."""
    data = document({"mass": 2.0, "ixx": 1, "iyy": 1, "izz": 1})
    body = data["model"]["bodies"][0]
    del body["inertial"]
    body["mass"] = 2.0
    body["collision"] = {"type": "box", "size": [0.2, 0.2, 0.2], "scale": [2, 1, 1]}
    model = compiled(data, tmp_path)
    inertial = fromstring(render_urdf(model)).find("link/inertial")
    assert float(inertial.find("mass").get("value")) == 2.0
    assert float(inertial.find("inertia").get("ixx")) == pytest.approx(2 * 0.08 / 12)
    findings = [d for d in preflight(model, "urdf") if d.code == "KF414"]
    assert "scale is ignored" in findings[0].message
    # an explicit `from` is an authoring request and still refuses the scale
    with pytest.raises(ValueError, match="scale"):
        derive_for(next(iter(model.bodies.values())), "collision")


def test_a_unit_scale_is_not_a_scale():
    body = Body(
        "b", mass=1.0, collision=Geometry("box", size=(1, 1, 1), scale=(1, 1, 1))
    )
    assert derive_for(body, "collision").ixx == pytest.approx(1 / 6)


# --- "from" in a schema 1.1 document -----------------------------------------------


def document(inertial, collision=None, visual=None, extra=None):
    body = {"name": "base", **(extra or {}), "inertial": inertial}
    if collision is not None:
        body["collision"] = collision
    if visual is not None:
        body["visual"] = visual
    return {
        "version": "1.1",
        "model": {"bodies": [body]},
        "assemblies": [{"name": "a", "root": "base", "bodies": ["base"]}],
        "instances": [{"name": "i", "assembly": "a"}],
    }


def compiled(data, tmp_path):
    path = tmp_path / "doc.json"
    path.write_text(json.dumps(data))
    return api.compile(api.load(path))


SPHERE = {"type": "sphere", "radius": 0.5}
CYLINDER = {"type": "cylinder", "radius": 0.1, "length": 0.4}


def test_from_collision_derives_the_tensor_and_records_where_it_came_from(tmp_path):
    model = compiled(
        document({"mass": 2.0, "from": "collision"}, collision=SPHERE), tmp_path
    )
    inertial = (
        model.bodies["i/base"].inertial
        if "i/base" in model.bodies
        else next(iter(model.bodies.values())).inertial
    )
    assert inertial.source == "computed:collision"
    assert (inertial.mass, inertial.ixx, inertial.iyy, inertial.izz) == pytest.approx(
        (2.0, 0.2, 0.2, 0.2)
    )


def test_from_visual_uses_the_visual_geometry(tmp_path):
    model = compiled(
        document({"mass": 2.0, "from": "visual"}, collision=SPHERE, visual=CYLINDER),
        tmp_path,
    )
    inertial = next(iter(model.bodies.values())).inertial
    assert inertial.source == "computed:visual"
    assert inertial.izz == pytest.approx(0.01) and inertial.com.xyz == pytest.approx(
        (0, 0, 0.2)
    )


def test_a_geometry_origin_in_the_document_places_a_derived_inertial(tmp_path):
    placed = {**CYLINDER, "origin": {"xyz": [0.0, 0.0, 1.0], "rpy": [pi / 2, 0, 0]}}
    model = compiled(
        document({"mass": 2.0, "from": "collision"}, collision=placed), tmp_path
    )
    inertial = next(iter(model.bodies.values())).inertial
    assert inertial.com.xyz == (0.0, 0.0, 1.0)
    assert inertial.com.rpy == pytest.approx((pi / 2, 0, 0))
    # The axial moment now lies along Y in the body axes.
    body_axes = inertial.tensor_in_body_axes()
    assert body_axes[1][1] == pytest.approx(0.01) and body_axes[2][2] == pytest.approx(
        0.0316666666
    )


def test_a_written_tensor_wins_over_from_and_is_not_overwritten(tmp_path):
    written = {"mass": 2.0, "ixx": 1.0, "iyy": 2.0, "izz": 3.0, "from": "collision"}
    model = compiled(document(written, collision=SPHERE), tmp_path)
    inertial = next(iter(model.bodies.values())).inertial
    assert (inertial.ixx, inertial.iyy, inertial.izz) == (1.0, 2.0, 3.0)
    assert inertial.source == "authored" and inertial.com is None


def test_a_written_inertial_is_authored(tmp_path):
    model = compiled(document({"mass": 2.0, "ixx": 1, "iyy": 1, "izz": 1}), tmp_path)
    assert next(iter(model.bodies.values())).inertial.source == "authored"


@pytest.mark.parametrize(
    "inertial, geometry, phrase",
    [
        ({"mass": 2.0, "from": "collision"}, {"type": "mesh", "uri": "a.stl"}, "mesh"),
        ({"mass": 2.0, "from": "collision"}, None, "no collision geometry"),
        ({"mass": 2.0, "from": "collision"}, {**SPHERE, "scale": [2, 1, 1]}, "scale"),
    ],
)
def test_from_that_cannot_be_satisfied_is_kf217_at_the_from_field(
    tmp_path, inertial, geometry, phrase
):
    with pytest.raises(CompileError) as raised:
        compiled(document(inertial, collision=geometry), tmp_path)
    (issue,) = raised.value.diagnostics
    assert (issue.code, issue.pointer) == ("KF312", "/model/bodies/0/inertial/from")
    assert phrase in issue.message and issue.remedy


@pytest.mark.parametrize(
    "inertial, pointer",
    [
        ({"mass": 2.0, "from": "both"}, "/model/bodies/0/inertial/from"),
        ({"mass": 2.0}, "/model/bodies/0/inertial"),
        ({"mass": 2.0, "ixx": 1, "iyy": 1}, "/model/bodies/0/inertial"),
        ({"mass": 2.0, "from": "collision", "pose": {"xyz": [0, 0, 1]}}, "/model/bodies/0/inertial"),
        ({"mass": 2.0, "from": "collision", "ixy": 0.1}, "/model/bodies/0/inertial"),
        ({"mass": 2.0, "from": None}, "/model/bodies/0/inertial"),
    ],
)  # fmt: skip
def test_malformed_from_is_a_load_error_with_a_pointer(tmp_path, inertial, pointer):
    path = tmp_path / "doc.json"
    path.write_text(json.dumps(document(inertial, collision=SPHERE)))
    with pytest.raises(SchemaValidationError) as raised:
        api.load(path)
    assert pointer in [d.pointer for d in raised.value.diagnostics]


def test_from_is_refused_in_older_schema_versions(tmp_path):
    data = document({"mass": 2.0, "from": "collision"}, collision=SPHERE)
    data["version"] = "1.0"
    path = tmp_path / "doc.json"
    path.write_text(json.dumps(data))
    with pytest.raises(SchemaValidationError):
        api.load(path)


# --- both exporters write the derived inertial -------------------------------------


def test_sdf_and_urdf_write_the_derived_pose_and_tensor(tmp_path):
    model = compiled(
        document({"mass": 2.0, "from": "collision"}, collision=CYLINDER), tmp_path
    )
    sdf = fromstring(render_sdf(model))
    inertial = sdf.find("model/link/inertial")
    assert [float(v) for v in inertial.findtext("pose").split()][:3] == pytest.approx(
        [0, 0, 0.2]
    )
    assert float(inertial.findtext("inertia/izz")) == pytest.approx(0.01)
    assert float(inertial.findtext("inertia/ixx")) == pytest.approx(0.0316666666)
    urdf = fromstring(render_urdf(model)).find("link/inertial")
    assert [float(v) for v in urdf.find("origin").get("xyz").split()] == pytest.approx(
        [0, 0, 0.2]
    )
    assert float(urdf.find("inertia").get("izz")) == pytest.approx(0.01)


def test_a_mass_only_body_gets_the_origin_aware_fallback_in_urdf(tmp_path):
    """The exporter's own fallback (KF414) now follows the geometry origin too."""
    data = document(
        {"mass": 12.0, "ixx": 1, "iyy": 1, "izz": 1},
        collision={
            "type": "box",
            "size": [1, 2, 3],
            "origin": {"xyz": [1, 0, 0], "rpy": [0, 0, pi / 2]},
        },
    )
    del data["model"]["bodies"][0]["inertial"]
    data["model"]["bodies"][0]["mass"] = 12.0
    model = compiled(data, tmp_path)
    link = fromstring(render_urdf(model)).find("link/inertial")
    origin = link.find("origin")
    assert [float(v) for v in origin.get("xyz").split()] == pytest.approx([1, 0, 0])
    assert float(origin.get("rpy").split()[2]) == pytest.approx(pi / 2)
    inertia = link.find("inertia")
    assert (float(inertia.get("ixx")), float(inertia.get("iyy"))) == pytest.approx(
        (13.0, 10.0)
    )
