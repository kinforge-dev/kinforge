"""Compare released Draft 7 resources and the runtime on identical inputs."""

import hashlib
import json
from importlib.resources import files

import pytest
from jsonschema import Draft7Validator
from referencing import Registry, Resource

from kinforge.errors import SchemaValidationError
from kinforge.parser.loader import load_document

# Recorded from 0958602, before the schema JSON was included in wheels.
SCHEMAS = {
    "0.1": (
        "v0.json",
        "450353d891f7e9a758aa4689d99055bf9803b31b8be5d5fae0efa1828bb96ece",
    ),
    "1.0": (
        "v1.json",
        "8dc0ad9f70cdf6a156c0d83d8e718a08e013b9b6f887b6655dbf2ff1a74f04c7",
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
