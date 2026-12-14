"""Schema 1.1: optional body inertial and instance static, lowered onto the model."""

import json
from copy import deepcopy
from math import inf, nan
from pathlib import Path

import pytest

from kinforge import api
from kinforge.cli import main
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.errors import KinforgeError, SchemaValidationError
from kinforge.exporters.sdf import render_sdf
from kinforge.exporters.urdf import render_urdf
from kinforge.migrate import MigrationChange, migrate
from kinforge.model.body import Body
from kinforge.model.inertia import Inertial, is_valid_inertia
from kinforge.parser.loader import parse_object
from kinforge.review.diff import compare

ROOT = Path(__file__).resolve().parents[1]
DUAL_ARM = ROOT / "examples" / "dual_arm.json"
INERTIAL = {
    "mass": 5.0,
    "pose": {"xyz": [0, 0, 0.05], "rpy": [0, 0, 0.5]},
    "ixx": 0.02,
    "iyy": 0.03,
    "izz": 0.04,
    "ixy": 0.001,
}


def dual_arm_11() -> dict:
    data = json.loads(DUAL_ARM.read_text())
    data["version"] = "1.1"
    data["model"]["bodies"][0]["inertial"] = deepcopy(INERTIAL)
    data["instances"][1]["static"] = True
    return data


def write(tmp_path, data, name="doc.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(data))
    return path


# --- lowering ----------------------------------------------------------------


def test_inertial_and_static_lower_onto_every_instance(tmp_path):
    model = api.compile(api.load(write(tmp_path, dual_arm_11())))
    for key in ("left/base", "right/base"):
        inertial = model.bodies[key].inertial
        assert inertial == Inertial(5.0, 0.02, 0.03, 0.04, ixy=0.001, com=inertial.com)
        assert inertial.com.xyz == (0, 0, 0.05) and inertial.com.rpy == (0, 0, 0.5)
        assert model.bodies[key].mass == 5.0  # the authored mass is untouched
    assert model.bodies["left/arm_link"].inertial is None
    assert [model.instances[n].static for n in ("left_arm", "right")] == [False, True]
    model.validate()


def test_implicit_model_keeps_local_names(tmp_path):
    data = {
        "version": "1.1",
        "model": {"bodies": [{"name": "base", "inertial": INERTIAL}]},
    }
    model = api.compile(api.load(write(tmp_path, data)))
    assert model.bodies["base"].inertial.mass == 5.0


def test_inertial_only_adds_an_inertia_block_to_the_body_that_has_it(tmp_path):
    # `static` has its own export tests, so leave it out of this document.
    data = dual_arm_11()
    del data["instances"][1]["static"]
    plain = deepcopy(data)
    del plain["model"]["bodies"][0]["inertial"]
    old = api.compile(api.load(DUAL_ARM))
    assert render_sdf(api.compile(api.load(write(tmp_path, plain)))) == render_sdf(old)
    with_inertial = render_sdf(api.compile(api.load(write(tmp_path, data))))
    assert b"<ixx>0.02</ixx>" in with_inertial and b"<ixy>0.001</ixy>" in with_inertial
    assert with_inertial != render_sdf(old)


def test_every_entry_point_accepts_a_1_1_document(tmp_path, capsys):
    path = write(tmp_path, dual_arm_11())
    assert main(["validate", str(path)]) == 0
    out = tmp_path / "cell.sdf"
    assert main(["build", str(path), "--out", str(out)]) == 0
    model = api.compile(api.load(path))
    assert out.read_bytes() == render_sdf(model)
    assert forward_kinematics(model, mode="zero").world["right/tool0"].translation == (
        pytest.approx((2, 0, 0.25))
    )
    result = compare(DUAL_ARM, path)
    # the 1.1 document adds an inertial to a body, which the diff now reports
    assert [(c.kind, c.field) for c in result.changes] == [
        ("body", "inertial"),
        ("document", "version"),
    ]
    assert result.head.instances["right"].static is True


# --- validity ------------------------------------------------------------------


@pytest.mark.parametrize(
    "inertial",
    [
        {"mass": 1, "ixx": 1, "iyy": 1, "izz": 0},  # thin rod: zero moment allowed
        {"mass": 1, "ixx": 0, "iyy": 0, "izz": 0},  # point mass
        {"mass": 1, "ixx": 1, "iyy": 1, "izz": 2},  # triangle equality boundary
    ],
)
def test_accepts_semidefinite_tensors(inertial):
    data = {
        "version": "1.1",
        "model": {"bodies": [{"name": "b", "inertial": inertial}]},
    }
    assert parse_object(data).model.bodies[0].inertial.mass == 1


@pytest.mark.parametrize(
    "inertial",
    [
        {"mass": 1, "ixx": 5, "iyy": 1, "izz": 1},  # violates the triangle inequality
        {"mass": 1, "ixx": 1, "iyy": 1, "izz": 1, "ixy": 2},  # not semidefinite
        {"mass": 0, "ixx": 1, "iyy": 1, "izz": 1},
        {"mass": -1, "ixx": 1, "iyy": 1, "izz": 1},
        {"mass": 1, "ixx": -1, "iyy": 1, "izz": 1},
        {"mass": 1, "ixx": 1, "iyy": 1, "izz": 1, "ixz": nan},
        {"mass": 1, "ixx": inf, "iyy": 1, "izz": 1},
        {"mass": 1, "ixx": 1, "iyy": 1, "izz": 1, "pose": {"xyz": [0, 0, inf]}},
    ],
)
def test_rejects_invalid_tensors_with_kf103(inertial):
    data = {
        "version": "1.1",
        "model": {"bodies": [{"name": "b", "inertial": inertial}]},
    }
    with pytest.raises(SchemaValidationError) as caught:
        parse_object(data)
    assert {d.code for d in caught.value.diagnostics} == {"KF103"}


def test_body_mass_must_equal_inertial_mass():
    data = {
        "version": "1.1",
        "model": {"bodies": [{"name": "b", "mass": 4.0, "inertial": INERTIAL}]},
    }
    with pytest.raises(SchemaValidationError) as caught:
        parse_object(data)
    (issue,) = caught.value.diagnostics
    assert (issue.code, issue.pointer) == ("KF103", "/model/bodies/0/inertial/mass")
    assert issue.related == ("/model/bodies/0/mass",)
    data["model"]["bodies"][0]["mass"] = 5.0
    assert parse_object(data).model.bodies[0].mass == 5.0


def test_hand_built_bodies_are_validated_too():
    Body("b", inertial=Inertial(1, 1, 1, 1)).validate()
    Body("b", mass=1, inertial=Inertial(1, 1, 1, 1)).validate()
    with pytest.raises(ValueError, match="differs from inertial mass"):
        Body("b", mass=2, inertial=Inertial(1, 1, 1, 1)).validate()
    with pytest.raises(ValueError, match="positive semidefinite"):
        Body("b", inertial=Inertial(1, 5, 1, 1)).validate()
    with pytest.raises(ValueError, match="mass must be finite and positive"):
        Inertial(0, 1, 1, 1).validate()


def test_is_valid_inertia_keeps_its_strict_default():
    rod = ((1.0, 0, 0), (0, 1.0, 0), (0, 0, 0.0))
    assert not is_valid_inertia(rod)
    assert is_valid_inertia(rod, allow_zero=True)
    assert not is_valid_inertia(
        ((5.0, 0, 0), (0, 1.0, 0), (0, 0, 1.0)), allow_zero=True
    )


def test_static_must_be_a_boolean():
    data = dual_arm_11()
    data["instances"][0]["static"] = "yes"
    with pytest.raises(SchemaValidationError) as caught:
        parse_object(data)
    assert [d.pointer for d in caught.value.diagnostics] == ["/instances/0/static"]


def test_other_1_0_checks_still_apply_to_1_1():
    data = dual_arm_11()
    data["instances"][0]["initial_joints"]["nope"] = 1
    with pytest.raises(SchemaValidationError) as caught:
        parse_object(data)
    assert "KF203" in {d.code for d in caught.value.diagnostics}


# --- loader and migration --------------------------------------------------------


def test_unknown_version_message_lists_1_1():
    with pytest.raises(SchemaValidationError) as caught:
        parse_object({"version": "1.2", "model": {"bodies": []}})
    assert "'0.1', '1.0' or '1.1'" in caught.value.diagnostics[0].message


ONE_ZERO = [
    p
    for p in sorted((ROOT / "examples").glob("*.json"))
    if json.loads(p.read_text())["version"] == "1.0"
]


@pytest.mark.parametrize("path", ONE_ZERO, ids=lambda p: p.stem)
def test_1_0_documents_migrate_to_1_1_by_version_only(path):
    raw = json.loads(path.read_text())
    migrated, report = migrate(raw, "1.1")
    assert migrated == dict(raw, version="1.1")
    assert report == [MigrationChange("/version", "1.0", "1.1")]
    before = api.compile(parse_object(raw))
    after = api.compile(parse_object(migrated))
    if before.instances:
        assert render_sdf(after) == render_sdf(before)


def test_0_1_migrates_directly_to_1_1_and_default_target_stays_1_0():
    raw = json.loads((ROOT / "examples/simple_arm.json").read_text())
    migrated, report = migrate(raw, "1.1")
    assert migrated["version"] == "1.1"
    assert report == [MigrationChange("/version", "0.1", "1.1")]
    assert migrate(raw)[0]["version"] == "1.0"


def test_1_1_to_1_1_and_a_downgrade_are_refused():
    raw = dual_arm_11()
    with pytest.raises(KinforgeError) as same:  # nothing to migrate: KF116
        migrate(raw, "1.1")
    (issue,) = same.value.diagnostics
    assert (issue.code, issue.pointer) == ("KF116", "/version")
    assert "already at schema version '1.1'" in issue.message
    for target in ("1.0", "0.1"):
        with pytest.raises(KinforgeError) as caught:
            migrate(raw, target)
        (issue,) = caught.value.diagnostics
        assert (issue.code, issue.pointer) == ("KF105", "/version")
    with pytest.raises(KinforgeError) as caught:
        migrate(raw)  # the default target is 1.0, a downgrade for a 1.1 document
    assert caught.value.diagnostics[0].code == "KF105"
