"""Exercise asset classification, containment, and relocatable bundling."""

import json
import os
from dataclasses import FrozenInstanceError
from hashlib import sha256
from pathlib import Path

import pytest
from defusedxml.ElementTree import parse

from kinforge.assets import bundle_assets, resolve_assets
from kinforge.cli import main
from kinforge.compiler.compiled import CompiledInstance, CompiledModel
from kinforge.errors import ExportError
from kinforge.model.body import Body, Geometry


def _model(*uris: str) -> CompiledModel:
    bodies = {
        f"body{i}": Body(f"body{i}", collision=Geometry("mesh", uri=uri))
        for i, uri in enumerate(uris)
    }
    return CompiledModel(bodies, {}, {}, {})


def test_local_metadata_and_authored_pointer(tmp_path: Path) -> None:
    mesh = tmp_path / "męsh part.stl"
    data = b"solid test\nendsolid test\n"
    mesh.write_bytes(data)
    model = _model("męsh%20part.stl", mesh.as_uri())
    model.instances["demo"] = CompiledInstance(
        "demo", None, "body0", sources={"bodies/body0": "/model/bodies/7"}
    )

    records, diagnostics = resolve_assets(model, tmp_path / "model.json")
    assert diagnostics == ()
    assert [record.kind for record in records] == ["relative", "file"]
    assert records[0].pointer == "/model/bodies/7/collision/uri"
    for record in records:
        assert record.resolved_path == mesh.resolve()
        assert record.exists is True
        assert record.size == len(data)
        assert record.sha256 == sha256(data).hexdigest()
    with pytest.raises(FrozenInstanceError):
        records[0].size = 0


def test_traversal_and_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    outside = tmp_path / "outside.stl"
    outside.write_bytes(b"outside")
    (root / "link.stl").symlink_to(outside)
    model = _model("../outside.stl", "link.stl", "%2e%2e/outside.stl", outside.as_uri())
    records, diagnostics = resolve_assets(model, root / "model.json")
    assert [item.code for item in diagnostics] == ["KF107"] * 4
    assert all(item.resolved_path is None and item.sha256 is None for item in records)
    with pytest.raises(ExportError, match="unresolved mesh"):
        bundle_assets(records, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_missing_and_external_uris(tmp_path: Path) -> None:
    outside = tmp_path / "absolute.stl"
    outside.write_bytes(b"absolute")
    model = _model(
        "missing.stl",
        str(outside),
        "package://parts/mesh.stl",
        "https://example.invalid/mesh.stl",
        "http://example.invalid/mesh.stl",
        "file://server/mesh.stl",
        "ftp://example.invalid/mesh.stl",
    )
    records, diagnostics = resolve_assets(model, tmp_path / "model.json")
    assert records[0].exists is False
    assert records[0].resolved_path == (tmp_path / "missing.stl").resolve()
    assert records[0].sha256 is None
    assert [record.kind for record in records[1:]] == [
        "absolute",
        "package",
        "remote",
        "remote",
        "unsupported",
        "unsupported",
    ]
    assert all(record.exists is None for record in records[1:])
    assert [issue.code for issue in diagnostics] == ["KF106", "KF108", *["KF109"] * 5]
    assert bundle_assets(records[1:], tmp_path / "out") == {}
    assert not (tmp_path / "out").exists()


def test_bundle_preserves_duplicate_names_and_survives_relocation(
    tmp_path: Path,
) -> None:
    inputs = tmp_path / "inputs"
    payloads = {"left/part.stl": b"left", "right/part.stl": b"right"}
    for uri, data in payloads.items():
        path = inputs / uri
        path.parent.mkdir(parents=True)
        path.write_bytes(data)
    records, diagnostics = resolve_assets(
        _model(*payloads, *payloads), inputs / "model.json"
    )
    assert diagnostics == ()
    output = tmp_path / "output"
    rewritten = bundle_assets(records, output)
    assert set(rewritten) == set(payloads)
    assert len(set(rewritten.values())) == 2
    moved = output.rename(tmp_path / "moved")
    for uri, relative in rewritten.items():
        assert Path(relative).parent == Path("assets")
        assert (moved / relative).read_bytes() == payloads[uri]


def test_bundle_detects_changed_content_before_writing(tmp_path: Path) -> None:
    mesh = tmp_path / "mesh.stl"
    mesh.write_bytes(b"original")
    records, _ = resolve_assets(_model("mesh.stl"), tmp_path / "model.json")
    mesh.write_bytes(b"changed!")
    with pytest.raises(ExportError, match="changed since resolution"):
        bundle_assets(records, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_bundle_refuses_symlinked_output_directory(tmp_path: Path) -> None:
    (tmp_path / "mesh.stl").write_bytes(b"mesh")
    records, _ = resolve_assets(_model("mesh.stl"), tmp_path / "model.json")
    output = tmp_path / "out"
    output.mkdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (output / "assets").symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(ExportError, match="output directory is a symlink"):
        bundle_assets(records, output)
    assert not list(elsewhere.iterdir())


def _build_input(path: Path, visual: str, collision: str) -> Path:
    example = Path(__file__).resolve().parents[1] / "examples" / "dual_arm.json"
    document = json.loads(example.read_text(encoding="utf-8"))
    body = document["model"]["bodies"][1]
    body["visual"] = {"type": "mesh", "uri": visual}
    body["collision"] = {"type": "mesh", "uri": collision}
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


@pytest.mark.parametrize("target", ["sdf", "urdf"])
def test_build_bundle_relocates_xml_and_unicode_meshes(
    tmp_path: Path, target: str
) -> None:
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    left, right = (inputs / "left", tmp_path / "right")
    payloads = {
        "left/pièce.stl": (left, b"solid left\nendsolid left\n"),
        "package://parts/pièce.stl": (right, b"solid right\nendsolid right\n"),
    }
    for folder, data in payloads.values():
        folder.mkdir()
        (folder / "pièce.stl").write_bytes(data)
    source = _build_input(inputs / "arm.json", *payloads)
    publish = tmp_path / "publish"
    output = publish / "models" / f"arm.{target}"
    bundle = publish / "resources"
    options = ["--instance", "left_arm"] if target == "urdf" else []
    assert (
        main(
            [
                "build",
                str(source),
                "--out",
                str(output),
                "--bundle",
                str(bundle),
                "--package",
                f"unused={inputs}",
                "--package",
                f"parts={right}",
                *options,
            ]
        )
        == 0
    )

    moved = publish.rename(tmp_path / "relocated")
    manifest_path = moved / "resources" / "assets.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest == [
        {
            "uri": uri,
            "sha256": sha256(data).hexdigest(),
            "path": f"assets/{sha256(data).hexdigest()}-pièce.stl",
            "license": None,
        }
        for uri, (_, data) in sorted(payloads.items())
    ]
    moved_xml = moved / "models" / output.name
    references = {
        mesh.get("filename") if target == "urdf" else mesh.findtext("uri")
        for mesh in parse(moved_xml).iter("mesh")
    }
    assert references == {f"../resources/{entry['path']}" for entry in manifest}
    assert {(moved_xml.parent / ref).read_bytes() for ref in references} == {
        data for _, data in payloads.values()
    }


@pytest.mark.parametrize(
    ("uri", "code"),
    [
        ("missing.stl", "KF106"),
        ("package://parts/no-root.stl", "KF109"),
    ],
)
def test_build_warns_by_default_and_checks_before_strict_write(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture,
    uri: str,
    code: str,
) -> None:
    source = _build_input(tmp_path / "arm.json", uri, uri)
    output = tmp_path / "arm.sdf"
    args = ["build", str(source), "--out", str(output)]
    assert main([*args, "--strict"]) == 1
    assert f"error {code} /model/bodies/1/visual/uri" in capsys.readouterr().err
    assert not output.exists()
    if code == "KF106":
        bundle = tmp_path / "bundle"
        assert main([*args, "--bundle", str(bundle)]) == 1
        assert not bundle.exists()
        assert not output.exists()
    assert main(args) == 0
    assert f"warning {code} /model/bodies/1/visual/uri" in caplog.text
    assert parse(output).findtext(".//visual/geometry/mesh/uri") == uri


def test_package_paths_cannot_escape_root(tmp_path: Path) -> None:
    root = tmp_path / "parts"
    root.mkdir()
    outside = tmp_path / "outside.stl"
    outside.write_bytes(b"solid outside\nendsolid outside\n")
    (root / "link.stl").symlink_to(outside)
    uris = (
        "package://parts/%2e%2e/outside.stl",
        "package://parts/link.stl",
        "package://parts/%2Foutside.stl",
    )
    records, diagnostics = resolve_assets(
        _model(*uris), tmp_path / "arm.json", packages={"parts": root}
    )
    assert [item.code for item in diagnostics] == ["KF107"] * len(uris)
    assert all(record.resolved_path is None for record in records)


def test_bundle_rolls_back_when_xml_publication_fails(
    tmp_path: Path, monkeypatch
) -> None:
    source = _build_input(tmp_path / "arm.json", "mesh.stl", "mesh.stl")
    (tmp_path / "mesh.stl").write_bytes(b"solid mesh\nendsolid mesh\n")
    output = tmp_path / "arm.sdf"
    bundle = tmp_path / "bundle"
    replace = os.replace

    def fail_xml(src: Path, dest: Path) -> None:
        if dest == output:
            raise OSError("XML publication failed")
        replace(src, dest)

    monkeypatch.setattr(os, "replace", fail_xml)
    assert (
        main(["build", str(source), "--out", str(output), "--bundle", str(bundle)]) == 1
    )
    assert not bundle.exists()
    assert not output.exists()
    assert not list(tmp_path.glob("*.joint_states.json"))
