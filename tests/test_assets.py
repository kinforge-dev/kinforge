"""Exercise asset classification, containment, and relocatable bundling."""

from dataclasses import FrozenInstanceError
from hashlib import sha256
from pathlib import Path

import pytest

from kinforge.assets import bundle_assets, resolve_assets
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
