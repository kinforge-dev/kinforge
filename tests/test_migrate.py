"""Check schema migration against the repository corpus and failure paths."""

import json
import shutil
from copy import deepcopy
from pathlib import Path

import pytest

from kinforge import api
from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.errors import (
    CompileError,
    Diagnostic,
    ExportError,
    KinforgeError,
    SchemaValidationError,
)
from kinforge.exporters.sdf import render_sdf
from kinforge.exporters.urdf import render_urdf
from kinforge.migrate import MigrationChange, migrate
from kinforge.parser.loader import DocumentAny, load_document, parse_object
from kinforge.parser.models_v1 import DocumentV1

ROOT = Path(__file__).resolve().parents[1]
SIMPLE_ARM = ROOT / "examples/simple_arm.json"
CORPUS = sorted(
    [*(ROOT / "examples").glob("*.json"), *(ROOT / "tests/fixtures").glob("*.json")]
)


def compile_file(path: Path) -> CompiledModel:
    return api.compile(api.load(path))


@pytest.mark.parametrize("source", CORPUS, ids=lambda path: path.stem)
def test_fixture_migration(source: Path, tmp_path: Path) -> None:
    raw = json.loads(source.read_text(encoding="utf-8"))
    original = deepcopy(raw)

    if source.name == "dual_arm_broken.json":
        with pytest.raises(CompileError) as legacy:
            compile_file(source)
        with pytest.raises(CompileError) as refused:
            migrate(raw)
        assert refused.value.diagnostics == legacy.value.diagnostics
        assert raw == original
        return

    before = compile_file(source)
    target = "1.1" if raw["version"] == "1.1" else "1.0"
    migrated, report = migrate(raw, target, base_dir=source.parent)
    assert raw == original
    assert migrated == dict(original, version=target)
    if raw["version"] != target:
        assert report == [MigrationChange("/version", raw["version"], target)]
    else:
        assert report == []
    assert migrate(migrated, target, base_dir=source.parent) == (migrated, [])

    destination = tmp_path / source.name
    destination.write_text(json.dumps(migrated), encoding="utf-8")
    for ref in raw.get("components", []):  # keep the files the document names
        target_file = tmp_path / ref["path"]
        target_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(source.parent / ref["path"], target_file)
    if raw.get("external_models"):  # and the SDF models it places
        shutil.copytree(source.parent / "models", tmp_path / "models")
    after = compile_file(destination)
    assert after.version == target
    # URDF holds one robot, so compare each instance (or the implicit model).
    for name in sorted(before.instances) or [None]:
        assert render_urdf(after, instance=name) == render_urdf(before, instance=name)
    if not before.instances:
        # Implicit models produce the same SDF diagnostic in either version.
        for model in (before, after):
            with pytest.raises(ExportError) as caught:
                render_sdf(model)
            assert [issue.code for issue in caught.value.diagnostics] == ["KF401"]
    else:
        assert render_sdf(after) == render_sdf(before)


def test_preserves_key_order_values_and_source_independence() -> None:
    original = json.loads(SIMPLE_ARM.read_text(encoding="utf-8"))
    original["model"]["bodies"][0] = {
        "mass": "5.0",
        **{
            key: value
            for key, value in original["model"]["bodies"][0].items()
            if key != "mass"
        },
    }
    raw = {
        "model": original["model"],
        "version": original["version"],
        "instances": original["instances"],
        "assemblies": original["assemblies"],
    }
    result, _ = migrate(raw)
    assert list(result) == list(raw)
    assert list(result["model"]["bodies"][0]) == list(raw["model"]["bodies"][0])
    assert result["model"]["bodies"][0]["mass"] == "5.0"
    assert json.dumps(result) == json.dumps(raw).replace(
        '"version": "0.1"', '"version": "1.0"'
    )
    result["model"]["bodies"][0]["mass"] = 6
    assert raw["model"]["bodies"][0]["mass"] == "5.0"


@pytest.mark.parametrize(
    "version_field",
    [{}, {"version": None}, {"version": 1.0}, {"version": []}, {"version": "2.0"}],
)
def test_unknown_source_version(version_field: dict[str, object]) -> None:
    with pytest.raises(SchemaValidationError) as caught:
        migrate(version_field)
    (issue,) = caught.value.diagnostics
    assert (issue.code, issue.pointer) == ("KF102", "/version")


@pytest.mark.parametrize("target", ["0.1", "2.0"])
def test_unsupported_target(target: str) -> None:
    raw = json.loads((ROOT / "examples/dual_arm.json").read_text(encoding="utf-8"))
    with pytest.raises(KinforgeError) as caught:
        migrate(raw, target)
    (issue,) = caught.value.diagnostics
    assert (issue.code, issue.pointer) == ("KF105", "/version")


@pytest.mark.parametrize(
    "field,index,key",
    [
        ("joints", 0, "parent"),
        ("assemblies", 0, "bodies"),
        ("instances", 0, "assembly"),
    ],
)
def test_preserves_original_load_diagnostics(
    tmp_path: Path, field: str, index: int, key: str
) -> None:
    raw = json.loads(SIMPLE_ARM.read_text(encoding="utf-8"))
    container = raw["model"] if field == "joints" else raw
    container[field][index][key] = ["missing"] if key == "bodies" else "missing"
    path = tmp_path / "input.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(SchemaValidationError) as legacy:
        load_document(path)
    with pytest.raises(SchemaValidationError) as refused:
        migrate(raw)
    assert refused.value.diagnostics == legacy.value.diagnostics
    assert raw == json.loads(path.read_text(encoding="utf-8"))


def test_propagates_result_compile_error(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = json.loads(SIMPLE_ARM.read_text(encoding="utf-8"))
    error = CompileError(diagnostics=(Diagnostic("/model", "KF307", "Invalid result"),))

    def fail_compile(document: DocumentV1) -> CompiledModel:
        assert document.version == "1.0"
        raise error

    monkeypatch.setattr("kinforge.migrate.compile_v1", fail_compile)
    with pytest.raises(CompileError) as caught:
        migrate(raw)
    assert caught.value is error
    assert raw["version"] == "0.1"


def test_refuses_unexpected_compiler_drift(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = json.loads(SIMPLE_ARM.read_text(encoding="utf-8"))

    def altered_compile(document: DocumentV1) -> CompiledModel:
        model = compile_v1(document)
        model.frames.clear()
        return model

    monkeypatch.setattr("kinforge.migrate.compile_v1", altered_compile)
    with pytest.raises(KinforgeError, match="Migration changed the compiled model"):
        migrate(raw)
    assert raw["version"] == "0.1"


def test_refuses_unexpected_authored_change(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = json.loads(SIMPLE_ARM.read_text(encoding="utf-8"))

    def altered_parse(data: object, **kwargs: object) -> DocumentAny:
        document = parse_object(data, **kwargs)
        if document.version == "1.0":
            document.model.bodies[0].mass = 7
        return document

    monkeypatch.setattr("kinforge.migrate.parse_object", altered_parse)
    with pytest.raises(KinforgeError) as caught:
        migrate(raw)
    (issue,) = caught.value.diagnostics
    assert (issue.code, issue.pointer) == ("KF105", "/model/bodies/0/mass")
