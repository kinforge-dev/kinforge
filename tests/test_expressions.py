"""The closed expression layer and component constraints (#52)."""

import json
import math
from copy import deepcopy

import pytest

from kinforge import api
from kinforge.cli import main
from kinforge.errors import KinforgeError
from kinforge.parser import expressions as ex
from kinforge.parser.components import ParameterDef

PARAMS = {
    "density": ParameterDef(type="density", unit="kg/m^3", default=2000.0),
    "mass": ParameterDef(type="mass", unit="kg", default=3.0),
    "length": ParameterDef(type="length", unit="m", default=5.0),
    "other": ParameterDef(type="length", unit="m", default=1.0),
    "angle": ParameterDef(type="angle", unit="rad", default=0.5),
    "count": ParameterDef(type="integer", default=4),
    "flag": ParameterDef(type="boolean", default=True),
}


def P(name, **extra):
    return {"param": name, **extra}


def op(name, *args):
    return {"op": name, "args": list(args)}


# --- typing ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "node,kind",
    [
        (3, "literal"),
        (P("length"), "length"),
        (P("count", scale=2), "integer"),
        (op("add", P("length"), 0.1), "length"),  # a literal adopts the kind
        (op("sub", P("length"), P("other")), "length"),
        (op("neg", P("angle")), "angle"),
        (op("mul", 2, P("length")), "length"),
        (op("mul", P("count"), P("length")), "length"),
        (op("mul", P("count"), P("count")), "integer"),
        (op("div", P("length"), P("count")), "length"),
        (op("div", P("length"), P("other")), "scalar"),  # length over length
        (op("div", op("sub", P("length"), 1), op("sub", P("count"), 1)), "length"),
        (op("mul", op("div", P("length"), P("other")), P("angle")), "angle"),
        (op("add", 1, 2), "literal"),
        (
            op(
                "mul",
                P("density"),
                op("mul", P("length"), op("mul", P("other"), P("other"))),
            ),
            "mass",
        ),
        (op("mul", P("mass"), op("mul", P("length"), P("length"))), "inertia"),
        (
            op(
                "div",
                P("mass"),
                op("mul", P("length"), op("mul", P("length"), P("length"))),
            ),
            "density",
        ),
        (op("mul", 3.14159, op("mul", P("length"), P("length"))), "area"),
        (op("div", 1, P("length")), "per_length"),
    ],
)
def test_kinds(node, kind):
    want = {
        "area": ex.Kind(length=2),
        "per_length": ex.Kind(length=-1),
    }.get(
        kind
    ) or ex.KINDS[kind]
    assert ex.result_kind(node, PARAMS) == want


@pytest.mark.parametrize(
    "node,words",
    [
        (op("add", P("length"), P("angle")), "cannot add a length and an angle"),
        (
            op("add", P("length"), op("mul", P("length"), P("length"))),
            "cannot add a length and an area",
        ),
        (op("sub", P("mass"), P("density")), "cannot sub a mass and a density"),
        (op("sub", P("count"), P("length")), "cannot sub an integer and a length"),
        (op("add", P("flag"), 1), "boolean and has no numeric value"),
        (op("pow", 1, 2), "unknown operator 'pow'"),
        (op("neg", 1, 2), "neg takes 1 argument"),
        (op("add", 1), "add takes 2 argument"),
        ({"op": "add", "args": [1, 2], "extra": 1}, "exactly 'op' and 'args'"),
        ({"op": "add"}, "exactly 'op' and 'args'"),
        ({"op": "add", "args": "ab"}, "add takes 2 argument"),
        (op("add", "1", 2), "an operand is a number"),
        (op("add", True, 2), "an operand is a number"),
        (op("add", math.inf, 2), "an operand is a number"),
        (op("add", P("nope"), 2), "undeclared parameter 'nope'"),
        (op("add", P("length", extra=1), 2), "allows param, scale and offset"),
        (op("add", P("length", scale="x"), 2), "scale must be a finite number"),
        (op("add", None, 2), "an operand is a number"),
    ],
)
def test_malformed_and_ill_typed_expressions_are_reported(node, words):
    with pytest.raises(ValueError) as caught:
        ex.result_kind(node, PARAMS)
    assert words in str(caught.value)


def test_a_position_needs_the_right_kind():
    assert ex.problem(op("mul", 2, P("length")), PARAMS, "length") is None
    assert "takes a length, the expression is an angle" in ex.problem(
        P("angle"), PARAMS, "length"
    )
    assert ex.problem(op("add", 1, 2), PARAMS, "angle") is None  # a literal fits
    assert "takes an integer" in ex.problem(
        op("div", P("length"), P("other")), PARAMS, "integer"
    )


def test_depth_and_size_are_capped_without_recursion_trouble():
    deep = 1
    for _ in range(ex.MAX_DEPTH):  # the leaf makes it one level too deep
        deep = op("neg", deep)
    assert "at most 8 levels" in ex.problem(deep, PARAMS, "literal")
    shallow = 1
    for _ in range(ex.MAX_DEPTH - 1):
        shallow = op("neg", shallow)
    assert ex.problem(shallow, PARAMS, "literal") is None
    hostile = 1
    for _ in range(100_000):  # would overflow the interpreter stack if recursed
        hostile = {"op": "neg", "args": [hostile]}
    assert "at most 8 levels" in ex.problem(hostile, PARAMS, "literal")
    wide = op("add", *[1] * 2)
    for _ in range(6):
        wide = op("add", wide, wide)  # 128 leaves but only 8 deep
    assert "at most 64 parts" in ex.problem(wide, PARAMS, "literal")


# --- evaluation ------------------------------------------------------------------


VALUES = {"length": 5.0, "other": 0.4, "angle": 0.5, "count": 13, "flag": True}


def test_the_pitch_formula_of_the_roller_conveyor():
    pitch = op(
        "div",
        op("sub", P("length"), op("mul", 2, 0.1)),
        op("sub", P("count"), 1),
    )
    assert ex.evaluate(pitch, VALUES) == pytest.approx(0.4)
    assert ex.render(pitch) == "(length - (2 * 0.1)) / (count - 1)"


def test_operators_and_references_evaluate():
    assert ex.evaluate(op("neg", P("angle", scale=2, offset=1)), VALUES) == -2.0
    assert ex.evaluate(P("length", scale=0.5, offset=-1), VALUES) == 1.5
    assert ex.evaluate(op("mul", P("count"), P("other")), VALUES) == pytest.approx(5.2)


def test_division_by_zero_and_overflow_are_located_errors_with_the_parameters():
    with pytest.raises(ex.ExprError) as zero:
        ex.evaluate(op("div", 1, op("sub", P("count"), 13)), VALUES)
    assert "division by zero" in zero.value.message and zero.value.params == ("count",)
    with pytest.raises(ex.ExprError) as big:
        ex.evaluate(op("mul", P("length"), 1e308), VALUES)
    assert "not a finite number" in big.value.message
    with pytest.raises(ex.ExprError):
        ex.evaluate(op("add", 1e308, 1e308), VALUES)


def test_a_tree_deeper_than_evaluation_allows_is_an_error_not_a_crash():
    deep = 1
    for _ in range(40):
        deep = {"op": "neg", "args": [deep]}
    with pytest.raises(ex.ExprError):
        ex.evaluate(deep, VALUES)


def test_parameters_in_lists_first_use_order():
    node = op("add", P("other"), op("mul", P("length"), P("other")))
    assert ex.parameters_in(node) == ["other", "length"]


# --- components ------------------------------------------------------------------

BASE = {
    "format": "kinforge.component/1",
    "name": "bar",
    "version": "1",
    "parameters": {
        "length": {"type": "length", "unit": "m", "default": 2.0},
        "count": {"type": "integer", "default": 5, "minimum": 1},
        "tilt": {"type": "angle", "unit": "rad", "default": 0.0},
    },
    "model": {
        "bodies": [
            {
                "name": "b",
                "mass": 1.0,
                "collision": {
                    "type": "box",
                    "size": [op("div", P("length"), P("count")), 0.1, 0.1],
                },
            }
        ],
        "joints": [],
        "frames": [],
    },
    "assembly": {"root": "b"},
}


def project(tmp_path, component=BASE, parameters=None):
    (tmp_path / "parts").mkdir(exist_ok=True)
    (tmp_path / "parts/bar.component.json").write_text(json.dumps(component))
    path = tmp_path / "cell.json"
    instance = {"name": "x", "component": "bar@1"}
    if parameters is not None:
        instance["parameters"] = parameters
    path.write_text(
        json.dumps(
            {
                "version": "1.1",
                "components": [
                    {"name": "bar", "version": "1", "path": "parts/bar.component.json"}
                ],
                "model": {"bodies": []},
                "instances": [instance],
            }
        )
    )
    return path


def failures(path):
    with pytest.raises(KinforgeError) as caught:
        api.compile(api.load(path))
    return [(d.code, d.pointer, d.message, d.related) for d in caught.value.diagnostics]


def edited(edit):
    out = deepcopy(BASE)
    edit(out)
    return out


def test_an_expression_stands_where_a_number_does(tmp_path):
    model = api.compile(
        api.load(project(tmp_path, parameters={"length": 3.0, "count": 4}))
    )
    assert model.bodies["x/b"].collision.size[0] == pytest.approx(0.75)


def test_plain_numbers_and_affine_references_behave_as_before(tmp_path):
    component = edited(
        lambda c: c["model"]["bodies"][0]["collision"].update(
            size=[P("length", scale=0.5, offset=0.25), 0.1, 0.1]
        )
    )
    model = api.compile(api.load(project(tmp_path, component, {"length": 4.0})))
    assert model.bodies["x/b"].collision.size == (2.25, 0.1, 0.1)


@pytest.mark.parametrize(
    "size,words",
    [
        (
            op("mul", P("length"), P("length")),
            "takes a length, the expression is an area",
        ),
        (P("tilt"), "is a angle but this position takes a length"),
        (op("div", P("length"), P("length")), "takes a length"),
        (op("add", P("length"), P("tilt")), "cannot add a length and an angle"),
        (op("pow", 1, 2), "unknown operator"),
    ],
)
def test_ill_typed_expressions_are_kf216_at_the_position(tmp_path, size, words):
    component = edited(
        lambda c: c["model"]["bodies"][0]["collision"].update(size=[size, 0.1, 0.1])
    )
    ((code, ptr, message, related),) = failures(project(tmp_path, component))
    assert code == "KF216" and words in message
    assert ptr == "parts/bar.component.json#/model/bodies/0/collision/size/0"


def test_division_by_zero_is_a_located_kf217_with_the_bound_values(tmp_path):
    component = edited(
        lambda c: c["model"]["bodies"][0]["collision"].update(
            size=[op("div", P("length"), op("sub", P("count"), 5)), 0.1, 0.1]
        )
    )
    ((code, ptr, message, related),) = failures(project(tmp_path, component))
    assert code == "KF217" and "division by zero" in message
    assert "count=5" in message
    assert ptr == "parts/bar.component.json#/model/bodies/0/collision/size/0"
    assert "parts/bar.component.json#/parameters/count/default" in related


def test_an_overflowing_expression_is_kf217_not_an_internal_error(tmp_path, capsys):
    component = edited(
        lambda c: c["model"]["bodies"][0]["collision"].update(
            size=[op("mul", P("length"), 1e308), 0.1, 0.1]
        )
    )
    path = project(tmp_path, component)
    assert failures(path)[0][0] == "KF217"
    assert main(["validate", str(path)]) == 1
    assert "not a finite number" in capsys.readouterr().err


def constrained(*constraints):
    return edited(lambda c: c.update(constraints=list(constraints)))


def test_a_constraint_is_reported_at_the_constraint_with_the_values(tmp_path):
    component = constrained(
        {
            "require": op("ge", P("length"), op("mul", 2, op("div", P("length"), 1))),
            "message": "too short",
        }
    )
    ((code, ptr, message, related),) = failures(project(tmp_path, component))
    assert code == "KF218"
    assert ptr == "parts/bar.component.json#/constraints/0/require"
    assert "length >= 2 * (length / 1)" in message
    assert "2 >= 4 is false" in message and "length=2.0" in message
    assert message.endswith("too short")
    assert related == ("parts/bar.component.json#/parameters/length/default",)


def test_a_passing_constraint_and_a_constraint_on_an_override(tmp_path):
    component = constrained({"require": op("ge", P("count"), 2)})
    assert api.compile(api.load(project(tmp_path, component, {"count": 2})))
    ((code, ptr, message, related),) = failures(
        project(tmp_path / "b", component, {"count": 1})
        if (tmp_path / "b").mkdir() is None
        else None
    )
    assert code == "KF218" and "1 >= 2 is false" in message
    assert related == ("/instances/0/parameters/count",)


@pytest.mark.parametrize(
    "name,a,b,holds",
    [
        ("ge", 3, 3, True),
        ("ge", 2, 3, False),
        ("gt", 3, 3, False),
        ("gt", 4, 3, True),
        ("le", 3, 3, True),
        ("le", 4, 3, False),
        ("lt", 3, 3, False),
        ("lt", 2, 3, True),
    ],
)
def test_every_comparison(tmp_path, name, a, b, holds):
    component = constrained({"require": op(name, a, b)})
    path = project(tmp_path, component)
    if holds:
        assert api.compile(api.load(path))
    else:
        assert failures(path)[0][0] == "KF218"


def test_a_constraint_whose_expression_cannot_evaluate_is_kf217(tmp_path):
    component = constrained(
        {"require": op("ge", op("div", 1, op("sub", P("count"), 5)), 0)}
    )
    ((code, ptr, message, _),) = failures(project(tmp_path, component))
    assert code == "KF217" and ptr.endswith("#/constraints/0/require")
    assert "'x' of bar@1" in message


def test_all_violations_of_a_placement_are_reported_together(tmp_path):
    component = constrained(
        {"require": op("ge", P("count"), 10)}, {"require": op("lt", P("length"), 1)}
    )
    found = failures(project(tmp_path, component))
    assert [(c, p.split("#")[1]) for c, p, _, _ in found] == [
        ("KF218", "/constraints/0/require"),
        ("KF218", "/constraints/1/require"),
    ]


@pytest.mark.parametrize(
    "constraint,words",
    [
        ({"require": {"op": "eq", "args": [1, 1]}}, "a constraint is {'op': one of"),
        ({"require": {"op": "ge", "args": [1]}}, "exactly two"),
        ({"require": {"op": "ge", "args": [1, 2], "x": 1}}, "a constraint is"),
        ({"require": {"op": "ge", "args": [P("length"), P("tilt")]}}, "cannot compare"),
        ({"require": {"op": "ge", "args": [P("nope"), 1]}}, "undeclared"),
        ({"require": {"op": "ge", "args": [op("add", 1, "a"), 1]}}, "an operand is"),
    ],
)
def test_malformed_constraints_are_kf216(tmp_path, constraint, words):
    ((code, ptr, message, _),) = failures(project(tmp_path, constrained(constraint)))
    assert code == "KF216" and words in message
    assert ptr == "parts/bar.component.json#/constraints/0/require"


def test_unknown_keys_in_a_constraint_are_rejected(tmp_path):
    found = failures(
        project(tmp_path, constrained({"require": op("ge", 1, 0), "extra": 1}))
    )
    assert found[0][0] == "KF103" and found[0][1].endswith("/constraints/0/extra")


def test_a_boolean_parameter_cannot_be_used_in_an_expression(tmp_path):
    component = edited(
        lambda c: (
            c["parameters"].update(flag={"type": "boolean", "default": True}),
            c["model"]["bodies"][0]["collision"].update(
                size=[op("add", P("flag"), 1), 0.1, 0.1]
            ),
        )
    )
    ((code, _, message, _),) = failures(project(tmp_path, component))
    assert code == "KF216" and "boolean" in message


# --- repeat count and spacing ---------------------------------------------------------


def repeating(count, spacing):
    return edited(
        lambda c: c.update(
            repeats=[
                {
                    "count": count,
                    "spacing": spacing,
                    "bodies": [
                        {
                            "name": "r_{i}",
                            "mass": 1.0,
                            "collision": {"type": "sphere", "radius": 0.05},
                        }
                    ],
                    "joints": [
                        {
                            "name": "r_{i}_joint",
                            "type": "fixed",
                            "parent": "b",
                            "child": "r_{i}",
                            "origin": {"xyz": [0, 0, 0]},
                        }
                    ],
                }
            ]
        )
    )


def test_a_repeat_takes_an_expression_for_count_and_spacing(tmp_path):
    component = repeating(
        op("sub", P("count"), 1),
        [op("div", P("length"), op("sub", P("count"), 1)), 0, 0],
    )
    model = api.compile(
        api.load(project(tmp_path, component, {"length": 4.0, "count": 5}))
    )
    assert sorted(k for k in model.bodies if "/r_" in k) == [
        "x/r_0000",
        "x/r_0001",
        "x/r_0002",
        "x/r_0003",
    ]
    assert model.joints["x/r_0003_joint"].origin.xyz == (3.0, 0.0, 0.0)


@pytest.mark.parametrize(
    "count,expected",
    [
        (op("sub", P("count"), 5), "KF308"),  # zero copies
        (op("mul", P("count"), 1.5), "KF308"),  # 7.5 is not an integer
        (op("div", P("length"), P("count")), "KF216"),  # a length, not an integer
    ],
)
def test_a_bad_count_expression_has_a_code_at_the_count(tmp_path, count, expected):
    component = repeating(count, [0.1, 0, 0])
    ((code, ptr, _, _),) = failures(project(tmp_path, component))
    assert code == expected and ptr.endswith("#/repeats/0/count")


def test_a_spacing_that_cannot_evaluate_is_kf217_at_the_spacing(tmp_path):
    component = repeating(
        P("count"), [op("div", P("length"), op("sub", P("count"), 5)), 0, 0]
    )
    ((code, ptr, message, _),) = failures(project(tmp_path, component))
    assert code == "KF217" and ptr.endswith("#/repeats/0/spacing/0")
    assert "count=5" in message


def test_an_expression_in_a_shifted_origin_keeps_working(tmp_path):
    component = repeating(P("count"), [0.5, 0, 0])
    component["repeats"][0]["joints"][0]["origin"] = {
        "xyz": [op("mul", 2, P("length")), 0, 0]
    }
    model = api.compile(
        api.load(project(tmp_path, component, {"length": 1.0, "count": 3}))
    )
    assert model.joints["x/r_0002_joint"].origin.xyz == (3.0, 0.0, 0.0)


def test_the_cli_never_exits_with_an_internal_error_on_hostile_expressions(tmp_path):
    path = project(tmp_path)
    leaf = '{"op":"neg","args":[' * 5000 + "1" + "]}" * 5000
    (tmp_path / "parts/bar.component.json").write_text(
        json.dumps(BASE).replace(
            json.dumps(BASE["model"]["bodies"][0]["collision"]["size"][0]), leaf, 1
        )
    )
    assert main(["validate", str(path)]) == 1


# --- hostile values never reach exit status 3 ------------------------------------------


def run_validate(tmp_path, component, parameters=None, capsys=None):
    path = project(tmp_path, component, parameters)
    return main(["validate", str(path)])


def test_an_expression_error_in_model_validation_keeps_its_pointer_and_binding(
    tmp_path,
):
    # 2 - 10 is negative: the model check, not the evaluator, rejects it
    component = edited(
        lambda c: c["model"]["bodies"][0]["collision"].update(
            size=[op("sub", P("length"), 10), 0.1, 0.1]
        )
    )
    ((code, ptr, _, related),) = failures(project(tmp_path, component))
    assert code == "KF103"
    assert ptr == "parts/bar.component.json#/model/bodies/0/collision/size/0"
    assert related == ("parts/bar.component.json#/parameters/length/default",)
    assert (
        run_validate(tmp_path / "x", component) == 1
        if (tmp_path / "x").mkdir() is None
        else 1
    )


def test_an_overflowing_shifted_expression_origin_is_kf217(tmp_path, capsys):
    component = repeating(P("count"), [1e306, 0, 0])
    component["parameters"]["count"]["maximum"] = 2000
    component["repeats"][0]["joints"][0]["origin"] = {
        "xyz": [op("mul", 2, P("length")), 0, 0]
    }
    path = project(tmp_path, component, {"count": 1024})
    ((code, ptr, message, _),) = failures(path)
    assert code == "KF217" and ptr.endswith("#/repeats/0/joints/0/origin/xyz/0")
    assert main(["validate", str(path)]) == 1


def test_integers_too_large_for_a_float_are_diagnostics_not_crashes(tmp_path, capsys):
    huge = 10**400
    literal = edited(
        lambda c: c["model"]["bodies"][0]["collision"].update(
            size=[op("add", huge, P("length")), 0.1, 0.1]
        )
    )
    (a,) = failures(
        project(tmp_path / "a", literal) if (tmp_path / "a").mkdir() is None else None
    )
    assert a[0] == "KF216" and len(a[2]) < 300  # the number is not echoed in full
    (b,) = failures(
        project(tmp_path / "b", BASE, {"count": huge})
        if (tmp_path / "b").mkdir() is None
        else None
    )
    assert b[0] == "KF217" and "cannot be used as a number" in b[2] and len(b[2]) < 300
    path = tmp_path / "b" / "cell.json"
    assert main(["validate", str(path)]) == 1
    assert "internal error" not in capsys.readouterr().err


def test_evaluate_only_ever_raises_expr_error():
    for node in (
        math.inf,
        float("nan"),
        10**400,
        None,
        "x",
        [],
        {"op": "nope"},
        {"op": "add", "args": 3},
        {"param": "ghost"},
        {"param": "count", "scale": "x"},
    ):
        with pytest.raises(ex.ExprError):
            ex.evaluate(node, {"count": 4})
