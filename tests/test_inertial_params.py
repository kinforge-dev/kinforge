"""Mass and inertia that follow the parameters of a component (#52 follow-up)."""

import json
import re
import shutil
from math import pi
from pathlib import Path

import pytest

from kinforge import api
from kinforge.cli import main
from kinforge.errors import KinforgeError
from kinforge.review.diff import compare

ROOT = Path(__file__).resolve().parents[1]
CELL = ROOT / "examples" / "conveyor_cell.json"


def P(name, **extra):
    return {"param": name, **extra}


def op(name, *args):
    return {"op": name, "args": list(args)}


def cell(tmp_path, infeed=None):
    shutil.copytree(ROOT / "examples" / "parts", tmp_path / "parts")
    data = json.loads(CELL.read_text())
    data["instances"][0]["parameters"].update(infeed or {})
    path = tmp_path / "cell.json"
    path.write_text(json.dumps(data))
    return path


def build(path):
    return api.compile(api.load(path))


# --- the conveyor's masses -----------------------------------------------------------


def roller_physics(density, radius, width):
    length = width - 0.04
    mass = density * pi * radius**2 * length
    side = mass / 12 * (3 * radius**2 + length**2)
    return mass, side, mass * radius**2 / 2, length / 2


@pytest.mark.parametrize(
    "density,radius,width",
    [(2000.0, 0.04, 0.6), (7800.0, 0.06, 1.1), (50.0, 0.01, 0.3)],
)
def test_a_roller_follows_its_radius_length_and_density(
    tmp_path, density, radius, width
):
    path = cell(
        tmp_path,
        {"roller_density": density, "roller_radius": radius, "width": width},
    )
    body = build(path).bodies["infeed/roller_0005"]
    mass, side, axial, half = roller_physics(density, radius, width)
    inertial = body.inertial
    assert inertial.mass == pytest.approx(mass, rel=1e-12)
    assert (inertial.ixx, inertial.iyy) == (pytest.approx(side), pytest.approx(side))
    assert inertial.izz == pytest.approx(axial)
    assert inertial.com.xyz == pytest.approx((0.0, 0.0, half))


def test_the_frame_is_a_box_of_the_stated_density(tmp_path):
    path = cell(
        tmp_path, {"length": 4.0, "width": 0.5, "height": 0.3, "frame_density": 300.0}
    )
    inertial = build(path).bodies["infeed/frame"].inertial
    mass = 300.0 * 4.0 * 0.5 * 0.3
    assert inertial.mass == pytest.approx(mass)
    assert inertial.ixx == pytest.approx(mass / 12 * (0.5**2 + 0.3**2))
    assert inertial.iyy == pytest.approx(mass / 12 * (4.0**2 + 0.3**2))
    assert inertial.izz == pytest.approx(mass / 12 * (4.0**2 + 0.5**2))


def test_the_total_mass_of_the_cell_is_the_sum_of_its_parts():
    model = build(CELL)
    total = sum(body.inertial.mass for body in model.bodies.values())
    frames = 400.0 * (5.0 * 0.6 * 0.2 + 3.0 * 0.8 * 0.2)
    rollers = 2000.0 * pi * 0.04**2 * ((0.6 - 0.04) * 13 + (0.8 - 0.04) * 7)
    assert total == pytest.approx(frames + rollers, rel=1e-12)


def test_the_exporters_write_the_derived_values(tmp_path):
    model = build(cell(tmp_path, {"roller_density": 3000.0}))
    mass = roller_physics(3000.0, 0.04, 0.6)[0]
    sdf = api.render(model, "sdf").decode()
    assert f"<mass>{mass!r}</mass>" in sdf or re.search(
        rf"<mass>{mass:.10g}", sdf
    ), sdf[:200]
    urdf = api.render(model, "urdf", instance="infeed").decode()
    assert re.search(r'<mass value="%s' % f"{mass:.10g}"[:8], urdf)


def test_a_parameter_edit_is_a_diff_with_the_unit_of_the_parameter(tmp_path):
    base = (
        cell(tmp_path / "a", {"roller_density": 2000.0})
        if (tmp_path / "a").mkdir() is None
        else None
    )
    head = (
        cell(tmp_path / "b", {"roller_density": 2600.0})
        if (tmp_path / "b").mkdir() is None
        else None
    )
    (change,) = compare(base, head).changes
    assert (change.field, change.unit) == ("parameters/roller_density", "kg/m^3")
    assert (change.before, change.after) == (2000.0, 2600.0)


# --- typing and guards ------------------------------------------------------------------

BASE = {
    "format": "kinforge.component/1",
    "name": "part",
    "version": "1",
    "parameters": {
        "density": {"type": "density", "unit": "kg/m^3", "default": 1000.0},
        "radius": {"type": "length", "unit": "m", "default": 0.1},
        "mass": {"type": "mass", "unit": "kg", "default": 2.0, "minimum": 0.5},
    },
    "model": {
        "bodies": [
            {
                "name": "b",
                "inertial": {
                    "mass": P("mass"),
                    "ixx": op("mul", P("mass"), op("mul", P("radius"), P("radius"))),
                    "iyy": op("mul", P("mass"), op("mul", P("radius"), P("radius"))),
                    "izz": op("mul", P("mass"), op("mul", P("radius"), P("radius"))),
                },
            }
        ],
        "joints": [],
        "frames": [],
    },
    "assembly": {"root": "b"},
}


def project(tmp_path, component, parameters=None):
    (tmp_path / "parts").mkdir(exist_ok=True)
    (tmp_path / "parts/part.component.json").write_text(json.dumps(component))
    instance = {"name": "x", "component": "part@1"}
    if parameters is not None:
        instance["parameters"] = parameters
    path = tmp_path / "cell.json"
    path.write_text(
        json.dumps(
            {
                "version": "1.1",
                "components": [
                    {
                        "name": "part",
                        "version": "1",
                        "path": "parts/part.component.json",
                    }
                ],
                "model": {"bodies": []},
                "instances": [instance],
            }
        )
    )
    return path


def failures(path):
    with pytest.raises(KinforgeError) as caught:
        build(path)
    return [(d.code, d.pointer, d.message, d.related) for d in caught.value.diagnostics]


def edited(edit):
    import copy

    out = copy.deepcopy(BASE)
    edit(out)
    return out


def test_a_mass_parameter_and_a_tensor_built_from_it_compile(tmp_path):
    inertial = (
        build(project(tmp_path, BASE, {"mass": 3.0, "radius": 0.2}))
        .bodies["x/b"]
        .inertial
    )
    assert inertial.mass == 3.0 and inertial.ixx == pytest.approx(0.12)


def test_a_plain_body_mass_may_be_a_parameter_too(tmp_path):
    component = edited(
        lambda c: c["model"]["bodies"][0].update(
            inertial=None, mass=op("mul", P("mass"), 0.5)
        )
    )
    component["model"]["bodies"][0].pop("inertial")
    assert build(project(tmp_path, component)).bodies["x/b"].mass == pytest.approx(1.0)


@pytest.mark.parametrize(
    "field,value,words",
    [
        ("mass", P("radius"), "is a length but this position takes a mass"),
        ("ixx", P("mass"), "is a mass but this position takes a moment of inertia"),
        (
            "ixx",
            P("density"),
            "is a density but this position takes a moment of inertia",
        ),
        ("izz", op("mul", P("mass"), P("radius")), "takes a moment of inertia"),
        ("mass", op("div", P("mass"), P("radius")), "takes a mass"),
    ],
)
def test_a_wrong_dimension_is_kf216_at_the_position(tmp_path, field, value, words):
    component = edited(
        lambda c: c["model"]["bodies"][0]["inertial"].update({field: value})
    )
    ((code, ptr, message, _),) = failures(project(tmp_path, component))
    assert code == "KF216" and words in message
    assert ptr == f"parts/part.component.json#/model/bodies/0/inertial/{field}"


def test_a_tensor_the_bound_values_make_impossible_is_located(tmp_path):
    # ixx + iyy < izz breaks the triangle inequality
    component = edited(
        lambda c: c["model"]["bodies"][0]["inertial"].update(
            izz=op("mul", 10, op("mul", P("mass"), op("mul", P("radius"), P("radius"))))
        )
    )
    found = failures(project(tmp_path, component))
    assert found and found[0][0] == "KF103"
    assert found[0][1].startswith("parts/part.component.json#/model/bodies/0/inertial")


def test_a_non_positive_mass_is_a_located_error_not_a_crash(tmp_path, capsys):
    component = edited(
        lambda c: c["model"]["bodies"][0]["inertial"].update(
            mass=op("sub", P("mass"), 2.0)
        )
    )
    path = project(tmp_path, component)
    ((code, ptr, _, related),) = failures(path)[:1]
    assert code == "KF103" and ptr.endswith("/inertial/mass")
    assert "parts/part.component.json#/parameters/mass/default" in related
    assert main(["validate", str(path)]) == 1


def test_overflowing_mass_arithmetic_is_kf217(tmp_path, capsys):
    component = edited(
        lambda c: c["model"]["bodies"][0]["inertial"].update(
            mass=op("mul", op("mul", P("mass"), 1e200), 1e200)
        )
    )
    path = project(tmp_path, component)
    assert failures(path)[0][0] == "KF217"
    assert main(["validate", str(path)]) == 1


@pytest.mark.parametrize(
    "declaration,expected",
    [
        ({"type": "mass", "unit": "g", "default": 1.0}, "needs unit 'kg'"),
        ({"type": "density", "unit": "kg/m3", "default": 1.0}, "needs unit 'kg/m^3'"),
        ({"type": "mass", "unit": "kg", "default": True}, "default"),
        ({"type": "mass", "unit": "kg", "default": 1.0, "minimum": 2.0}, "default"),
    ],
)
def test_mass_and_density_declarations_are_checked_like_the_others(
    tmp_path, declaration, expected
):
    component = edited(lambda c: c["parameters"].update(mass=declaration))
    found = failures(project(tmp_path, component))
    assert found and all(code in ("KF216", "KF214") for code, *_ in found)
    assert any(expected in message for _, _, message, _ in found)


def test_overrides_are_typed_and_bounded(tmp_path):
    ((code, ptr, _, _),) = failures(project(tmp_path, BASE, {"mass": "heavy"}))
    assert (code, ptr) == ("KF213", "/instances/0/parameters/mass")
    ((code, ptr, _, _),) = failures(
        project(tmp_path / "b", BASE, {"mass": 0.1})
        if (tmp_path / "b").mkdir() is None
        else None
    )
    assert (code, ptr) == ("KF214", "/instances/0/parameters/mass")


def test_every_component_schema_case_for_the_new_types_agrees():
    from importlib.resources import files

    from jsonschema import Draft7Validator

    schema = json.loads(
        files("kinforge.schema").joinpath("component-v1.json").read_text()
    )
    validator = Draft7Validator(schema)
    assert validator.is_valid(BASE)
    wrong = json.loads(json.dumps(BASE))
    wrong["parameters"]["mass"]["unit"] = "g"
    assert not validator.is_valid(wrong)


# --- derived (`from`) against the hand-written expressions --------------------------------


def written_out(component):
    """The conveyor with every `from` replaced by the explicit expression formulas."""
    import copy

    out = copy.deepcopy(component)
    frame = out["model"]["bodies"][0]
    mass = frame["inertial"]["mass"]
    length, width, height = P("length"), P("width"), P("height")

    def sq(x):
        return op("mul", x, x)

    def box(a, b):
        return op("mul", op("div", mass, 12), op("add", sq(a), sq(b)))

    frame["inertial"] = {
        "mass": mass,
        "ixx": box(width, height),
        "iyy": box(length, height),
        "izz": box(length, width),
    }
    roller = out["repeats"][0]["bodies"][0]
    m = roller["inertial"]["mass"]
    long = op("sub", width, 0.04)
    side = op(
        "mul",
        op("div", m, 12),
        op("add", op("mul", 3, sq(P("roller_radius"))), sq(long)),
    )
    roller["inertial"] = {
        "mass": m,
        "pose": {"xyz": [0, 0, op("mul", 0.5, long)]},
        "ixx": side,
        "iyy": side,
        "izz": op("mul", op("div", m, 2), sq(P("roller_radius"))),
    }
    return out


def test_the_conveyor_derives_its_inertia_from_the_geometry(tmp_path):
    model = build(cell(tmp_path))
    for key in ("infeed/frame", "infeed/roller_0003", "outfeed/roller_0000"):
        assert model.bodies[key].inertial.source == "computed:collision"


@pytest.mark.parametrize(
    "infeed",
    [
        {},
        {"roller_radius": 0.07, "width": 0.9, "roller_count": 5},
        {
            "length": 9.0,
            "height": 0.5,
            "frame_density": 1200.0,
            "roller_density": 900.0,
        },
    ],
)
def test_derived_inertia_equals_the_written_out_expressions(tmp_path, infeed):
    derived_dir, written_dir = tmp_path / "derived", tmp_path / "written"
    derived_dir.mkdir()
    written_dir.mkdir()
    derived = build(cell(derived_dir, infeed))
    path = cell(written_dir, infeed)
    part = path.parent / "parts" / "parametric_conveyor.component.json"
    part.write_text(json.dumps(written_out(json.loads(part.read_text()))))
    written = build(path)
    assert set(derived.bodies) == set(written.bodies)
    for key, body in derived.bodies.items():
        a, b = body.inertial, written.bodies[key].inertial
        assert b.source == "authored" and a.source == "computed:collision"
        assert a.mass == pytest.approx(b.mass, rel=1e-12)
        for field in ("ixx", "iyy", "izz", "ixy", "ixz", "iyz"):
            assert getattr(a, field) == pytest.approx(
                getattr(b, field), rel=1e-12, abs=1e-12
            )
        assert (a.com.xyz if a.com else (0, 0, 0)) == pytest.approx(
            b.com.xyz if b.com else (0, 0, 0), abs=1e-12
        )


def test_a_derived_mass_still_follows_the_parameters_and_is_validated(tmp_path):
    component = json.loads(
        (ROOT / "examples/parts/parametric_conveyor.component.json").read_text()
    )
    component["repeats"][0]["bodies"][0]["inertial"]["mass"] = op(
        "sub", P("roller_radius"), 1
    )
    # a length is not a mass: the dimension check names the position
    (tmp_path / "parts").mkdir()
    (tmp_path / "parts/parametric_conveyor.component.json").write_text(
        json.dumps(component)
    )
    data = json.loads(CELL.read_text())
    path = tmp_path / "cell.json"
    path.write_text(json.dumps(data))
    found = failures_of(path)
    assert found[0][0] == "KF216" and "takes a mass" in found[0][2]


def failures_of(path):
    with pytest.raises(KinforgeError) as caught:
        build(path)
    return [(d.code, d.pointer, d.message) for d in caught.value.diagnostics]
