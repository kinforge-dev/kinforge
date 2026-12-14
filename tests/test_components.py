"""Local components with typed parameters: load, bind, lower, compile."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from kinforge import api
from kinforge.cli import main
from kinforge.compiler.components import bind_parameters
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.errors import CompileError, KinforgeError, SchemaValidationError
from kinforge.exporters.sdf import render_sdf
from kinforge.migrate import migrate
from kinforge.parser.loader import load_document, parse_object
from kinforge.review.diff import compare
from kinforge.review.impact import analyze

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "conveyor_component.json"
FILE = "parts/belt.component.json"

COMPONENT = {
    "format": "kinforge.component/1",
    "name": "belt",
    "version": "1",
    "parameters": {
        "length": {
            "type": "length",
            "unit": "m",
            "default": 2.0,
            "minimum": 0.5,
            "maximum": 10.0,
        },
        "count": {"type": "integer", "minimum": 1, "maximum": 64},
        "tilt": {
            "type": "angle",
            "unit": "rad",
            "default": 0.0,
            "minimum": -1.0,
            "maximum": 1.0,
        },
        "guards": {"type": "boolean", "default": True},
    },
    "model": {
        "bodies": [
            {
                "name": "frame",
                "mass": 5.0,
                "collision": {
                    "type": "box",
                    "size": [{"param": "length"}, 0.4, 0.1],
                },
            },
            {"name": "arm", "mass": 1.0},
        ],
        "joints": [
            {
                "name": "swing",
                "type": "revolute",
                "parent": "frame",
                "child": "arm",
                "origin": {
                    "xyz": [{"param": "length", "scale": 0.5, "offset": 0.1}, 0, 0],
                    "rpy": [0, {"param": "tilt"}, 0],
                },
                "axis": [0, 0, 1],
                "limits": {"lower": -1.0, "upper": 1.0},
            }
        ],
        "frames": [
            {
                "name": "out",
                "attached_to": "frame",
                "pose": {"xyz": [{"param": "length", "scale": 0.5}, 0, 0]},
            }
        ],
    },
    "assembly": {"root": "frame"},
    "ports": {"out": "out"},
}


def document(*placements, components=None):
    return {
        "version": "1.1",
        "components": (
            components
            if components is not None
            else [{"name": "belt", "version": "1", "path": FILE}]
        ),
        "model": {"bodies": []},
        "instances": list(placements) or [{"name": "a", "component": "belt@1"}],
    }


def project(tmp_path, doc=None, component=None, name="cell.json"):
    (tmp_path / "parts").mkdir(exist_ok=True)
    (tmp_path / FILE).write_text(json.dumps(component or COMPONENT))
    path = tmp_path / name
    path.write_text(
        json.dumps(
            doc
            or document(
                {"name": "a", "component": "belt@1", "parameters": {"count": 4}}
            )
        )
    )
    return path


def issues(path):
    """Diagnostics of the error raised while loading and compiling."""
    with pytest.raises(KinforgeError) as caught:
        api.compile(api.load(path))
    return [(d.code, d.pointer) for d in caught.value.diagnostics]


def edited(base, edit):
    out = deepcopy(base)
    edit(out)
    return out


# --- binding: the acceptance rows ------------------------------------------------


def test_length_override_is_the_effective_binding_with_its_source(tmp_path):
    path = project(
        tmp_path,
        document(
            {
                "name": "a",
                "component": "belt@1",
                "parameters": {"length": 5.0, "count": 4},
            }
        ),
    )
    bound = bind_parameters(load_document(path))["a"]
    length = bound.bindings["length"]
    assert (length.value, length.source) == (5.0, "override")
    assert length.pointer == "/instances/0/parameters/length"
    assert length.declared == f"{FILE}#/parameters/length"
    assert bound.bindings["tilt"].source == "default"
    assert bound.bindings["tilt"].pointer == f"{FILE}#/parameters/tilt/default"
    model = api.compile(load_document(path))
    assert model.bodies["a/frame"].collision.size == (5.0, 0.4, 0.1)
    assert model.instances["a"].component == "belt@1"
    assert dict(model.instances["a"].parameters) == {
        "length": 5.0, "count": 4, "tilt": 0.0, "guards": True,
    }  # fmt: skip


def test_fractional_integer_is_rejected_at_the_override(tmp_path):
    path = project(
        tmp_path,
        document({"name": "a", "component": "belt@1", "parameters": {"count": 2.5}}),
    )
    with pytest.raises(CompileError) as caught:
        api.compile(api.load(path))
    (issue,) = caught.value.diagnostics
    assert (issue.code, issue.pointer) == ("KF213", "/instances/0/parameters/count")
    assert "expects an integer" in issue.message
    assert issue.related == (f"{FILE}#/parameters/count/type",)


def test_missing_required_parameter_and_defaults(tmp_path):
    path = project(tmp_path, document({"name": "a", "component": "belt@1"}))
    with pytest.raises(CompileError) as caught:
        api.compile(api.load(path))
    (issue,) = caught.value.diagnostics
    assert (issue.code, issue.pointer) == ("KF215", "/instances/0")
    assert issue.related == (f"{FILE}#/parameters/count",)
    path = project(
        tmp_path,
        document({"name": "a", "component": "belt@1", "parameters": {"count": 1}}),
    )
    model = api.compile(api.load(path))  # length falls back to its default of 2.0
    assert model.bodies["a/frame"].collision.size[0] == 2.0


@pytest.mark.parametrize(
    "name,value,code",
    [
        ("count", True, "KF213"),
        ("count", 4.0, "KF213"),
        ("count", "4", "KF213"),
        ("length", True, "KF213"),
        ("length", "5", "KF213"),
        ("length", None, "KF213"),
        ("guards", 1, "KF213"),
        ("guards", "true", "KF213"),
        ("tilt", False, "KF213"),
        ("length", 11.0, "KF214"),
        ("length", 0.1, "KF214"),
        ("count", 0, "KF214"),
        ("count", 65, "KF214"),
        ("tilt", 2.0, "KF214"),
    ],
)
def test_wrong_types_and_ranges_are_rejected(tmp_path, name, value, code):
    parameters = {"count": 4, name: value}
    path = project(
        tmp_path,
        document({"name": "a", "component": "belt@1", "parameters": parameters}),
    )
    with pytest.raises(CompileError) as caught:
        api.compile(api.load(path))
    (issue,) = caught.value.diagnostics
    assert (issue.code, issue.pointer) == (code, f"/instances/0/parameters/{name}")


def test_integer_literal_is_accepted_for_a_length_and_bounds_are_inclusive(tmp_path):
    for value in (5, 0.5, 10.0):
        path = project(
            tmp_path,
            document(
                {
                    "name": "a",
                    "component": "belt@1",
                    "parameters": {"count": 1, "length": value},
                }
            ),
        )
        model = api.compile(api.load(path))
        assert model.bodies["a/frame"].collision.size[0] == float(value)


def test_unknown_parameters_are_rejected_with_the_declared_names(tmp_path):
    path = project(
        tmp_path,
        document(
            {"name": "a", "component": "belt@1", "parameters": {"count": 1, "speed": 3}}
        ),
    )
    with pytest.raises(CompileError) as caught:
        api.compile(api.load(path))
    (issue,) = caught.value.diagnostics
    assert (issue.code, issue.pointer) == ("KF212", "/instances/0/parameters/speed")
    assert "count, guards, length, tilt" in issue.remedy


def test_all_binding_errors_are_reported_together(tmp_path):
    path = project(
        tmp_path,
        document(
            {
                "name": "a",
                "component": "belt@1",
                "parameters": {"length": 99, "bogus": 1, "tilt": True},
            }
        ),
    )
    codes = sorted(c for c, _ in issues(path))
    assert codes == ["KF212", "KF213", "KF214", "KF215"]


# --- substitution and scoping ---------------------------------------------------------


def test_scale_and_offset_and_independent_placements(tmp_path):
    path = project(
        tmp_path,
        document(
            {
                "name": "a",
                "component": "belt@1",
                "parameters": {"count": 1, "length": 4.0},
            },
            {
                "name": "b",
                "component": "belt@1",
                "pose": {"xyz": [0, 3, 0]},
                "parameters": {"count": 2, "length": 6.0, "tilt": 0.5},
            },
        ),
    )
    model = api.compile(load_document(path))
    assert model.bodies["a/frame"].collision.size[0] == 4.0
    assert model.bodies["b/frame"].collision.size[0] == 6.0
    assert model.joints["a/swing"].origin.xyz == (2.1, 0, 0)  # 4.0 * 0.5 + 0.1
    assert model.joints["b/swing"].origin.xyz == (3.1, 0, 0)
    assert model.joints["b/swing"].origin.rpy == (0, 0.5, 0)
    world = forward_kinematics(model, mode="zero").world
    assert world["b/out"].translation == pytest.approx((3.0, 3.0, 0.0))
    assert world["a/out"].translation == pytest.approx((2.0, 0.0, 0.0))
    assert model.instances["b"].members.bodies == {"frame": "b/frame", "arm": "b/arm"}
    assert model.instances["a"].sources["bodies/a/frame"] == f"{FILE}#/model/bodies/0"
    assert model.instances["a"].sources["instance"] == "/instances/0"


def test_namespace_collisions_between_placements_are_reported(tmp_path):
    path = project(
        tmp_path,
        document(
            {
                "name": "a",
                "namespace": "x",
                "component": "belt@1",
                "parameters": {"count": 1},
            },
            {
                "name": "b",
                "namespace": "x",
                "component": "belt@1",
                "parameters": {"count": 1},
            },
        ),
    )
    codes = [c for c, _ in issues(path)]
    assert codes == ["KF303"]


def test_assembly_and_component_placements_mix(tmp_path):
    doc = document(
        {"name": "a", "component": "belt@1", "parameters": {"count": 1}},
        {"name": "plain", "assembly": "arm"},
    )
    doc["model"] = {"bodies": [{"name": "base", "mass": 2.0}]}
    doc["assemblies"] = [{"name": "arm", "root": "base", "bodies": ["base"]}]
    model = api.compile(load_document(project(tmp_path, doc)))
    assert sorted(model.bodies) == ["a/arm", "a/frame", "plain/base"]
    assert [model.instances[n].assembly for n in ("a", "plain")] == [None, "arm"]


def test_inertial_in_a_component_lowers_onto_every_placement(tmp_path):
    component = edited(
        COMPONENT,
        lambda c: c["model"]["bodies"][1].update(
            mass=None,
            inertial={"mass": 1.0, "ixx": 0.1, "iyy": 0.1, "izz": 0.1},
        ),
    )
    component["model"]["bodies"][1].pop("mass")
    path = project(tmp_path, component=component)
    model = api.compile(load_document(path))
    assert model.bodies["a/arm"].inertial.mass == 1.0


def test_initial_joints_are_checked_against_the_bound_component(tmp_path):
    def build(joints):
        return project(
            tmp_path,
            document(
                {
                    "name": "a",
                    "component": "belt@1",
                    "parameters": {"count": 1},
                    "initial_joints": joints,
                }
            ),
        )

    assert api.compile(load_document(build({"swing": 0.5}))).instances[
        "a"
    ].initial_joints == {"swing": 0.5}
    with pytest.raises(CompileError) as caught:
        api.compile(load_document(build({"nope": 0.5})))
    assert [(d.code, d.pointer) for d in caught.value.diagnostics] == [
        ("KF203", "/instances/0/initial_joints/nope")
    ]
    with pytest.raises(CompileError) as caught:
        api.compile(load_document(build({"swing": 3.0})))
    assert [(d.code, d.pointer) for d in caught.value.diagnostics] == [
        ("KF103", "/instances/0/initial_joints/swing")
    ]


def test_a_bad_substituted_value_points_into_the_component_with_the_binding(tmp_path):
    component = edited(
        COMPONENT,
        lambda c: c["model"]["bodies"][0]["collision"].update(
            type="sphere", radius={"param": "length", "scale": -1.0}
        ),
    )
    component["model"]["bodies"][0]["collision"].pop("size")
    path = project(tmp_path, component=component)
    with pytest.raises(CompileError) as caught:
        api.compile(load_document(path))
    (issue,) = caught.value.diagnostics
    assert issue.pointer == f"{FILE}#/model/bodies/0/collision/radius"
    assert issue.related == (f"{FILE}#/parameters/length/default",)


# --- declarations and references in the component file ----------------------------------


def load_error(tmp_path, component=None, doc=None):
    path = project(tmp_path, doc, component)
    with pytest.raises(SchemaValidationError) as caught:
        load_document(path)
    return [(d.code, d.pointer) for d in caught.value.diagnostics]


@pytest.mark.parametrize(
    "edit,expected",
    [
        (
            lambda c: c["parameters"]["length"].update(default=20.0),
            ("KF214", "parameters/length/default"),
        ),
        (
            lambda c: c["parameters"]["length"].pop("unit"),
            ("KF216", "parameters/length/unit"),
        ),
        (
            lambda c: c["parameters"]["length"].update(unit="mm"),
            ("KF216", "parameters/length/unit"),
        ),
        (
            lambda c: c["parameters"]["count"].update(unit="m"),
            ("KF216", "parameters/count/unit"),
        ),
        (
            lambda c: c["parameters"]["count"].update(default=2.0),
            ("KF216", "parameters/count/default"),
        ),
        (
            lambda c: c["parameters"]["guards"].update(minimum=0),
            ("KF216", "parameters/guards/minimum"),
        ),
        (
            lambda c: c["parameters"]["length"].update(minimum=11.0),
            ("KF216", "parameters/length/minimum"),
        ),
        (
            lambda c: c["parameters"].update({"1bad": {"type": "boolean"}}),
            ("KF216", "parameters/1bad"),
        ),
        (
            lambda c: c["model"]["bodies"][1].update(mass={"param": "nope"}),
            ("KF216", "model/bodies/1/mass"),
        ),
        (
            lambda c: c["model"]["bodies"][1].update(mass={"param": "length"}),
            ("KF216", "model/bodies/1/mass"),
        ),
        (
            lambda c: c["model"]["joints"][0]["origin"].update(
                rpy=[{"param": "length"}, 0, 0]
            ),
            ("KF216", "model/joints/0/origin/rpy/0"),
        ),
        (
            lambda c: c["model"]["bodies"][0]["collision"].update(
                size=[{"param": "tilt"}, 1, 1]
            ),
            ("KF216", "model/bodies/0/collision/size/0"),
        ),
        (
            lambda c: c["model"]["bodies"][0]["collision"].update(
                size=[{"param": "guards"}, 1, 1]
            ),
            ("KF216", "model/bodies/0/collision/size/0"),
        ),
        (
            lambda c: c["model"]["bodies"][0]["collision"].update(
                size=[{"param": "count"}, 1, 1]
            ),
            ("KF216", "model/bodies/0/collision/size/0"),
        ),
        (
            lambda c: c["model"]["bodies"][0]["collision"].update(
                size=[{"param": "length", "scale": "2"}, 1, 1]
            ),
            ("KF216", "model/bodies/0/collision/size/0"),
        ),
        (
            lambda c: c["model"]["bodies"][0]["collision"].update(
                size=[{"param": "length", "power": 2}, 1, 1]
            ),
            ("KF216", "model/bodies/0/collision/size/0"),
        ),
        (lambda c: c["ports"].update(bad="nowhere"), ("KF201", "ports/bad")),
    ],
)
def test_component_declaration_and_reference_errors(tmp_path, edit, expected):
    found = load_error(tmp_path, edited(COMPONENT, edit))
    pointers = {(code, ptr.split("#/", 1)[1]) for code, ptr in found}
    assert expected in pointers
    assert all(ptr.startswith(f"{FILE}#/") for _, ptr in found)


def test_revolute_and_prismatic_limit_positions_have_a_kind(tmp_path):
    def limits(joint_type, param):
        def edit(c):
            joint = c["model"]["joints"][0]
            joint["type"] = joint_type
            joint["limits"] = {"lower": {"param": param}, "upper": 1.0}

        return edited(COMPONENT, edit)

    assert (
        api.compile(
            load_document(
                project(
                    tmp_path,
                    component=limits("revolute", "tilt"),
                    doc=document(
                        {
                            "name": "a",
                            "component": "belt@1",
                            "parameters": {"count": 1, "tilt": -0.5},
                        }
                    ),
                )
            )
        )
        .joints["a/swing"]
        .limits.lower
        == -0.5
    )
    assert (
        api.compile(
            load_document(
                project(
                    tmp_path,
                    component=limits("prismatic", "length"),
                    doc=document(
                        {
                            "name": "a",
                            "component": "belt@1",
                            "parameters": {"count": 1, "length": 0.5},
                        }
                    ),
                )
            )
        )
        .joints["a/swing"]
        .limits.lower
        == 0.5
    )
    assert ("KF216", "model/joints/0/limits/lower") in {
        (c, p.split("#/", 1)[1])
        for c, p in load_error(tmp_path, limits("revolute", "length"))
    }


def test_component_file_shape_errors_keep_their_codes_with_the_file_prefix(tmp_path):
    assert ("KF103", f"{FILE}#/format") in load_error(
        tmp_path, edited(COMPONENT, lambda c: c.update(format="kinforge.component/2"))
    )
    assert ("KF103", f"{FILE}#/extra") in load_error(
        tmp_path, edited(COMPONENT, lambda c: c.update(extra=1))
    )
    assert ("KF103", f"{FILE}#/version") in load_error(
        tmp_path, edited(COMPONENT, lambda c: c.update(version="v1"))
    )
    path = project(tmp_path)
    (tmp_path / FILE).write_text("{ not json")
    with pytest.raises(SchemaValidationError) as caught:
        load_document(path)
    assert [d.code for d in caught.value.diagnostics] == ["KF101"]
    assert caught.value.diagnostics[0].pointer.startswith(f"{FILE}#")


# --- document references -------------------------------------------------------------------


@pytest.mark.parametrize(
    "placement,expected",
    [
        ({"name": "a"}, ("KF209", "/instances/0")),
        (
            {"name": "a", "assembly": "x", "component": "belt@1"},
            ("KF209", "/instances/0"),
        ),
        (
            {"name": "a", "assembly": "x", "parameters": {"length": 1}},
            ("KF209", "/instances/0/parameters"),
        ),
        ({"name": "a", "component": "belt@2"}, ("KF209", "/instances/0/component")),
        ({"name": "a", "component": "belt"}, ("KF209", "/instances/0/component")),
        ({"name": "a", "component": "other@1"}, ("KF209", "/instances/0/component")),
    ],
)
def test_placement_reference_errors(tmp_path, placement, expected):
    doc = document(placement)
    doc["assemblies"] = [{"name": "x", "root": "r", "bodies": ["r"]}]
    doc["model"] = {"bodies": [{"name": "r"}]}
    path = project(tmp_path, doc)
    with pytest.raises(SchemaValidationError) as caught:
        load_document(path)
    assert expected in [(d.code, d.pointer) for d in caught.value.diagnostics]


def test_duplicate_declaration_and_pins(tmp_path):
    ref = {"name": "belt", "version": "1", "path": FILE}
    found = load_error(tmp_path, doc=document(components=[ref, dict(ref)]))
    assert ("KF209", "/components/1") in found


@pytest.mark.parametrize(
    "path,code",
    [
        ("/etc/passwd", "KF211"),
        ("C:/x.json", "KF211"),
        ("..\\x.json", "KF211"),
        ("../outside.component.json", "KF211"),
        ("parts/../../outside.component.json", "KF211"),
        ("file:///x.json", "KF211"),
        ("parts/missing.component.json", "KF210"),
        ("parts", "KF210"),
    ],
)
def test_component_paths_are_confined_to_the_document_directory(tmp_path, path, code):
    ref = {"name": "belt", "version": "1", "path": path}
    found = load_error(tmp_path, doc=document(components=[ref]))
    assert found == [(code, "/components/0/path")]


def test_a_symlink_that_escapes_is_rejected(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "belt.component.json").write_text(json.dumps(COMPONENT))
    inside = tmp_path / "project"
    inside.mkdir()
    (inside / "parts").symlink_to(outside)
    path = inside / "cell.json"
    path.write_text(
        json.dumps(
            document({"name": "a", "component": "belt@1", "parameters": {"count": 1}})
        )
    )
    with pytest.raises(SchemaValidationError) as caught:
        load_document(path)
    assert [(d.code, d.pointer) for d in caught.value.diagnostics] == [
        ("KF211", "/components/0/path")
    ]


def test_name_and_version_must_match_the_pin(tmp_path):
    for field, value in (("name", "other"), ("version", "2")):
        component = edited(COMPONENT, lambda c, f=field, v=value: c.update({f: v}))
        found = load_error(tmp_path, component)
        assert found == [("KF211", "/components/0")]


def test_documents_without_components_need_no_directory_and_components_do():
    plain = {"version": "1.1", "model": {"bodies": [{"name": "b"}]}}
    assert parse_object(plain).loaded_components == {}
    with pytest.raises(SchemaValidationError) as caught:
        parse_object(document({"name": "a", "component": "belt@1"}))
    assert [(d.code, d.pointer) for d in caught.value.diagnostics] == [
        ("KF210", "/components")
    ]


@pytest.mark.parametrize("version", ["0.1", "1.0"])
def test_older_versions_reject_components(tmp_path, version):
    base = {"version": version, "model": {"bodies": [{"name": "b"}]}}
    for extra, pointer in (
        ({"components": []}, "/components"),
        (
            {
                "assemblies": [{"name": "x", "root": "b", "bodies": ["b"]}],
                "instances": [{"name": "i", "assembly": "x", "component": "belt@1"}],
            },
            "/instances/0/component",
        ),
        (
            {
                "assemblies": [{"name": "x", "root": "b", "bodies": ["b"]}],
                "instances": [{"name": "i", "assembly": "x", "parameters": {}}],
            },
            "/instances/0/parameters",
        ),
    ):
        with pytest.raises(SchemaValidationError) as caught:
            parse_object({**base, **extra})
        assert {d.code for d in caught.value.diagnostics} == {"KF103"}
        assert pointer in [d.pointer for d in caught.value.diagnostics]


# --- the shipped example and the other entry points ------------------------------------------


def test_the_shipped_example_builds_deterministically():
    model = api.compile(api.load(EXAMPLE))
    assert sorted(model.instances) == ["belt_a", "belt_b"]
    world = forward_kinematics(model, mode="zero").world
    assert world["belt_a/out_port"].translation == pytest.approx((2.5, 0.0, 0.05))
    assert world["belt_b/out_port"].translation == pytest.approx((1.0, 1.0, 0.05))
    assert model.instances["belt_a"].static is True
    assert render_sdf(model) == render_sdf(api.compile(api.load(EXAMPLE)))


def test_cli_validate_build_and_migrate_accept_components(tmp_path, capsys):
    assert main(["validate", str(EXAMPLE)]) == 0
    out = tmp_path / "cell.sdf"
    assert main(["build", str(EXAMPLE), "--out", str(out)]) == 0
    assert out.exists()
    raw = json.loads(EXAMPLE.read_text())
    with pytest.raises(KinforgeError) as same:  # already 1.1: refused after it compiles
        migrate(raw, "1.1", base_dir=EXAMPLE.parent)
    assert [d.code for d in same.value.diagnostics] == ["KF116"]
    with pytest.raises(SchemaValidationError):
        migrate(raw, "1.1")  # a bare dict has no directory to read components from


def test_a_parameter_edit_shows_in_diff_with_a_cause_in_impact(tmp_path):
    (tmp_path / "base").mkdir()
    (tmp_path / "head").mkdir()
    base = project(
        tmp_path / "base",
        document(
            {
                "name": "a",
                "component": "belt@1",
                "parameters": {"count": 1, "length": 2.0},
            }
        ),
    )
    head = project(
        tmp_path / "head",
        document(
            {
                "name": "a",
                "component": "belt@1",
                "parameters": {"count": 1, "length": 3.0},
            }
        ),
    )
    diff = compare(base, head)
    (change,) = diff.changes
    assert (change.kind, change.identity, change.field) == (
        "instance",
        "a",
        "parameters/length",
    )
    assert (change.before, change.after, change.unit) == (2.0, 3.0, "m")
    result = analyze(diff)
    assert result.impacts and all(i.causes for i in result.impacts)
    assert {i.entity for i in result.impacts} >= {"a/out", "a/arm"}


def test_a_component_file_edit_without_a_version_bump_is_a_cause(tmp_path):
    (tmp_path / "base").mkdir()
    (tmp_path / "head").mkdir()
    doc = document(
        {"name": "a", "component": "belt@1", "parameters": {"count": 1}},
        {
            "name": "b",
            "component": "belt@1",
            "parameters": {"count": 1},
            "pose": {"xyz": [0, 5, 0]},
        },
    )
    base = project(tmp_path / "base", doc)
    longer = edited(COMPONENT, lambda c: c["parameters"]["length"].update(default=4.0))
    head = project(tmp_path / "head", doc, longer)
    diff = compare(base, head)
    (change,) = diff.changes
    assert (change.kind, change.identity, change.field) == (
        "component",
        "belt@1",
        "sha256",
    )
    result = analyze(diff)
    assert {i.entity for i in result.impacts} >= {"a/out", "b/out"}
    assert all(i.causes == ("component/belt@1/sha256",) for i in result.impacts)


@pytest.mark.parametrize(
    "edit,expected",
    [
        (
            lambda c: c["model"]["joints"][0].update(parent="nowhere"),
            ("KF201", "model/joints/0/parent"),
        ),
        (
            lambda c: c["model"]["frames"][0].update(attached_to="nowhere"),
            ("KF201", "model/frames/0/attached_to"),
        ),
        (
            lambda c: c["model"]["bodies"].append({"name": "frame"}),
            ("KF205", "model/bodies/2/name"),
        ),
        (
            lambda c: c["model"]["bodies"][1].update(name="a/b"),
            ("KF204", "model/bodies/1/name"),
        ),
        (lambda c: c["assembly"].update(root="arm"), ("KF305", "assembly/root")),
        (lambda c: c["assembly"].update(root="ghost"), ("KF305", "assembly/root")),
        (
            lambda c: c["assembly"].update(bodies=["frame", "arm"], joints=[]),
            ("KF306", "assembly/root"),
        ),
        (
            lambda c: c["assembly"].update(bodies=["frame", "ghost"]),
            ("KF304", "assembly/bodies/1"),
        ),
    ],
)
def test_lowered_models_get_the_ordinary_model_checks(tmp_path, edit, expected):
    path = project(
        tmp_path,
        document({"name": "a", "component": "belt@1", "parameters": {"count": 1}}),
        edited(COMPONENT, edit),
    )
    with pytest.raises(CompileError) as caught:
        api.compile(api.load(path))
    found = {
        (d.code, d.pointer.split("#/", 1)[1] if "#/" in d.pointer else d.pointer)
        for d in caught.value.diagnostics
    }
    code, where = expected
    assert any(c == code and (where is None or p == where) for c, p in found), found
    assert all(d.pointer.startswith(f"{FILE}#/") for d in caught.value.diagnostics)


# --- review follow-ups: unresolvable paths, unknown types, str directories ----------------


@pytest.mark.parametrize(
    "path",
    ["parts/a\x00b.json", "a/" * 3000 + "x.json"],
    ids=["nul-byte", "too-long"],
)
def test_unresolvable_component_paths_are_diagnostics_not_tracebacks(tmp_path, path):
    ref = {"name": "belt", "version": "1", "path": path}
    ((code, where),) = load_error(tmp_path, doc=document(components=[ref]))
    # Whether the path fails to resolve (KF211) or to read (KF210) depends on the system.
    assert (code in ("KF210", "KF211"), where) == (True, "/components/0/path")


def test_unknown_parameter_type_is_kf216(tmp_path):
    component = edited(
        COMPONENT, lambda c: c["parameters"]["length"].update(type="distance")
    )
    assert ("KF216", f"{FILE}#/parameters/length/type") in load_error(
        tmp_path, component
    )


def test_base_dir_accepts_a_string_or_a_path(tmp_path):
    path = project(tmp_path)
    raw = json.loads(path.read_text())
    for directory in (str(tmp_path), tmp_path):
        assert parse_object(raw, base_dir=directory).loaded_components
        with pytest.raises(KinforgeError) as same:
            migrate(raw, "1.1", base_dir=directory)
        assert [d.code for d in same.value.diagnostics] == ["KF116"]


def test_a_placement_with_neither_assembly_nor_component_reports_only_kf209(tmp_path):
    doc = document({"name": "a", "initial_joints": {"swing": 0.1}})
    found = load_error(tmp_path, doc=doc)
    assert found == [("KF209", "/instances/0")]
