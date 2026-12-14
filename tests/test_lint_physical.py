"""Mass, scale and visual-versus-collision lint rules with measured evidence."""

import json
from dataclasses import replace
from math import pi
from pathlib import Path

import pytest

from kinforge import api
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.errors import SchemaValidationError
from kinforge.lint import RULES, run_rules
from kinforge.model.body import Geometry
from kinforge.model.pose import Pose
from kinforge.parser.models_v0 import DocumentV0

ROOT = Path(__file__).resolve().parent.parent
BOX = {"type": "box", "size": [1, 1, 1]}


def model_with(bodies, joints=()):
    return compile_v0(
        DocumentV0.model_validate(
            {
                "version": "0.1",
                "model": {"bodies": bodies, "joints": list(joints)},
            }
        )
    )


def body(name="b", mass=500.0, visual=None, collision=None, **extra):
    data = {"name": name, "mass": mass, **extra}
    if visual is not None:
        data["visual"] = visual
    if collision is not None:
        data["collision"] = collision
    return data


def findings(model, code, config=None):
    return [f for f in run_rules(model, config).findings if f.code == code]


# --- KFL507 density ----------------------------------------------------------


def test_density_in_range_passes():
    assert findings(model_with([body(collision=BOX)]), "KFL507") == []


@pytest.mark.parametrize(
    "mass,expected",
    [(5.0, "5 kg/m3"), (30000.0, "3e+04 kg/m3")],
)
def test_density_out_of_range_reports_measurement_and_range(mass, expected):
    (finding,) = findings(model_with([body(mass=mass, collision=BOX)]), "KFL507")
    assert expected in finding.message
    assert "collision box volume 1 m3" in finding.message
    assert "[50, 25000] kg/m3" in finding.message
    assert (
        finding.severity == "warning" and finding.pointer == "/bodies/b"
    )  # implicit models have no source map


def test_density_threshold_is_configurable():
    model = model_with([body(mass=40.0, collision=BOX)])
    assert len(findings(model, "KFL507")) == 1
    loosened = {"rules": {"KFL507": {"options": {"min_density": 10}}}}
    assert findings(model, "KFL507", loosened) == []
    tightened = {
        "rules": {"KFL507": {"options": {"min_density": 10, "max_density": 30}}}
    }
    (finding,) = findings(model, "KFL507", tightened)
    assert "density 40 kg/m3" in finding.message
    assert "[10, 30] kg/m3" in finding.message


def test_density_uses_visual_when_there_is_no_collision_and_skips_meshes():
    visual_only = model_with([body(mass=5.0, visual={"type": "sphere", "radius": 1})])
    (finding,) = findings(visual_only, "KFL507")
    assert "visual sphere" in finding.message
    mesh = {"type": "mesh", "uri": "package://m/a.stl"}
    assert findings(model_with([body(mass=5.0, collision=mesh)]), "KFL507") == []
    assert findings(model_with([body(mass=0.0, collision=BOX)]), "KFL507") == []
    assert findings(model_with([body(mass=None, collision=BOX)]), "KFL507") == []


# --- KFL508 ignored scale ----------------------------------------------------


def test_scale_on_a_primitive_is_reported_with_the_value():
    scaled = {"type": "box", "size": [600, 600, 250], "scale": [0.001, 0.001, 0.001]}
    (finding,) = findings(model_with([body(visual=scaled, mass=None)]), "KFL508")
    assert "visual box has scale (0.001, 0.001, 0.001)" in finding.message
    assert "ignore" in finding.message and "(1, 1, 1)" in finding.message


def test_unit_scale_and_mesh_scale_are_not_ignored_scale():
    unit = {"type": "cylinder", "radius": 1, "length": 1, "scale": [1, 1, 1]}
    mesh = {"type": "mesh", "uri": "m.stl", "scale": [0.001, 0.001, 0.001]}
    model = model_with([body(visual=unit, collision=mesh)])
    assert findings(model, "KFL508") == []


# --- KFL509 mesh scale -------------------------------------------------------


@pytest.mark.parametrize(
    "scale,word", [([1, 0, 1], "zero collapses"), ([1, -1, 1], "negative")]
)
def test_degenerate_mesh_scale(scale, word):
    mesh = {"type": "mesh", "uri": "m.stl", "scale": scale}
    (finding,) = findings(model_with([body(collision=mesh)]), "KFL509")
    assert word in finding.message and "> 0" in finding.message


def test_positive_mesh_scale_passes():
    mesh = {"type": "mesh", "uri": "m.stl", "scale": [0.001, 2, 1]}
    assert findings(model_with([body(collision=mesh)]), "KFL509") == []


# --- KFL510 visual versus collision -------------------------------------------


def test_matching_geometry_passes_and_same_extent_different_type_passes():
    cylinder = {"type": "cylinder", "radius": 0.5, "length": 1}
    assert findings(model_with([body(visual=BOX, collision=BOX)]), "KFL510") == []
    # A box proxy with the cylinder's bounding extent is not suspicious.
    proxy = {"type": "box", "size": [1, 1, 1]}
    assert (
        findings(model_with([body(visual=cylinder, collision=proxy)]), "KFL510") == []
    )


def test_extent_mismatch_reports_both_extents_ratio_and_limit():
    visual = {"type": "cylinder", "radius": 0.1, "length": 0.4}
    collision = {"type": "box", "size": [0.2, 0.2, 0.1]}
    (finding,) = findings(
        model_with([body(visual=visual, collision=collision)]), "KFL510"
    )
    assert "visual cylinder extent (0.2, 0.2, 0.4) m" in finding.message
    assert "collision box extent (0.2, 0.2, 0.1) m" in finding.message
    assert "factor of 4" in finding.message and "limit 1.5" in finding.message


def test_extent_limit_is_configurable_and_just_below_passes():
    visual = {"type": "box", "size": [1, 1, 1.4]}
    model = model_with([body(visual=visual, collision=BOX)])
    assert findings(model, "KFL510") == []  # ratio 1.4 against the 1.5 limit
    tight = {"rules": {"KFL510": {"options": {"max_extent_ratio": 1.2}}}}
    (finding,) = findings(model, "KFL510", tight)
    assert "factor of 1.4" in finding.message and "limit 1.2" in finding.message


def test_mesh_extent_is_unavailable_so_nothing_is_reported():
    mesh = {"type": "mesh", "uri": "m.stl"}
    assert findings(model_with([body(visual=mesh, collision=BOX)]), "KFL510") == []


# --- configuration and shipped examples ---------------------------------------


@pytest.mark.parametrize(
    "options",
    [{"nope": 1}, {"min_density": -1}, {"min_density": "10"}, {"min_density": True},
     {"min_density": 9e4}, []],
)  # fmt: skip
def test_invalid_options_are_coded_errors(options):
    model = model_with([body(collision=BOX)])
    with pytest.raises(SchemaValidationError) as caught:
        run_rules(model, {"rules": {"KFL507": {"options": options}}})
    assert caught.value.diagnostics[0].code == "KF110"


def test_rules_without_options_reject_them():
    model = model_with([body(collision=BOX)])
    with pytest.raises(SchemaValidationError):
        run_rules(model, {"rules": {"KFL508": {"options": {"x": 1}}}})


def test_catalog_lists_the_new_rules():
    assert {"KFL507", "KFL508", "KFL509", "KFL510", "KFL511", "KFL512", "KFL513"} <= (
        RULES.keys()
    )
    assert RULES["KFL507"].options == {"min_density": 50.0, "max_density": 25000.0}


@pytest.mark.parametrize("path", sorted((ROOT / "examples").glob("*.json")))
def test_shipped_examples_have_no_physical_findings(path):
    model = api.compile(api.load(path))
    report = run_rules(model)
    assert report.findings == ()
    assert report.rules_evaluated == sum(r.default_enabled for r in RULES.values())


def test_json_report_carries_the_measurements():
    model = model_with([body(mass=5.0, collision=BOX)])
    data = json.loads(run_rules(model).to_json())
    (finding,) = [f for f in data["findings"] if f["code"] == "KFL507"]
    assert "5 kg/m3" in finding["message"]


def test_a_body_with_an_inertial_and_no_mass_uses_the_inertial_mass():
    from kinforge.model.inertia import Inertial

    def with_inertial(mass):
        model = model_with([body(mass=None, collision=BOX)])
        key = next(iter(model.bodies))
        model.bodies[key] = replace(model.bodies[key], inertial=Inertial(mass, 1, 1, 1))
        return model

    plausible = run_rules(with_inertial(500.0))
    assert not [f for f in plausible.findings if f.code in ("KFL501", "KFL507")]
    # the 1 m3 box with a 5 kg inertial has a density of 5 kg/m3
    (light,) = findings(with_inertial(5.0), "KFL507")
    assert "5 kg/m3" in light.message


# --- KFL511 implausible dimension ---------------------------------------------


def test_a_dimension_in_range_passes_including_the_limits():
    for size in ([0.001, 1, 1], [50, 50, 50], [1, 1, 1]):
        geometry = {"type": "box", "size": size}
        assert findings(model_with([body(collision=geometry)]), "KFL511") == []


SMALL_X = (
    {"type": "box", "size": [0.0005, 1, 1]},
    "x = 0.0005 m is below the limit 0.001 m",
)
BIG_Y = ({"type": "box", "size": [1, 51, 1]}, "y = 51 m is above the limit 50 m")
BIG_SPHERE = ({"type": "sphere", "radius": 30}, "x = 60 m is above the limit 50 m")
THIN_DISK = (
    {"type": "cylinder", "radius": 0.2, "length": 0.0004},
    "z = 0.0004 m is below the limit 0.001 m",
)


@pytest.mark.parametrize("geometry, phrase", [SMALL_X, BIG_Y, BIG_SPHERE, THIN_DISK])
def test_implausible_dimension_reports_value_unit_threshold_and_frame(geometry, phrase):
    (finding,) = findings(model_with([body(collision=geometry)]), "KFL511")
    assert phrase in finding.message
    assert f"collision {geometry['type']} extent" in finding.message
    assert "link frame" in finding.message


def test_dimension_visual_role_threshold_options_and_meshes():
    tiny = {"type": "box", "size": [0.0005, 1, 1]}
    assert (
        "visual box" in findings(model_with([body(visual=tiny)]), "KFL511")[0].message
    )
    relaxed = {"rules": {"KFL511": {"options": {"min_dimension": 0.0001}}}}
    assert findings(model_with([body(collision=tiny)]), "KFL511", relaxed) == []
    mesh = {"type": "mesh", "uri": "m.stl"}
    assert findings(model_with([body(collision=mesh)]), "KFL511") == []


def test_dimension_options_must_be_ordered():
    model = model_with([body(collision=BOX)])
    with pytest.raises(SchemaValidationError) as caught:
        run_rules(model, {"rules": {"KFL511": {"options": {"min_dimension": 100}}}})
    assert caught.value.diagnostics[0].code == "KF110"


# --- KFL512 mesh bounds unavailable -------------------------------------------


def test_a_mesh_is_reported_as_unavailable_not_skipped_silently():
    mesh = {"type": "mesh", "uri": "m.stl"}
    (finding,) = findings(model_with([body(visual=mesh, collision=BOX)]), "KFL512")
    assert "visual mesh has no measurable bounds" in finding.message
    assert "KFL507" in finding.message and "unverified" in finding.message
    (both,) = findings(model_with([body(visual=mesh, collision=mesh)]), "KFL512")
    assert "visual and collision mesh" in both.message
    assert findings(model_with([body(visual=BOX, collision=BOX)]), "KFL512") == []


def test_the_mesh_report_can_be_suppressed_with_a_reason():
    mesh = {"type": "mesh", "uri": "m.stl"}
    model = model_with([body(name="arm", visual=mesh)])
    config = {
        "suppressions": [
            {"code": "KFL512", "selector": "arm", "reason": "Reviewed in CAD."}
        ]
    }
    assert findings(model, "KFL512", config) == []


# --- KFL513 inertia unavailable (opt-in) --------------------------------------

ON = {"rules": {"KFL513": {"enabled": True}}}


def test_missing_inertia_is_off_by_default_and_opt_in():
    model = model_with([body(mass=2.0, collision=BOX)])
    assert findings(model, "KFL513") == []
    (finding,) = findings(model, "KFL513", ON)
    assert "mass 2 kg but no inertial tensor" in finding.message
    assert "KF414" in finding.message
    assert run_rules(model, ON).rules_evaluated == run_rules(model).rules_evaluated + 1


def test_inertia_rule_skips_massless_bodies_and_bodies_with_an_inertial():
    from kinforge.model.inertia import Inertial

    assert findings(model_with([body(mass=0.0, collision=BOX)]), "KFL513", ON) == []
    model = model_with([body(mass=None, collision=BOX)])
    key = next(iter(model.bodies))
    model.bodies[key] = replace(model.bodies[key], inertial=Inertial(2.0, 1, 1, 1))
    assert findings(model, "KFL513", ON) == []


def test_opt_in_rule_can_take_a_severity_without_being_enabled():
    model = model_with([body(mass=2.0, collision=BOX)])
    config = {"rules": {"KFL513": {"severity": "error"}}}
    assert findings(model, "KFL513", config) == []
    both = {"rules": {"KFL513": {"enabled": True, "severity": "error"}}}
    assert findings(model, "KFL513", both)[0].severity == "error"


# --- KFL515 visual versus collision centre offset -----------------------------


def test_center_offset_reports_millimetres_and_limit():
    cylinder = {"type": "cylinder", "radius": 0.1, "length": 0.29}
    model = model_with([body(visual=cylinder, collision=BOX)])
    (finding,) = findings(model, "KFL515")
    assert finding.pointer == "/bodies/b"
    assert finding.severity == "warning"
    assert finding.message == (
        "Body 'b' visual and collision centres are 145 mm apart in the body frame, "
        "above the limit 0.1 m"
    )
    relaxed = {"rules": {"KFL515": {"options": {"max_center_offset": 0.15}}}}
    assert findings(model, "KFL515", relaxed) == []


@pytest.mark.parametrize("offset", [0.099, 0.1])
def test_center_offset_at_or_below_limit_passes(offset):
    cylinder = {"type": "cylinder", "radius": 0.1, "length": 2 * offset}
    assert findings(model_with([body(visual=cylinder, collision=BOX)]), "KFL515") == []


def test_co_centered_primitives_with_different_bases_pass():
    model = model_with([body(visual=BOX, collision=BOX)])
    model.bodies["b"] = replace(
        model.bodies["b"],
        visual=Geometry(
            "cylinder",
            radius=0.1,
            length=0.29,
            origin=Pose((0.3, 0, 0), (pi / 2, 0, 0)),
        ),
        collision=Geometry("box", size=(1, 1, 1), origin=Pose(xyz=(0.3, 0, 0))),
    )
    assert findings(model, "KFL515") == []


def test_mesh_center_is_unavailable():
    mesh = {"type": "mesh", "uri": "m.stl"}
    cylinder = {"type": "cylinder", "radius": 0.1, "length": 0.29}
    model = model_with([body(visual=mesh, collision=cylinder)])
    assert findings(model, "KFL515") == []
    assert "KFL515" in findings(model, "KFL512")[0].message


def test_offset_suppression_is_scoped_to_the_intentional_proxy():
    cylinder = {"type": "cylinder", "radius": 0.1, "length": 0.29}
    model = model_with(
        [body(name, visual=cylinder, collision=BOX) for name in ("guard", "arm")],
        [{"name": "mount", "type": "fixed", "parent": "guard", "child": "arm"}],
    )
    config = {
        "suppressions": [
            {
                "code": "KFL515",
                "selector": "guard",
                "reason": "The simplified collision box covers the lower contact zone.",
            }
        ]
    }
    assert len(findings(model, "KFL515")) == 2
    (finding,) = findings(model, "KFL515", config)
    assert finding.pointer == "/bodies/arm"
