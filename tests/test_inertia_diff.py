"""Mass, centre of mass, tensor and source of an inertial in diff and impact (#182)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from kinforge.cli import main
from kinforge.parser.loader import parse_object
from kinforge.review.diff import Tolerance, compare, compare_documents
from kinforge.review.impact import analyze
from kinforge.review.native import compare_urdf
from kinforge.review.report import render_json, render_markdown, render_text

BASE: dict[str, Any] = {
    "version": "1.1",
    "model": {
        "bodies": [
            {
                "name": "arm",
                "collision": {"type": "box", "size": [0.1, 0.1, 0.4]},
                "inertial": {"mass": 2.0, "from": "collision"},
            },
            {
                "name": "tool",
                "inertial": {
                    "mass": 1.0,
                    "ixx": 0.01,
                    "iyy": 0.01,
                    "izz": 0.005,
                    "pose": {"xyz": [0.0, 0.0, 0.05]},
                },
            },
        ],
        "joints": [
            {
                "name": "j",
                "type": "revolute",
                "parent": "arm",
                "child": "tool",
                "axis": [0, 0, 1],
                "limits": {"lower": -1, "upper": 1},
            }
        ],
    },
    "assemblies": [
        {"name": "a", "root": "arm", "bodies": ["arm", "tool"], "joints": ["j"]}
    ],
    "instances": [{"name": "i", "assembly": "a"}],
}


def edited(edit) -> dict[str, Any]:
    data = copy.deepcopy(BASE)
    edit(data)
    return data


def fields(base: dict[str, Any], head: dict[str, Any], tol: Tolerance | None = None):
    changes = compare_documents(
        parse_object(base), parse_object(head), tol or Tolerance()
    )
    return {(c.identity, c.field): c for c in changes}


def write(tmp_path: Path, data: dict[str, Any], name: str) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(data))
    return path


def tool(data: dict[str, Any]) -> dict[str, Any]:
    return data["model"]["bodies"][1]["inertial"]


def arm(data: dict[str, Any]) -> dict[str, Any]:
    return data["model"]["bodies"][0]["inertial"]


# --- the four cases the issue names -------------------------------------------


def test_an_unchanged_pair_reports_nothing(tmp_path: Path) -> None:
    assert fields(BASE, copy.deepcopy(BASE)) == {}
    a, b = write(tmp_path, BASE, "a.json"), write(tmp_path, BASE, "b.json")
    result = compare(a, b)
    assert not result.has_changes and analyze(result).causes == ()


def test_a_mass_edit_is_a_direct_change_in_kilograms() -> None:
    changes = fields(BASE, edited(lambda d: tool(d).update(mass=1.5)))
    ((key, change),) = changes.items()
    assert key == ("tool", "inertial/mass")
    assert (change.before, change.after, change.unit) == (1.0, 1.5, "kg")
    assert change.base_pointer == "/model/bodies/1/inertial/mass"


def test_a_body_and_inertial_mass_edited_together_is_one_change() -> None:
    def both(d: dict[str, Any]) -> None:
        d["model"]["bodies"][1]["mass"] = 1.0
        tool(d)["mass"] = 1.0

    base = edited(both)

    def heavier(d: dict[str, Any]) -> None:
        d["model"]["bodies"][1]["mass"] = 1.5
        tool(d)["mass"] = 1.5

    assert set(fields(base, edited(lambda d: (both(d), heavier(d))))) == {
        ("tool", "mass")
    }


def test_a_density_edit_on_a_derived_primitive_shows_the_mass_and_the_source() -> None:
    # density = mass / volume, so a derived primitive's density is its mass
    changes = fields(BASE, edited(lambda d: arm(d).update(mass=3.0)))
    assert set(changes) == {("arm", "inertial/mass")}
    assert (
        changes[("arm", "inertial/mass")].before,
        changes[("arm", "inertial/mass")].after,
    ) == (2.0, 3.0)
    swapped = fields(BASE, edited(lambda d: arm(d).update({"from": "visual"})))
    assert set(swapped) == {("arm", "inertial/source")}
    change = swapped[("arm", "inertial/source")]
    assert (change.before, change.after) == ("from collision", "from visual")


def test_a_tensor_replacing_a_derived_inertial_changes_the_source() -> None:
    def written(d: dict[str, Any]) -> None:
        arm(d).clear()
        arm(d).update(mass=2.0, ixx=0.01, iyy=0.01, izz=0.002)

    changes = fields(BASE, edited(written))
    assert set(changes) == {("arm", "inertial/source")}
    assert (
        changes[("arm", "inertial/source")].before,
        changes[("arm", "inertial/source")].after,
    ) == (
        "from collision",
        "tensor",
    )


def test_a_centre_of_mass_shift_and_turn() -> None:
    shifted = fields(
        BASE, edited(lambda d: tool(d)["pose"].update(xyz=[0.0, 0.01, 0.05]))
    )
    assert set(shifted) == {("tool", "inertial/pose/xyz/1")}
    assert shifted[("tool", "inertial/pose/xyz/1")].unit == "m"
    turned = fields(BASE, edited(lambda d: tool(d)["pose"].update(rpy=[0.0, 0.0, 0.3])))
    assert set(turned) == {("tool", "inertial/pose/rpy")}
    assert turned[("tool", "inertial/pose/rpy")].unit == "rad"


def test_a_tensor_edit_and_tolerances() -> None:
    changes = fields(BASE, edited(lambda d: tool(d).update(ixx=0.012, ixy=0.0005)))
    assert set(changes) == {("tool", "inertial/ixx"), ("tool", "inertial/ixy")}
    assert changes[("tool", "inertial/ixx")].unit == "kg*m^2"
    tiny = edited(lambda d: tool(d).update(ixx=0.01 * (1 + 1e-12)))
    assert fields(BASE, tiny) == {}  # below the relative tolerance
    loose = Tolerance(relative=0.3)
    assert fields(BASE, edited(lambda d: tool(d).update(ixx=0.012)), loose) == {}
    assert fields(BASE, edited(lambda d: tool(d).update(mass=1.2)), loose) == {}
    assert fields(BASE, edited(lambda d: tool(d).update(mass=2.0)), loose) != {}


def test_a_product_of_inertia_is_judged_against_the_tensor_scale() -> None:
    noisy = edited(lambda d: tool(d).update(ixy=1e-14))
    assert fields(BASE, noisy) == {}  # zero against noise is not a change


def test_adding_and_removing_an_inertial() -> None:
    removed = fields(BASE, edited(lambda d: d["model"]["bodies"][1].pop("inertial")))
    assert set(removed) == {("tool", "inertial")}
    assert (
        removed[("tool", "inertial")].before,
        removed[("tool", "inertial")].after,
    ) == ("tensor", None)
    added = fields(edited(lambda d: d["model"]["bodies"][1].pop("inertial")), BASE)
    assert (added[("tool", "inertial")].before, added[("tool", "inertial")].after) == (
        None,
        "tensor",
    )


def test_documents_without_an_inertial_are_unaffected() -> None:
    old = copy.deepcopy(BASE)
    old["version"] = "1.0"
    for body in old["model"]["bodies"]:
        body.pop("inertial")
    heavier = copy.deepcopy(old)
    heavier["model"]["bodies"][1]["mass"] = 3.0
    assert set(fields(old, heavier)) == {("tool", "mass")}


# --- reports ----------------------------------------------------------------


def test_text_markdown_and_json_report_the_inertia_edits(tmp_path: Path) -> None:
    head = edited(
        lambda d: (
            arm(d).update(mass=3.0),
            tool(d).update(ixx=0.012),
            tool(d)["pose"].update(xyz=[0.0, 0.01, 0.05]),
        )
    )
    result = compare(write(tmp_path, BASE, "a.json"), write(tmp_path, head, "b.json"))
    impact = analyze(result)
    text = render_text(result, impact)
    for needle in ("inertial/mass", "inertial/ixx", "inertial/pose/xyz/1", "kg*m^2"):
        assert needle in text, needle
    markdown = render_markdown(result, impact)
    assert "inertial/mass" in markdown and "kg\\*m^2" in markdown
    payload = json.loads(render_json(result, impact))
    assert {c["field"] for c in payload["diff"]["changes"]} == {
        "inertial/mass",
        "inertial/ixx",
        "inertial/pose/xyz/1",
    }
    assert payload["diff"]["units"]["kg*m^2"] == "kilogram square metre"
    assert payload["diff"]["tolerance"]["relative"] == 1e-9


def test_the_json_tolerance_names_relative_only_when_an_inertia_change_used_it(
    tmp_path: Path,
) -> None:
    moved = edited(lambda d: d["model"]["joints"][0]["limits"].update(upper=2))
    result = compare(write(tmp_path, BASE, "a.json"), write(tmp_path, moved, "b.json"))
    payload = json.loads(result.to_json())
    assert "relative" not in payload["tolerance"]
    assert "kg*m^2" not in payload["units"]


# --- impact -----------------------------------------------------------------


def test_an_inertia_edit_is_a_cause_that_moves_nothing(tmp_path: Path) -> None:
    head = edited(lambda d: tool(d).update(ixx=0.012))
    result = compare(write(tmp_path, BASE, "a.json"), write(tmp_path, head, "b.json"))
    impact = analyze(result)
    (cause,) = impact.causes
    assert (cause.id, cause.label) == ("body/tool/inertial/ixx", "definition")
    assert impact.impacts == ()  # mass properties move no body or frame


# --- the command ------------------------------------------------------------


def test_the_command_exits_4_and_honours_the_relative_tolerance(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a = write(tmp_path, BASE, "a.json")
    b = write(tmp_path, edited(lambda d: tool(d).update(ixx=0.0101)), "b.json")
    assert main(["diff", str(a), str(b)]) == 4
    assert "inertial/ixx" in capsys.readouterr().out
    assert main(["diff", str(a), str(b), "--relative-tol", "0.05"]) == 0
    assert main(["diff", str(a), str(a)]) == 0
    with pytest.raises(SystemExit):
        main(["diff", str(a), str(b), "--relative-tol", "-1"])


# --- native URDF files (the imported source) ---------------------------------

URDF = """<robot name="r">
  <link name="a">
    <inertial><origin xyz="0 0 0.1"/><mass value="2"/>
      <inertia ixx="0.01" ixy="0" ixz="0" iyy="0.01" iyz="0" izz="0.004"/></inertial>
    <visual><geometry><box size="0.1 0.1 0.2"/></geometry></visual>
  </link>
</robot>"""


def test_urdf_inertials_are_compared_too(tmp_path: Path) -> None:
    base = tmp_path / "a.urdf"
    base.write_text(URDF)
    same = tmp_path / "same.urdf"
    same.write_text(URDF)
    assert not compare_urdf(base, same).has_changes
    head = tmp_path / "b.urdf"
    head.write_text(
        URDF.replace('xyz="0 0 0.1"', 'xyz="0 0.02 0.1"').replace(
            'ixx="0.01"', 'ixx="0.012"'
        )
    )
    got = {c.field for c in compare_urdf(base, head).changes}
    assert got == {"inertial/pose/xyz/1", "inertial/ixx"}
    heavier = tmp_path / "c.urdf"
    heavier.write_text(URDF.replace('mass value="2"', 'mass value="3"'))
    assert {c.field for c in compare_urdf(base, heavier).changes} == {"mass"}
