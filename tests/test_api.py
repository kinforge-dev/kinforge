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
        assert kinforge.build(source, output, instance=instance) is None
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
