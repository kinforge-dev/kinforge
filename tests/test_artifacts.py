"""Check canonical bytes and exercise failures during staging and publication."""

import hashlib
import json
import os
import subprocess  # nosec B404
import sys
from pathlib import Path

import pytest

from kinforge.cli import main
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.errors import ExportError
from kinforge.exporters import artifacts
from kinforge.exporters.sdf import export_sdf
from kinforge.exporters.urdf import export_urdf
from kinforge.parser.loader import load_document

ROOT = Path(__file__).parents[1]
CELL = ROOT / "examples/dual_arm.json"
ARM = ROOT / "examples/industrial_arm.json"


def digests(folder):
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()
    }


@pytest.mark.parametrize("fmt", ["sdf", "urdf"])
def test_fresh_processes(tmp_path, fmt):
    data = json.loads(CELL.read_text())
    data["instances"].reverse()
    data["assemblies"][0]["bodies"].reverse()
    for kind in ("bodies", "frames"):
        data["model"][kind].reverse()
    reordered = tmp_path / "other.json"
    reordered.write_text(json.dumps(data, sort_keys=True))
    results = []
    for seed, source in [("1", CELL), ("2", CELL), ("3", reordered)]:
        folder = tmp_path / seed
        # Execute only this interpreter with fixed CLI arguments and local fixtures.
        subprocess.run(  # nosec B603
            [
                sys.executable,
                "-m",
                "kinforge.cli",
                "build",
                str(source),
                "--out",
                str(folder / f"cell.{fmt}"),
                *(["--instance", "right"] if fmt == "urdf" else []),
            ],
            cwd=ROOT,
            env=dict(os.environ, PYTHONHASHSEED=seed),
            check=True,
        )
        results.append(digests(folder))
    assert len(results[0]) == (2 if fmt == "urdf" else 3)
    assert results[0] == results[1] == results[2]


@pytest.mark.parametrize("fmt", ["sdf", "urdf"])
def test_signed_zero_and_precision(tmp_path, fmt):
    data = json.loads(ARM.read_text())
    data["instances"][0]["initial_joints"] = {
        "joint_3_elbow_pitch": -0.0,
        "joint_2_shoulder_pitch": 0.12345678901234566,
    }
    data["model"]["joints"][0]["axis"] = [-0.0, 0, 1]
    source = tmp_path / "input.json"
    source.write_text(json.dumps(data))
    out = tmp_path / f"model.{fmt}"
    assert main(["build", str(source), "--out", str(out)]) == 0
    assert "-0.0 0.0 1.0" not in out.read_text()
    state = (tmp_path / "model.arm1.joint_states.json").read_text()
    assert "-0.0" not in state
    assert list(json.loads(state).values()) == [0.12345678901234566, 0.0]


@pytest.mark.parametrize("export", [export_urdf, export_sdf])
@pytest.mark.parametrize("step", ["serialize", "write", "replace"])
def test_public_export_failure(tmp_path, monkeypatch, export, step):
    output = tmp_path / "model.xml"
    output.write_bytes(b"sentinel")
    model = compile_v1(load_document(ARM))

    def fail(*args, **kwargs):
        raise OSError("injected failure")

    if step == "serialize":
        monkeypatch.setattr(artifacts, "tostring", fail)
    elif step == "write":
        monkeypatch.setattr(Path, "write_bytes", fail)
    else:
        monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(ExportError, match="injected failure"):
        export(model, str(output))
    assert output.read_bytes() == b"sentinel"
    assert list(tmp_path.iterdir()) == [output]


@pytest.mark.parametrize("step", ["json", "write", "second", "xml"])
def test_cli_preserves_whole_set(tmp_path, monkeypatch, step):
    out = tmp_path / "cell.sdf"
    out.write_bytes(b"existing xml")
    first = tmp_path / "cell.left_arm.joint_states.json"
    first.write_bytes(b"old state")
    second = tmp_path / "cell.right.joint_states.json"
    before = digests(tmp_path)
    replace = os.replace
    write = Path.write_bytes

    def fail_publish(src, dest):
        if (step == "second" and dest == second) or (step == "xml" and dest == out):
            raise OSError("publish failed")
        replace(src, dest)

    def partial_write(path, data):
        write(path, data[:3])
        raise OSError("staging failed")

    def fail_json(*args, **kwargs):
        raise ValueError("state serialization failed")

    if step == "json":
        monkeypatch.setattr(json, "dumps", fail_json)
    elif step == "write":
        monkeypatch.setattr(Path, "write_bytes", partial_write)
    else:
        monkeypatch.setattr(os, "replace", fail_publish)
    assert main(["build", str(CELL), "--out", str(out)]) == 1
    assert digests(tmp_path) == before


def test_invalid_sidecar_path_precedes_publication(tmp_path):
    out = tmp_path / "robot.sdf"
    out.write_text("sentinel")
    out.with_suffix(".arm1.joint_states.json").mkdir()
    assert main(["build", str(ARM), "--out", str(out)]) == 1
    assert out.read_text() == "sentinel"


def test_refuse_input_replacement_and_symlinks(tmp_path):
    source = tmp_path / "arm.json"
    source.write_bytes(ARM.read_bytes())
    alias = tmp_path / "other.sdf"
    alias.symlink_to(source)
    for out in (source, alias):
        assert main(["build", str(source), "--format", "sdf", "--out", str(out)]) == 1
    assert source.read_bytes() == ARM.read_bytes()
    assert alias.is_symlink()


def test_invalid_xml_before_publish(tmp_path):
    out = tmp_path / "robot.urdf"
    model = compile_v1(load_document(ARM))
    with pytest.raises(ExportError, match="serialize XML"):
        export_urdf(model, str(out), robot_name="bad\x01name")
    assert not out.exists()


def test_rollback_failure_retains_original(tmp_path, monkeypatch):
    existing = tmp_path / "original.json"
    existing.write_bytes(b"sentinel")
    replace = os.replace

    def fail_after_first(src, dest):
        if src.name != "new-0":
            raise OSError("disk unavailable")
        replace(src, dest)

    monkeypatch.setattr(os, "replace", fail_after_first)
    with pytest.raises(ExportError, match="Recover backups") as exc:
        artifacts.write_artifacts({existing: b"changed", tmp_path / "out.xml": b"new"})
    (backup,) = tmp_path.glob(".kinforge-*/old/original.json")
    assert str(backup.parent) in str(exc.value)
    assert backup.read_bytes() == b"sentinel"
