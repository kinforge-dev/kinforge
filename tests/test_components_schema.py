"""The packaged component schemas and the runtime accept and reject the same inputs."""

import json
from importlib.resources import files
from pathlib import Path

import pytest
from jsonschema import Draft7Validator
from referencing import Registry, Resource
from test_components import COMPONENT, FILE, document, edited

from kinforge.errors import SchemaValidationError
from kinforge.parser.components import ComponentFile


@pytest.fixture(scope="module")
def registry_and_schemas():
    registry = Registry()
    schemas = {}
    for name in ("v0.json", "v1.json", "v1.1.json", "component-v1.json"):
        schema = json.loads(files("kinforge.schema").joinpath(name).read_bytes())
        Draft7Validator.check_schema(schema)
        registry = registry.with_resource(schema["$id"], Resource.from_contents(schema))
        schemas[name] = schema
    return registry, schemas


def validator(registry_and_schemas, name):
    registry, schemas = registry_and_schemas
    return Draft7Validator(schemas[name], registry=registry)


PLACEMENT = {"name": "a", "component": "belt@1"}


@pytest.mark.parametrize(
    "instance,schema_ok,runtime_ok",
    [
        (PLACEMENT, True, True),
        ({**PLACEMENT, "parameters": {"length": 5, "guards": False}}, True, True),
        ({"name": "a", "assembly": "x"}, True, True),
        ({"name": "a"}, False, False),
        ({**PLACEMENT, "assembly": "x"}, False, False),
        ({"name": "a", "assembly": "x", "parameters": {"length": 1}}, True, False),
        (
            {**PLACEMENT, "parameters": {"length": "5"}},
            False,
            True,
        ),  # checked when binding
        ({**PLACEMENT, "parameters": {"length": None}}, False, True),
        ({**PLACEMENT, "component": "belt"}, False, False),
        ({**PLACEMENT, "component": "belt@v1"}, False, False),
        ({**PLACEMENT, "static": "yes"}, False, False),
    ],
)
def test_placement_contract(registry_and_schemas, instance, schema_ok, runtime_ok):
    doc = document(instance)
    doc["assemblies"] = [{"name": "x", "root": "r", "bodies": ["r"]}]
    doc["model"] = {"bodies": [{"name": "r"}]}
    assert validator(registry_and_schemas, "v1.1.json").is_valid(doc) == schema_ok
    try:
        _parse_declared_only(doc)
        accepted = True
    except SchemaValidationError:
        accepted = False
    assert accepted == runtime_ok


def _parse_declared_only(doc):
    """Validate the document alone; reading component files is not part of the schema."""
    from pydantic import ValidationError

    from kinforge.parser.diagnostics import validation_diagnostics
    from kinforge.parser.models_v1_1 import DocumentV11

    try:
        DocumentV11.model_validate(doc)
    except ValidationError as exc:
        raise SchemaValidationError(diagnostics=validation_diagnostics(exc)) from exc


@pytest.mark.parametrize(
    "edit,schema_ok,runtime_ok",
    [
        (lambda c: None, True, True),
        (lambda c: c.update(format="kinforge.component/2"), False, False),
        (lambda c: c.update(name="1bad"), False, False),
        (lambda c: c.update(version="v1"), False, False),
        (lambda c: c.update(extra=1), True, False),  # the runtime closes every object
        (lambda c: c.pop("assembly"), False, False),
        (lambda c: c["parameters"]["length"].pop("unit"), False, False),
        (lambda c: c["parameters"]["length"].update(unit="mm"), False, False),
        (lambda c: c["parameters"]["count"].update(default=2.5), False, False),
        (lambda c: c["parameters"]["count"].update(unit="m"), False, False),
        (lambda c: c["parameters"]["guards"].update(default=1), False, False),
        (lambda c: c["parameters"]["length"].update(type="speed"), False, False),
        # Draft 7 cannot compare two numbers or look at a position's kind.
        (lambda c: c["parameters"]["length"].update(minimum=11.0), True, False),
        (lambda c: c["parameters"]["length"].update(default=99.0), True, False),
        (lambda c: c["model"]["bodies"][1].update(mass={"param": "nope"}), True, False),
    ],
)
def test_component_file_contract(registry_and_schemas, edit, schema_ok, runtime_ok):
    data = edited(COMPONENT, edit)
    assert (
        validator(registry_and_schemas, "component-v1.json").is_valid(data) == schema_ok
    )
    try:
        ComponentFile.model_validate(data)
        accepted = True
    except Exception:  # pydantic.ValidationError, the runtime's rejection
        accepted = False
    assert accepted == runtime_ok


def test_the_shipped_example_validates_against_both_schemas(registry_and_schemas):
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "examples"
    document_data = json.loads((root / "conveyor_component.json").read_text())
    component = json.loads((root / "parts" / "conveyor.component.json").read_text())
    assert validator(registry_and_schemas, "v1.1.json").is_valid(document_data)
    assert validator(registry_and_schemas, "component-v1.json").is_valid(component)


def test_the_path_constant_matches_the_fixture():
    assert FILE == "parts/belt.component.json"


def test_every_shipped_component_file_validates_against_the_component_schema(
    registry_and_schemas,
):
    root = Path(__file__).resolve().parents[1]
    parts = sorted((root / "examples" / "parts").glob("*.component.json"))
    assert len(parts) >= 3  # conveyor, roller_conveyor, parametric_conveyor
    validate = validator(registry_and_schemas, "component-v1.json")
    for part in parts:
        assert validate.is_valid(json.loads(part.read_text())), part.name
