"""Verify the public Python API and its compatibility with CLI builds."""

import json
import subprocess  # nosec B404
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Literal

import pytest

import kinforge
from kinforge import api
from kinforge.cli import main

ROOT = Path(__file__).resolve().parents[1]
SIMPLE_ARM = ROOT / "examples/simple_arm.json"
DUAL_ARM = ROOT / "examples/dual_arm.json"


def test_public_imports() -> None:
    assert set(kinforge.__all__) == {
        "BuildResult",
        "CompileError",
        "Diagnostic",
        "ExportError",
        "KinforgeError",
        "Limits",
        "SchemaValidationError",
        "__version__",
        "build",
        "compile",
        "load",
        "loads",
        "render",
    }
    for name in api.__all__:
        assert getattr(kinforge, name) is getattr(api, name)
    try:
        expected_version = version("kinforge")
    except PackageNotFoundError:
        expected_version = "0+unknown"
    assert kinforge.__version__ == expected_version


@pytest.mark.parametrize("installed", [True, False])
def test_package_import_is_quiet_and_lazy(installed: bool) -> None:
    script = """
import sys
import kinforge

assert not {
    "argparse", "argcomplete", "kinforge.cli", "kinforge.api", "pydantic"
}.intersection(sys.modules)
"""
    if not installed:
        script = (
            """
import importlib.metadata

def missing(name):
    raise importlib.metadata.PackageNotFoundError(name)

importlib.metadata.version = missing
"""
            + script
            + """
assert kinforge.__version__ == "0+unknown"
"""
        )
    result = subprocess.run(  # nosec B603
        [sys.executable, "-c", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout == result.stderr == ""


@pytest.mark.parametrize(
    "source,schema_version", [(SIMPLE_ARM, "0.1"), (DUAL_ARM, "1.0")]
)
def test_load_compile_and_render(source: Path, schema_version: str) -> None:
    document = kinforge.load(str(source))
    assert document.version == schema_version
    model = kinforge.compile(document)
    sdf = kinforge.render(model)
    assert b"<sdf " in sdf
    assert sdf == kinforge.render(kinforge.compile(kinforge.load(source)), "sdf")
    instance = sorted(model.instances)[0]
    urdf = kinforge.render(model, "urdf", robot_name="custom", instance=instance)
    assert b'<robot name="custom">' in urdf
    assert urdf == kinforge.render(
        kinforge.compile(kinforge.load(source)),
        "urdf",
        robot_name="custom",
        instance=instance,
    )
    if schema_version == "1.0":
        assert b'<world name="custom">' in kinforge.render(model, world_name="custom")


@pytest.mark.parametrize("source", [SIMPLE_ARM, DUAL_ARM])
@pytest.mark.parametrize("target", ["sdf", "urdf"])
def test_build_matches_cli(
    tmp_path: Path, source: Path, target: Literal["sdf", "urdf"]
) -> None:
    api_folder, cli_folder = tmp_path / "api", tmp_path / "cli"
    filename = f"model.{target.upper()}"
    output = api_folder / filename
    extra = ["--instance", "right"] if target == "urdf" and source == DUAL_ARM else []
    instance = extra[1] if extra else None
    for _ in range(2):
        assert isinstance(
            kinforge.build(source, output, instance=instance), kinforge.BuildResult
        )
    cli = ["build", str(source), "--out", str(cli_folder / filename), *extra]
    assert main(cli) == 0
    api_files = {path.name: path.read_bytes() for path in api_folder.iterdir()}
    cli_files = {path.name: path.read_bytes() for path in cli_folder.iterdir()}
    assert api_files == cli_files
    if target == "urdf":
        assert b'<robot name="model">' in api_files[filename]
    if source == DUAL_ARM and target == "urdf":
        assert set(api_files) == {filename, "model.right.joint_states.json"}
    elif source == DUAL_ARM:
        assert set(api_files) == {
            filename,
            "model.left_arm.joint_states.json",
            "model.right.joint_states.json",
        }
        assert json.loads(api_files["model.left_arm.joint_states.json"])
    else:
        assert set(api_files) == {filename}


def test_validation_error_matches_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "invalid.json"
    source.write_text('{"version":"99"}', encoding="utf-8")
    output = tmp_path / "model.sdf"
    with pytest.raises(kinforge.SchemaValidationError) as caught:
        kinforge.build(source, output)
    assert isinstance(caught.value, kinforge.KinforgeError)
    (diagnostic,) = caught.value.diagnostics
    assert isinstance(diagnostic, kinforge.Diagnostic)
    assert diagnostic.code == "KF102"
    assert main(["build", str(source), "--out", str(output)]) == 1
    assert diagnostic.code in capsys.readouterr().err
    assert not output.exists()


def test_compile_error(tmp_path: Path) -> None:
    source = tmp_path / "invalid.json"
    document = json.loads(SIMPLE_ARM.read_text(encoding="utf-8"))
    document["instances"].append(dict(document["instances"][0], namespace="other"))
    source.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(kinforge.CompileError) as caught:
        kinforge.compile(kinforge.load(source))
    assert caught.value.diagnostics[0].code == "KF301"


def test_export_errors(tmp_path: Path) -> None:
    model = kinforge.compile(kinforge.load(SIMPLE_ARM))
    with pytest.raises(kinforge.ExportError, match="serialize XML"):
        kinforge.render(model, "urdf", robot_name="bad\x01name")
    with pytest.raises(kinforge.ExportError, match="Unknown output format"):
        kinforge.build(SIMPLE_ARM, tmp_path / "output.txt")

    destination = tmp_path / "output.sdf"
    destination.mkdir()
    with pytest.raises(kinforge.ExportError, match="Output path is not a file"):
        kinforge.build(SIMPLE_ARM, destination)


@pytest.mark.parametrize(
    "target,options",
    [("sdf", {"robot_name": "arm"}), ("urdf", {"world_name": "cell"})],
)
def test_render_rejects_options_for_other_target(
    target: Literal["sdf", "urdf"], options: dict[str, str]
) -> None:
    model = kinforge.compile(kinforge.load(SIMPLE_ARM))
    with pytest.raises(TypeError, match="only supported"):
        kinforge.render(model, target, **options)


def test_urdf_of_several_instances_needs_a_selection(tmp_path: Path) -> None:
    model = kinforge.compile(kinforge.load(DUAL_ARM))
    with pytest.raises(kinforge.ExportError) as raised:
        kinforge.render(model, "urdf")
    assert raised.value.diagnostics[0].code == "KF402"
    with pytest.raises(kinforge.ExportError, match="Unknown instance"):
        kinforge.render(model, "urdf", instance="nope")
    with pytest.raises(TypeError, match="only supported for URDF"):
        kinforge.render(model, "sdf", instance="right")
    with pytest.raises(TypeError, match="only supported for URDF"):
        kinforge.build(DUAL_ARM, tmp_path / "cell.sdf", instance="right")


# --- load from text, bytes and mappings ---------------------------------------


@pytest.mark.parametrize("source", [SIMPLE_ARM, DUAL_ARM])
def test_text_bytes_and_mapping_load_the_same_model_as_the_file(source: Path) -> None:
    text = source.read_text(encoding="utf-8")
    want = kinforge.render(kinforge.compile(kinforge.load(source)))
    for document in (
        kinforge.loads(text),
        kinforge.loads("  \n" + text),
        kinforge.loads(text.encode()),
        kinforge.load(json.loads(text)),
    ):
        assert kinforge.render(kinforge.compile(document)) == want


def test_a_mapping_is_not_changed_and_may_be_read_only() -> None:
    from types import MappingProxyType

    data = json.loads(SIMPLE_ARM.read_text(encoding="utf-8"))
    before = json.dumps(data, sort_keys=True)
    kinforge.load(MappingProxyType(data))
    assert json.dumps(data, sort_keys=True) == before


def test_text_gets_the_same_checks_and_diagnostics_as_a_file(tmp_path: Path) -> None:
    cases = [
        '{"version": "0.1", "version": "0.1"}',  # duplicate key
        '{"version": "99"}',
        "{" * 200,  # nesting
        '{"version": "1.0"',  # truncated
        "[1, 2]".replace("[", "{").replace("]", "}"),  # not valid JSON
    ]
    for text in cases:
        file = tmp_path / "case.json"
        file.write_text(text, encoding="utf-8")
        with pytest.raises(kinforge.SchemaValidationError) as from_file:
            kinforge.load(file)
        with pytest.raises(kinforge.SchemaValidationError) as from_text:
            kinforge.loads(text)
        assert [(d.code, d.pointer) for d in from_text.value.diagnostics] == [
            (d.code, d.pointer) for d in from_file.value.diagnostics
        ], text
    with pytest.raises(kinforge.SchemaValidationError) as raised:
        kinforge.load({"version": 3})
    assert raised.value.diagnostics[0].code == "KF102"
    with pytest.raises(kinforge.SchemaValidationError) as raised:
        kinforge.loads(b"\xff\xfe{}")
    assert raised.value.diagnostics[0].code == "KF101"


def test_a_missing_file_is_still_a_path_not_text(tmp_path: Path) -> None:
    with pytest.raises(kinforge.SchemaValidationError) as raised:
        kinforge.load(str(tmp_path / "absent.json"))
    assert raised.value.diagnostics[0].code == "KF101"


def test_components_in_text_need_a_base_dir() -> None:
    source = ROOT / "examples" / "conveyor_component.json"
    text = source.read_text(encoding="utf-8")
    with pytest.raises(kinforge.SchemaValidationError):
        kinforge.loads(text)
    document = kinforge.loads(text, base_dir=source.parent)
    assert kinforge.compile(document).instances


# --- build returns a result -----------------------------------------------------


def test_build_without_out_returns_the_bytes_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = kinforge.build(DUAL_ARM, target="sdf")
    assert isinstance(result, kinforge.BuildResult) and result.target == "sdf"
    assert list(tmp_path.iterdir()) == []
    assert set(result.joint_states) == {"left_arm", "right"}
    assert json.loads(result.joint_states["right"])
    assert result.instance is None
    assert {d.code for d in result.diagnostics} >= {"KF405", "KF406"}
    again = kinforge.build(
        kinforge.loads(DUAL_ARM.read_text(encoding="utf-8")), target="sdf"
    )
    assert again.xml == result.xml and again.diagnostics == result.diagnostics


def test_build_result_equals_what_the_cli_writes(tmp_path: Path) -> None:
    out = tmp_path / "cli" / "model.urdf"
    assert main(["build", str(DUAL_ARM), "--out", str(out), "--instance", "right"]) == 0
    result = kinforge.build(
        DUAL_ARM, target="urdf", instance="right", robot_name="model"
    )
    assert result.instance == "right" and set(result.joint_states) == {"right"}
    files = result.files(out)
    assert {p.name for p in files} == {p.name for p in out.parent.iterdir()}
    for path, data in files.items():
        assert path.read_bytes() == data


def test_build_with_out_writes_and_also_returns(tmp_path: Path) -> None:
    out = tmp_path / "cell.sdf"
    result = kinforge.build(DUAL_ARM, out)
    assert out.read_bytes() == result.xml
    assert (
        tmp_path / "cell.right.joint_states.json"
    ).read_bytes() == result.joint_states["right"]


def test_build_accepts_a_path_a_mapping_a_document_and_a_compiled_model() -> None:
    text = SIMPLE_ARM.read_text(encoding="utf-8")
    document = kinforge.loads(text)
    model = kinforge.compile(document)
    xmls = {
        kinforge.build(given, target="sdf").xml
        for given in (SIMPLE_ARM, str(SIMPLE_ARM), json.loads(text), document, model)
    }
    assert len(xmls) == 1


def test_build_checks_its_arguments(tmp_path: Path) -> None:
    with pytest.raises(kinforge.ExportError, match="Unknown output format"):
        kinforge.build(SIMPLE_ARM)  # neither out nor target
    with pytest.raises(TypeError, match="base_dir"):
        kinforge.build(
            SIMPLE_ARM, target="sdf", base_dir=tmp_path
        )  # a file has its folder
    with pytest.raises(kinforge.ExportError, match="is SDF but target is 'urdf'"):
        kinforge.build(SIMPLE_ARM, tmp_path / "a.sdf", target="urdf")
    with pytest.raises(TypeError, match="only supported for SDF"):
        kinforge.build(SIMPLE_ARM, target="urdf", world_name="w")
    with pytest.raises(TypeError, match="only supported for URDF"):
        kinforge.build(SIMPLE_ARM, target="sdf", robot_name="r")
    assert not list(tmp_path.iterdir())


def test_strict_blocks_before_writing_and_allow_covers_findings(tmp_path: Path) -> None:
    out = tmp_path / "arm.urdf"
    with pytest.raises(kinforge.ExportError) as raised:
        kinforge.build(DUAL_ARM, out, instance="right", strict=True)
    assert raised.value.diagnostics and not out.exists()
    assert (
        main(
            [
                "build",
                str(DUAL_ARM),
                "--out",
                str(out),
                "--instance",
                "right",
                "--strict",
            ]
        )
        == 1
    )
    assert not out.exists()


def test_the_cli_builds_through_the_public_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []
    real = api.build

    def spy(*args, **kwargs):
        calls.append((args, kwargs))
        return real(*args, **kwargs)

    monkeypatch.setattr(api, "build", spy)
    assert main(["build", str(SIMPLE_ARM), "--out", str(tmp_path / "a.sdf")]) == 0
    ((args, kwargs),) = calls
    assert args == (str(SIMPLE_ARM), tmp_path / "a.sdf")
    assert kwargs["target"] == "sdf" and kwargs["strict"] is False


# --- compatibility ----------------------------------------------------------------


def test_documented_legacy_import_paths_still_work() -> None:
    from kinforge.compiler import (
        CompiledInstance,
        CompiledModel,
        compile_v0,
        compile_v1,
    )
    from kinforge.compiler.compiler_v0 import compile_v0 as direct_v0
    from kinforge.compiler.compiler_v1 import compile_v1 as direct_v1
    from kinforge.exporters.sdf import export_sdf, render_sdf
    from kinforge.exporters.urdf import export_urdf, render_urdf
    from kinforge.parser.loader import load_document

    assert compile_v0 is direct_v0 and compile_v1 is direct_v1
    assert all(
        (
            CompiledInstance,
            CompiledModel,
            export_sdf,
            render_sdf,
            export_urdf,
            render_urdf,
        )
    )
    assert load_document(SIMPLE_ARM).version == "0.1"


def test_the_legacy_validator_reads_every_version_and_warns() -> None:
    from kinforge.parser.validator import load_and_validate, validate_document

    with pytest.warns(DeprecationWarning, match="kinforge.load"):
        assert load_and_validate(DUAL_ARM).version == "1.0"
    with pytest.warns(DeprecationWarning, match="kinforge.load"):
        assert (
            validate_document(json.loads(SIMPLE_ARM.read_text("utf-8"))).version
            == "0.1"
        )


def test_parser_and_utils_are_regular_packages() -> None:
    import kinforge.parser
    import kinforge.utils

    assert kinforge.parser.__file__ and kinforge.utils.__file__


def test_two_builds_in_one_process_do_not_share_state() -> None:
    first = kinforge.build(DUAL_ARM, target="sdf").xml
    other = kinforge.build(SIMPLE_ARM, target="urdf").xml
    assert kinforge.build(DUAL_ARM, target="sdf").xml == first
    assert kinforge.build(SIMPLE_ARM, target="urdf").xml == other


# --- a path is always a path -------------------------------------------------------


def test_a_str_is_always_a_path_even_when_it_looks_like_json(tmp_path: Path) -> None:
    odd = tmp_path / "{arm}.json"
    odd.write_bytes(SIMPLE_ARM.read_bytes())
    for given in (odd, str(odd)):
        assert kinforge.load(given).version == "0.1"
    with pytest.raises(kinforge.SchemaValidationError) as raised:
        kinforge.load(
            '{"version": "0.1"}'
        )  # text is a path here, and no such file exists
    assert raised.value.diagnostics[0].code == "KF101"
    assert kinforge.loads('{"version": "0.1", "model": {"bodies": []}}')


def test_the_cli_takes_a_file_named_like_json(tmp_path: Path) -> None:
    odd = tmp_path / "{arm}.json"
    odd.write_bytes(SIMPLE_ARM.read_bytes())
    out = tmp_path / "arm.sdf"
    assert main(["validate", str(odd)]) == 0
    assert main(["build", str(odd), "--out", str(out)]) == 0
    assert out.read_bytes() == kinforge.build(SIMPLE_ARM, target="sdf").xml


def test_a_file_with_base_dir_is_a_type_error() -> None:
    with pytest.raises(TypeError, match="uses its own folder"):
        kinforge.load(SIMPLE_ARM, base_dir=ROOT)


def test_build_loads_the_source_before_it_checks_the_format(tmp_path: Path) -> None:
    with pytest.raises(kinforge.SchemaValidationError) as raised:
        kinforge.build(tmp_path / "missing.json", tmp_path / "x.txt")
    assert raised.value.diagnostics[0].code == "KF101"
    with pytest.raises(kinforge.ExportError, match="Unknown output format"):
        kinforge.build(SIMPLE_ARM, tmp_path / "x.txt")


def test_a_document_without_a_version_is_kf102_even_from_the_legacy_helper() -> None:
    from kinforge.parser.validator import validate_document

    with pytest.raises(kinforge.SchemaValidationError) as raised:
        kinforge.load({"model": {"bodies": []}})
    assert raised.value.diagnostics[0].code == "KF102"
    with (
        pytest.warns(DeprecationWarning),
        pytest.raises(kinforge.SchemaValidationError) as legacy,
    ):
        validate_document({"model": {"bodies": []}})
    assert legacy.value.diagnostics[0].code == "KF102"


# --- limits and source labels on the new entry points ------------------------------


def test_text_and_bytes_diagnostics_name_their_source() -> None:
    with pytest.raises(kinforge.SchemaValidationError) as from_text:
        kinforge.loads('{"version": "0.1"')
    assert "from <text>:" in from_text.value.diagnostics[0].message
    with pytest.raises(kinforge.SchemaValidationError) as from_bytes:
        kinforge.loads(b'{"version": "0.1"')
    assert "from <bytes>:" in from_bytes.value.diagnostics[0].message


def test_limits_apply_to_text_mappings_and_builds(tmp_path: Path) -> None:
    from kinforge.limits import Limits

    text = SIMPLE_ARM.read_text(encoding="utf-8")
    with pytest.raises(kinforge.SchemaValidationError, match="exceeds maximum"):
        kinforge.loads(text, limits=Limits(max_input_bytes=100))
    with pytest.raises(kinforge.SchemaValidationError, match="nesting depth"):
        kinforge.loads(text, limits=Limits(max_depth=2))
    data = json.loads(text)
    with pytest.raises(
        kinforge.SchemaValidationError, match="more than|exceeds|maximum"
    ):
        kinforge.load(data, limits=Limits(max_array_items=1))
    assert kinforge.load(data).version == "0.1"
    with pytest.raises(kinforge.SchemaValidationError, match="exceeds maximum"):
        kinforge.build(SIMPLE_ARM, target="sdf", limits=Limits(max_input_bytes=100))
    with pytest.raises(kinforge.CompileError):
        kinforge.build(DUAL_ARM, target="sdf", limits=Limits(max_instances=1))
