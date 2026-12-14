"""Compare released Draft 7 resources and the runtime on identical inputs."""

import hashlib
import json
from importlib.resources import files

import pytest
from jsonschema import Draft7Validator
from referencing import Registry, Resource

from kinforge.errors import SchemaValidationError
from kinforge.parser.loader import load_document

# 0.1 and 1.0 were recorded from 0958602, before the schema JSON was in wheels.
SCHEMAS = {
    "0.1": (
        "v0.json",
        "450353d891f7e9a758aa4689d99055bf9803b31b8be5d5fae0efa1828bb96ece",
    ),
    "1.0": (
        "v1.json",
        "8dc0ad9f70cdf6a156c0d83d8e718a08e013b9b6f887b6655dbf2ff1a74f04c7",
    ),
    "1.1": (
        "v1.1.json",
        "3ab9f86aaed83663f94779c49e47aaf4e10cb0b5d8748250f5bea5412c0d51ef",
    ),
}


@pytest.fixture(scope="module")
def validators():
    # No HTTP retriever. The relative v1 references must resolve against v0's ID.
    registry = Registry()
    schemas = {}
    for version, (name, digest) in SCHEMAS.items():
        raw = files("kinforge.schema").joinpath(name).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == digest, name
        schema = json.loads(raw)
        Draft7Validator.check_schema(schema)
        registry = registry.with_resource(schema["$id"], Resource.from_contents(schema))
        schemas[version] = schema
    return {
        version: Draft7Validator(schema, registry=registry)
        for version, schema in schemas.items()
    }


def run_case(tmp_path, validators, data, schema_ok, error_pointer):
    assert validators[data["version"]].is_valid(data) == schema_ok
    path = tmp_path / "case.json"
    path.write_text(json.dumps(data))
    if error_pointer is None:
        return load_document(path)
    with pytest.raises(SchemaValidationError) as exc:
        load_document(path)
    assert error_pointer in [d.pointer for d in exc.value.diagnostics]


@pytest.mark.parametrize("version", SCHEMAS)
@pytest.mark.parametrize(
    "fields,schema_ok,error_pointer",
    [
        ({"mass": 1}, True, None),
        ({"mas": 1}, True, "/model/bodies/0/mas"),
        ({"mass": "1"}, False, None),
        ({"mass": None}, False, None),
        ({"mass": -1}, False, "/model/bodies/0/mass"),
        ({"visual": {"type": "box"}}, True, "/model/bodies/0/visual"),
        (
            {"visual": {"type": "box", "size": [1, 2]}},
            False,
            "/model/bodies/0/visual/size",
        ),
        ({"visual": {"type": "box", "size": [1, 2, 3]}}, True, None),
    ],
)
def test_body_contract(tmp_path, validators, version, fields, schema_ok, error_pointer):
    data = {"version": version, "model": {"bodies": [{"name": "base", **fields}]}}
    doc = run_case(tmp_path, validators, data, schema_ok, error_pointer)
    if doc and "mass" in fields:
        assert doc.model.bodies[0].mass == (None if fields["mass"] is None else 1.0)


@pytest.mark.parametrize(
    "version,state,schema_ok,error_pointer",
    [
        ("0.1", {"hinge": 0.5}, True, "/instances/0/initial_joints"),
        ("1.0", {"hinge": 0.5}, True, None),
        ("1.1", {"hinge": 0.5}, True, None),
        ("1.1", {"hinge": None}, False, "/instances/0/initial_joints/hinge"),
        ("1.0", {"hinge": "0.5"}, False, None),
        ("1.0", {"hinge": None}, False, "/instances/0/initial_joints/hinge"),
        ("1.0", {"unknown": 0.5}, True, "/instances/0/initial_joints/unknown"),
    ],
)
def test_instance_contract(
    tmp_path, validators, version, state, schema_ok, error_pointer
):
    data = {
        "version": version,
        "model": {
            "bodies": [{"name": "base"}, {"name": "arm"}],
            "joints": [
                {
                    "name": "hinge",
                    "type": "revolute",
                    "axis": [0, 0, 1],
                    "parent": "base",
                    "child": "arm",
                }
            ],
        },
        "assemblies": [
            {
                "name": "a",
                "root": "base",
                "bodies": ["base", "arm"],
                "joints": ["hinge"],
            }
        ],
        "instances": [{"name": "first", "assembly": "a", "initial_joints": state}],
    }
    doc = run_case(tmp_path, validators, data, schema_ok, error_pointer)
    if doc:
        assert doc.instances[0].initial_joints == {"hinge": 0.5}


def test_unknown_version_precedes_model_validation(tmp_path, validators):
    data = {"version": "9.9", "model": {"bodies": []}}
    assert not any(v.is_valid(data) for v in validators.values())
    path = tmp_path / "unknown.json"
    path.write_text(json.dumps(data))
    with pytest.raises(SchemaValidationError) as exc:
        load_document(path)
    assert [d.code for d in exc.value.diagnostics] == ["KF102"]


INERTIA = {"mass": 2, "ixx": 1, "iyy": 1, "izz": 1}


def with_inertial(version, inertial=None, **body):
    if inertial is not None:
        body["inertial"] = inertial
    return {"version": version, "model": {"bodies": [{"name": "base", **body}]}}


@pytest.mark.parametrize(
    "inertial,schema_ok,error_pointer",
    [
        (INERTIA, True, None),
        (
            {**INERTIA, "ixy": 0.1, "pose": {"xyz": [0, 0, 0.1], "rpy": [0, 0, 1]}},
            True,
            None,
        ),
        # A thin rod: one principal moment is exactly zero.
        ({"mass": 1, "ixx": 1, "iyy": 1, "izz": 0}, True, None),
        ({**INERTIA, "izz": None}, False, "/model/bodies/0/inertial/izz"),
        ({"mass": 2, "ixx": 1, "iyy": 1}, False, "/model/bodies/0/inertial"),
        ({"mass": 2}, False, "/model/bodies/0/inertial"),
        # A derived tensor: from names the geometry, and a written tensor wins.
        ({"mass": 2, "from": "collision"}, True, None),
        ({"mass": 2, "from": "visual"}, True, None),
        ({**INERTIA, "from": "collision"}, True, None),
        ({"mass": 2, "from": "both"}, False, "/model/bodies/0/inertial/from"),
        (
            {"mass": 2, "ixx": 1, "iyy": 1, "from": "collision"},
            False,
            "/model/bodies/0/inertial",
        ),
        # A pose or products of inertia belong to a written tensor, and the
        # diagonal comes whole: the schema and the loader refuse the same cases.
        (
            {"mass": 2, "from": "collision", "pose": {"xyz": [0, 0, 0.1]}},
            False,
            "/model/bodies/0/inertial",
        ),
        (
            {"mass": 2, "from": "collision", "ixy": 0.1},
            False,
            "/model/bodies/0/inertial",
        ),
        ({**INERTIA, "mass": 0}, False, "/model/bodies/0/inertial/mass"),
        ({**INERTIA, "ixx": -1}, False, "/model/bodies/0/inertial"),
        ({**INERTIA, "ixx": "1"}, False, None),
        ({**INERTIA, "mas": 1}, True, "/model/bodies/0/inertial/mas"),
        # Draft 7 cannot express the triangle inequality or positive semidefiniteness.
        ({"mass": 1, "ixx": 5, "iyy": 1, "izz": 1}, True, "/model/bodies/0/inertial"),
        ({**INERTIA, "ixy": 2}, True, "/model/bodies/0/inertial"),
        (
            {**INERTIA, "pose": {"xyz": [0, 0]}},
            False,
            "/model/bodies/0/inertial/pose/xyz",
        ),
    ],
)
def test_inertial_contract(tmp_path, validators, inertial, schema_ok, error_pointer):
    data = with_inertial("1.1", inertial)
    doc = run_case(tmp_path, validators, data, schema_ok, error_pointer)
    if doc is not None:
        assert doc.model.bodies[0].inertial.mass == inertial["mass"]


@pytest.mark.parametrize("version", ["0.1", "1.0"])
def test_older_versions_reject_inertial(tmp_path, validators, version):
    data = with_inertial(version, INERTIA)
    run_case(tmp_path, validators, data, True, "/model/bodies/0/inertial")
    path = tmp_path / "case.json"
    path.write_text(json.dumps(data))
    with pytest.raises(SchemaValidationError) as exc:
        load_document(path)
    assert {d.code for d in exc.value.diagnostics} == {"KF103"}


@pytest.mark.parametrize(
    "static,schema_ok,error_pointer",
    [
        (True, True, None),
        (False, True, None),
        ("true", False, "/instances/0/static"),
        (1, False, "/instances/0/static"),
        (None, False, "/instances/0/static"),
    ],
)
def test_static_contract(tmp_path, validators, static, schema_ok, error_pointer):
    data = {
        "version": "1.1",
        "model": {"bodies": [{"name": "base"}]},
        "assemblies": [{"name": "a", "root": "base", "bodies": ["base"]}],
        "instances": [{"name": "i", "assembly": "a", "static": static}],
    }
    doc = run_case(tmp_path, validators, data, schema_ok, error_pointer)
    if doc is not None:
        assert doc.instances[0].static is static


@pytest.mark.parametrize("version", ["0.1", "1.0"])
def test_older_versions_reject_static(tmp_path, validators, version):
    data = {
        "version": version,
        "model": {"bodies": [{"name": "base"}]},
        "assemblies": [{"name": "a", "root": "base", "bodies": ["base"]}],
        "instances": [{"name": "i", "assembly": "a", "static": True}],
    }
    path = tmp_path / "case.json"
    path.write_text(json.dumps(data))
    with pytest.raises(SchemaValidationError) as exc:
        load_document(path)
    assert [(d.code, d.pointer) for d in exc.value.diagnostics] == [
        ("KF103", "/instances/0/static")
    ]


def test_inertial_and_body_mass_must_agree(tmp_path, validators):
    equal = with_inertial("1.1", INERTIA, mass=2)
    run_case(tmp_path, validators, equal, True, None)
    differ = with_inertial("1.1", INERTIA, mass=3)
    # The schema cannot compare two fields.
    run_case(tmp_path, validators, differ, True, "/model/bodies/0/inertial/mass")


def _limit_doc(version, limits):
    return {
        "version": version,
        "model": {
            "bodies": [{"name": "a"}, {"name": "b"}],
            "joints": [
                {
                    "name": "j",
                    "type": "revolute",
                    "parent": "a",
                    "child": "b",
                    "axis": [0, 0, 1],
                    "limits": limits,
                }
            ],
        },
    }


@pytest.mark.parametrize(
    "limits,schema_ok,error_pointer",
    [
        ({"lower": -1, "upper": 1, "effort": 5, "velocity": 2}, True, None),
        ({"effort": 0}, True, None),
        ({"velocity": 2.5}, True, None),
        ({"effort": -1}, False, "/model/joints/0/limits/effort"),
        ({"velocity": -0.5}, False, "/model/joints/0/limits/velocity"),
        ({"effort": "5"}, False, "/model/joints/0/limits/effort"),
        ({"velocity": True}, False, "/model/joints/0/limits/velocity"),
        ({"effort": None}, False, None),
    ],
)
def test_joint_effort_and_velocity_contract(
    tmp_path, validators, limits, schema_ok, error_pointer
):
    run_case(tmp_path, validators, _limit_doc("1.1", limits), schema_ok, error_pointer)


@pytest.mark.parametrize("version", ["0.1", "1.0"])
def test_older_versions_reject_effort_and_velocity(tmp_path, version):
    path = tmp_path / "case.json"
    path.write_text(json.dumps(_limit_doc(version, {"effort": 5})))
    with pytest.raises(SchemaValidationError) as exc:
        load_document(path)
    assert "/model/joints/0/limits/effort" in [d.pointer for d in exc.value.diagnostics]
