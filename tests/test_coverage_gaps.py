"""Focused error-path and edge-case tests for the five lowest-branch-coverage modules."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from kinforge import cli
from kinforge.cli import main
from kinforge.errors import ExportError, KinforgeError, SchemaValidationError
from kinforge.forge import build as forge_build
from kinforge.forge import builtins
from kinforge.forge import mesh as forge_mesh
from kinforge.forge.mesh import MeshSupportMissing, _dae_unit, load_mesh
from kinforge.importers.sdf_world import read_sdf_file
from kinforge.review.diff import Change, DiffResult
from kinforge.review.impact import Delta, Impact, ImpactResult
from kinforge.review.report import render_json, render_markdown, render_text

ROOT = Path(__file__).resolve().parents[1]
SIMPLE_ARM = ROOT / "examples" / "simple_arm.json"
DUAL_ARM = ROOT / "examples" / "dual_arm.json"
MOVED_ARM = ROOT / "tests" / "fixtures" / "dual_arm_moved.json"
BROKEN_ARM = ROOT / "tests" / "fixtures" / "dual_arm_broken.json"
IMPLICIT = ROOT / "tests" / "fixtures" / "implicit.json"
PASSING_SUITE = ROOT / "tests" / "fixtures" / "model_tests" / "dual_arm.tests.json"
FAILING_SUITE = ROOT / "tests" / "fixtures" / "model_tests" / "moved_fails.tests.json"
MALFORMED_SUITE = ROOT / "tests" / "fixtures" / "model_tests" / "malformed.tests.json"


def _cube(
    side: float = 1.0, center: tuple[float, float, float] = (0.0, 0.0, 0.0)
) -> list[tuple[tuple[float, float, float], ...]]:
    half = side / 2.0
    verts = [
        (center[0] + sx * half, center[1] + sy * half, center[2] + sz * half)
        for sx in (-1, 1)
        for sy in (-1, 1)
        for sz in (-1, 1)
    ]
    faces = (
        (0, 1, 3),
        (0, 3, 2),
        (4, 6, 7),
        (4, 7, 5),
        (0, 4, 5),
        (0, 5, 1),
        (2, 3, 7),
        (2, 7, 6),
        (0, 2, 6),
        (0, 6, 4),
        (1, 5, 7),
        (1, 7, 3),
    )
    return [(verts[a], verts[b], verts[c]) for a, b, c in faces]


# ===========================================================================
# 1. kinforge/forge/mesh.py
# ===========================================================================


class _FakeIndexed:
    def __init__(self, rows: list[list[list[float]]]) -> None:
        self._rows = rows

    def tolist(self) -> list[list[list[float]]]:
        return self._rows


class _FakeVertices:
    def __init__(self, points: list[tuple[float, float, float]]) -> None:
        self._points = points

    def __getitem__(self, faces: list[tuple[int, int, int]]) -> _FakeIndexed:
        return _FakeIndexed([[list(self._points[i]) for i in face] for face in faces])


@pytest.mark.parametrize(
    "raw,expected",
    [
        (b"<unclosed", 1.0),
        (b'<!DOCTYPE x [<!ENTITY a "b">]><COLLADA/>', 1.0),
        (
            b'<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema">'
            b"<asset><up_axis>Z_UP</up_axis></asset></COLLADA>",
            1.0,
        ),
        (b"<COLLADA><asset><unit/></asset></COLLADA>", 1.0),
        (b'<COLLADA><asset><unit meter="0.0254"/></asset></COLLADA>', 0.0254),
        (b'<COLLADA><asset><unit meter="inches"/></asset></COLLADA>', 1.0),
        (b'<COLLADA><asset><unit meter="0"/></asset></COLLADA>', 1.0),
        (b'<COLLADA><asset><unit meter="-0.001"/></asset></COLLADA>', 1.0),
        (b'<COLLADA><asset><unit meter="nan"/></asset></COLLADA>', 1.0),
        (b'<COLLADA><asset><unit meter="inf"/></asset></COLLADA>', 1.0),
    ],
)
def test_dae_unit_extracts_valid_positive_scale_or_defaults_to_one(
    raw: bytes, expected: float
) -> None:
    """_dae_unit ignores malformed XML and invalid meter attributes safely."""
    assert _dae_unit(raw) == pytest.approx(expected)


def test_load_mesh_rejects_oversized_obj_before_invoking_trimesh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Files exceeding MAX_BYTES fail with KF101 without calling trimesh.load."""
    called = False

    def fail_if_called(*args: Any, **kwargs: Any) -> Any:
        nonlocal called
        called = True
        raise AssertionError("trimesh.load should not be called")

    monkeypatch.setitem(sys.modules, "trimesh", SimpleNamespace(load=fail_if_called))
    monkeypatch.setattr(forge_mesh, "MAX_BYTES", 16)
    huge = tmp_path / "huge.obj"
    huge.write_bytes(b"v 0 0 0\n" * 5)
    with pytest.raises(SchemaValidationError) as exc:
        load_mesh(huge)
    assert not called
    assert exc.value.diagnostics[0].code == "KF101"
    assert "larger than 16 bytes" in exc.value.diagnostics[0].message


def test_load_mesh_translates_pycollada_import_error_and_reader_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Missing pycollada raises MeshSupportMissing; corrupt files raise KF101."""
    dae = tmp_path / "part.dae"
    dae.write_text("<COLLADA/>", encoding="utf-8")

    def missing_collada(*args: Any, **kwargs: Any) -> Any:
        raise ImportError("No module named 'collada'")

    monkeypatch.setitem(sys.modules, "trimesh", SimpleNamespace(load=missing_collada))
    with pytest.raises(MeshSupportMissing, match="kinforge\\[mesh\\]"):
        load_mesh(dae)

    def broken_reader(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("corrupt face index")

    monkeypatch.setitem(sys.modules, "trimesh", SimpleNamespace(load=broken_reader))
    with pytest.raises(SchemaValidationError) as exc:
        load_mesh(dae)
    assert exc.value.diagnostics[0].code == "KF101"
    assert (
        "Cannot read part.dae: corrupt face index" in exc.value.diagnostics[0].message
    )


def test_load_mesh_enforces_nonempty_and_max_triangle_bounds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Meshes with 0 faces or more than MAX_TRIANGLES faces fail with KF101."""
    obj = tmp_path / "cloud.obj"
    obj.write_text("v 0 0 0\n", encoding="utf-8")

    monkeypatch.setitem(
        sys.modules,
        "trimesh",
        SimpleNamespace(load=lambda *a, **kw: SimpleNamespace(vertices=[], faces=[])),
    )
    with pytest.raises(SchemaValidationError, match="no triangles") as empty_exc:
        load_mesh(obj)
    assert empty_exc.value.diagnostics[0].code == "KF101"

    monkeypatch.setattr(forge_mesh, "MAX_TRIANGLES", 2)
    three_faces = [(0, 1, 2), (0, 2, 3), (1, 2, 3)]
    verts = _FakeVertices(
        [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]
    )
    monkeypatch.setitem(
        sys.modules,
        "trimesh",
        SimpleNamespace(
            load=lambda *a, **kw: SimpleNamespace(vertices=verts, faces=three_faces)
        ),
    )
    with pytest.raises(SchemaValidationError, match="3 triangles exceed the 2 limit"):
        load_mesh(obj)


def test_load_mesh_applies_collada_unit_only_to_dae_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DAE files preserve <unit meter=...>; OBJ files always keep file_unit == 1.0."""
    verts = _FakeVertices([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)])
    faces = [(0, 1, 2)]
    monkeypatch.setitem(
        sys.modules,
        "trimesh",
        SimpleNamespace(
            load=lambda *a, **kw: SimpleNamespace(vertices=verts, faces=faces)
        ),
    )
    xml = b'<COLLADA><asset><unit meter="0.001"/></asset></COLLADA>'
    dae = tmp_path / "part.DAE"
    dae.write_bytes(xml)
    obj = tmp_path / "part.obj"
    obj.write_bytes(xml)

    loaded_dae = load_mesh(dae)
    loaded_obj = load_mesh(obj)
    assert loaded_dae.file_unit == pytest.approx(0.001)
    assert loaded_obj.file_unit == pytest.approx(1.0)
    assert loaded_dae.triangles == [((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))]


# ===========================================================================
# 2. kinforge/forge/build.py
# ===========================================================================


def test_forge_build_model_rejects_flat_mesh_and_conflicting_mass_options(
    tmp_path: Path,
) -> None:
    """Flat triangle soup raises KF101; passing both mass and density raises ValueError."""
    flat_tri: list[Any] = [((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))]
    with pytest.raises(ExportError) as exc:
        forge_build.build_model(
            flat_tri,
            name="flat",
            mesh_name="flat.stl",
            factor=1.0,
            mass=1.0,
            density=None,
            collision="mesh",
        )
    assert exc.value.diagnostics[0].code == "KF101"

    with pytest.raises(ValueError, match="not both"):
        forge_build.plan(
            _cube(),
            b"stl",
            out=tmp_path / "part.urdf",
            name="part",
            mesh_name="part.stl",
            fmt="urdf",
            units="m",
            scale=1.0,
            mass=1.0,
            density=1000.0,
            collision="mesh",
            strict=False,
        )


def test_forge_build_model_falls_back_when_integrated_inertia_is_unphysical() -> None:
    """A closed multi-shell mesh with unphysical integrated inertia falls back to KF113."""
    outer = _cube(2.0, center=(0.0, 0.0, 0.0))
    inverted_cavity_outside = [
        (a, c, b) for a, b, c in _cube(1.0, center=(0.0, 10.0, 0.0))
    ]
    model, mass, notes = forge_build.build_model(
        outer + inverted_cavity_outside,  # type: ignore[arg-type]
        name="shell",
        mesh_name="shell.stl",
        factor=1.0,
        mass=5.0,
        density=None,
        collision="mesh",
    )
    assert mass == pytest.approx(5.0)
    assert any(
        n.code == "KF113" and "integrated inertia is not physical" in n.message
        for n in notes
    )
    body = model.bodies["shell"]
    assert body.inertial is not None
    body.inertial.validate()


def test_forge_check_output_detects_tampered_urdf_sdf_and_mesh_bytes(
    tmp_path: Path,
) -> None:
    """check_output catches inertial drift, wrong SDF link/mass XML, and mesh tampering."""
    triangles = builtins.triangles("cube")
    stl_bytes = builtins.stl_bytes("cube")

    urdf_forged = forge_build.plan(
        triangles,
        stl_bytes,
        out=tmp_path / "cube.urdf",
        name="cube",
        mesh_name="cube.stl",
        fmt="urdf",
        units="m",
        scale=1.0,
        mass=6.0,
        density=None,
        collision="mesh",
        strict=True,
    )
    urdf_dir = tmp_path / "check_urdf"
    (urdf_dir / "meshes").mkdir(parents=True)
    (urdf_dir / "meshes" / "cube.stl").write_bytes(stl_bytes)
    (urdf_dir / "cube.urdf").write_bytes(
        urdf_forged.files[tmp_path / "cube.urdf"].replace(
            b'value="6.0"', b'value="9.0"'
        )
    )
    with pytest.raises(ExportError, match="output inertial differs"):
        forge_build.check_output(urdf_forged, "urdf", urdf_dir)

    (urdf_dir / "cube.urdf").write_bytes(urdf_forged.files[tmp_path / "cube.urdf"])
    (urdf_dir / "meshes" / "cube.stl").write_bytes(b"corrupted")
    with pytest.raises(ExportError, match="does not match the copied file"):
        forge_build.check_output(urdf_forged, "urdf", urdf_dir)

    (urdf_dir / "meshes" / "cube.stl").unlink()
    with pytest.raises(ExportError) as missing_exc:
        forge_build.check_output(urdf_forged, "urdf", urdf_dir)
    assert missing_exc.value.diagnostics


def test_forge_check_output_detects_corrupted_sdf_links_and_mass(
    tmp_path: Path,
) -> None:
    """check_output rejects SDF outputs with wrong link counts or altered mass."""
    sdf_forged = forge_build.plan(
        builtins.triangles("cube"),
        builtins.stl_bytes("cube"),
        out=tmp_path / "cube.sdf",
        name="cube",
        mesh_name="cube.stl",
        fmt="sdf",
        units="m",
        scale=1.0,
        mass=6.0,
        density=None,
        collision="mesh",
        strict=True,
    )
    sdf_dir = tmp_path / "check_sdf"
    (sdf_dir / "meshes").mkdir(parents=True)
    (sdf_dir / "meshes" / "cube.stl").write_bytes(builtins.stl_bytes("cube"))

    (sdf_dir / "cube.sdf").write_text(
        "<sdf version='1.8'><model name='cube'/></sdf>", encoding="utf-8"
    )
    with pytest.raises(ExportError, match="0 links; expected one"):
        forge_build.check_output(sdf_forged, "sdf", sdf_dir)

    (sdf_dir / "cube.sdf").write_bytes(
        sdf_forged.files[tmp_path / "cube.sdf"].replace(
            b"<mass>6.0</mass>", b"<mass>99.0</mass>"
        )
    )
    with pytest.raises(ExportError, match="SDF mass differs"):
        forge_build.check_output(sdf_forged, "sdf", sdf_dir)


# ===========================================================================
# 3. kinforge/review/report.py
# ===========================================================================


def test_report_formats_none_digests_state_motion_and_truncation() -> None:
    """Text and Markdown shorten SHA-256 digests, show state deltas, and omit empty groups."""
    digest_a = "a" * 64
    digest_b = "b" * 64
    changes = (
        Change("body", "base", "change", "mass", None, 2.5, "kg", "/m", "/m"),
        Change(
            "external",
            "crate",
            "change",
            "sha256",
            digest_a,
            digest_b,
            None,
            "/e",
            "/e",
        ),
        Change("joint", "j1", "change", "type", "revolute", "fixed", None, "/j", "/j"),
    )
    impacts = (
        Impact(
            entity="left/tool0",
            entity_kind="frame",
            instance="left",
            status="moved",
            causes=("joint/j1#change",),
            geometry=Delta((0.1, 0.0, 0.0), 0.0),
            state=Delta((0.0, 0.2, 0.0), 0.5),
        ),
        Impact(
            entity="right/base",
            entity_kind="body",
            instance="right",
            status="added",
            causes=(),
        ),
    )
    diff = DiffResult(changes)
    impact = ImpactResult(impacts=impacts)

    # limit=4 keeps 3 direct changes + 1 impact in "left", omitting "right" completely.
    text = render_text(diff, impact, units="mm", limit=4)
    assert "mass: - -> 2.5 kg" in text
    assert f"sha256: {'a' * 12} -> {'b' * 12}" in text
    assert digest_a not in text
    assert "type: revolute -> fixed" in text
    assert "state (0, 200, 0) mm, 0.5 rad" in text
    assert "right:" not in text
    assert "... 1 more row(s) omitted" in text

    md = render_markdown(diff, impact, units="mm", limit=4)
    assert f"{'a' * 12} -\\> {'b' * 12}" in md
    assert "(0, 200, 0) mm, 0.5 rad" in md
    assert "Derived motion: right" not in md
    assert "... 1 more row(s) omitted" in md

    full_md = render_markdown(diff, impact, limit=None)
    assert "| right/base | added | - | - | no cause |" in full_md
    full_text = render_text(diff, impact, limit=None)
    assert "right/base added  <- no cause" in full_text

    parsed = json.loads(render_json(diff, impact))
    assert parsed["diff"]["changes"][1]["before"] == digest_a


# ===========================================================================
# 4. kinforge/importers/sdf_world.py
# ===========================================================================


def test_read_sdf_file_handles_single_model_and_rejects_invalid_structures(
    tmp_path: Path,
) -> None:
    """read_sdf_file reads standalone <model> files and rejects structural SDF errors."""
    model_file = tmp_path / "single.sdf"
    model_file.write_text(
        "<sdf version='1.8'><model name='solo'><pose>1 2 3 0 0 0.5</pose>"
        "<link name='base'/></model></sdf>",
        encoding="utf-8",
    )
    info = read_sdf_file(model_file)
    assert info.kind == "model"
    assert len(info.placements) == 1
    assert info.placements[0].name == "solo"
    assert info.placements[0].pose == ((1.0, 2.0, 3.0), (0.0, 0.0, 0.5))

    for bad_xml, match in (
        (
            "<sdf version='1.8'><world name='w'/><light name='sun'/></sdf>",
            "exactly one",
        ),
        ("<sdf version='1.8'><world name='w'><model/></world></sdf>", "no name"),
        (
            "<sdf version='1.8'><world name='w'>"
            "<model name='dup'/><model name='dup'/></world></sdf>",
            "two placements are named 'dup'",
        ),
    ):
        bad_path = tmp_path / "bad.sdf"
        bad_path.write_text(bad_xml, encoding="utf-8")
        with pytest.raises(SchemaValidationError, match=match) as exc:
            read_sdf_file(bad_path)
        assert exc.value.diagnostics[0].code == "KF117"


def test_read_sdf_file_inherits_included_model_pose_and_tolerates_nonnumeric_pose(
    tmp_path: Path,
) -> None:
    """An <include> without <pose> inherits the model's pose; bad pose numbers stay raw text."""
    models_dir = tmp_path / "models"
    models_dir.mkdir()
    (models_dir / "crate.sdf").write_text(
        "<sdf version='1.8'><model name='crate'><pose>0 0 0.5 0 0 0</pose>"
        "<link name='box'/></model></sdf>",
        encoding="utf-8",
    )
    world_file = tmp_path / "world.sdf"
    world_file.write_text(
        "<sdf version='1.8'><world name='w'>"
        "<include><uri>models/crate.sdf</uri></include>"
        "<model name='post'><pose>1 2 nope 0 0 0</pose><link name='l'/></model>"
        "</world></sdf>",
        encoding="utf-8",
    )
    info = read_sdf_file(world_file)
    by_name = {p.name: p for p in info.placements}
    assert by_name["crate"].pose == ((0.0, 0.0, 0.5), (0.0, 0.0, 0.0))
    assert by_name["post"].pose is None
    assert by_name["post"].pose_text == "1 2 nope 0 0 0"


# ===========================================================================
# 5. kinforge/cli.py
# ===========================================================================


def test_cli_validate_and_check_json_error_outputs(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """validate and check emit machine-readable JSON diagnostics on stdout when invalid."""
    assert main(["validate", str(DUAL_ARM), "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == []

    assert main(["validate", str(BROKEN_ARM), "--format", "json"]) == 1
    val_out, val_err = capsys.readouterr()
    assert json.loads(val_out)[0]["code"] == "KF201"
    assert "KF201" in val_err

    assert main(["check", str(BROKEN_ARM), "--target", "urdf", "--format", "json"]) == 1
    chk_out, _ = capsys.readouterr()
    assert json.loads(chk_out)[0]["code"] == "KF201"

    assert main(["check", str(BROKEN_ARM), "--target", "urdf", "--format", "text"]) == 1
    txt_out, txt_err = capsys.readouterr()
    assert txt_out == "" and "KF201" in txt_err


def test_cli_inspect_set_parsing_and_partial_urdf_warnings(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """inspect rejects malformed --set pairs and routes partial-URDF warnings to stderr."""
    for bad_set in ("shoulder", "=0.5", "shoulder=abc"):
        with pytest.raises(SystemExit) as exc:
            main(["inspect", str(SIMPLE_ARM), "--set", bad_set])
        assert exc.value.code == 2
    capsys.readouterr()

    assert (
        main(["inspect", str(SIMPLE_ARM), "--set", "shoulder=0.25", "--format", "json"])
        == 0
    )
    inspected = json.loads(capsys.readouterr().out)
    assert inspected["joints"][0]["position"] == pytest.approx(0.25)

    continuous_urdf = tmp_path / "continuous.urdf"
    continuous_urdf.write_text(
        "<robot name='r'><link name='a'><inertial><mass value='1'/>"
        "<inertia ixx='1' iyy='1' izz='1' ixy='0' ixz='0' iyz='0'/></inertial></link>"
        "<link name='b'><inertial><mass value='1'/>"
        "<inertia ixx='1' iyy='1' izz='1' ixy='0' ixz='0' iyz='0'/></inertial></link>"
        "<joint name='j' type='continuous'><parent link='a'/><child link='b'/></joint>"
        "</robot>",
        encoding="utf-8",
    )
    assert (
        main(["inspect", str(continuous_urdf), "--allow-partial", "--format", "json"])
        == 0
    )
    out, err = capsys.readouterr()
    assert len(json.loads(out)["bodies"]) == 2
    assert "continuous" in err

    floating_urdf = tmp_path / "floating.urdf"
    floating_urdf.write_text(
        "<robot name='r'><link name='a'/><link name='b'/>"
        "<joint name='j' type='floating'><parent link='a'/><child link='b'/></joint>"
        "</robot>",
        encoding="utf-8",
    )
    assert (
        main(["inspect", str(floating_urdf), "--allow-partial", "--format", "json"])
        == 1
    )
    _, float_err = capsys.readouterr()
    assert "floating" in float_err and "KF208" in float_err


def test_cli_example_list_copy_and_unknown_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """example lists packaged examples, copies a named example, and exits 2 on unknown names."""
    assert main(["example"]) == 0
    listing = capsys.readouterr().out
    assert "simple_arm" in listing

    assert main(["example", "nonexistent_example", "--out", str(tmp_path)]) == 2
    assert "unknown example" in capsys.readouterr().err

    dest = tmp_path / "copied"
    assert main(["example", "simple_arm", "--out", str(dest)]) == 0
    assert "Wrote" in capsys.readouterr().out
    assert (dest / "simple_arm.json").is_file()


def test_cli_diff_test_and_view_edge_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """diff checks format mismatches/--out/URDFs; test writes reports; view handles HTML."""
    for bad_tol in ("abc", "-1", "nan"):
        with pytest.raises(SystemExit) as tol_exc:
            main(["diff", str(DUAL_ARM), str(MOVED_ARM), "--length-tol", bad_tol])
        assert tol_exc.value.code == 2
    capsys.readouterr()

    urdf_a = tmp_path / "a.urdf"
    urdf_b = tmp_path / "b.urdf"
    assert main(["build", str(SIMPLE_ARM), "--out", str(urdf_a)]) == 0
    urdf_b.write_bytes(urdf_a.read_bytes())
    capsys.readouterr()

    assert main(["diff", str(urdf_a), str(SIMPLE_ARM)]) == 2
    assert "same format" in capsys.readouterr().err

    report_md = tmp_path / "diff.md"
    assert (
        main(
            [
                "diff",
                str(DUAL_ARM),
                str(MOVED_ARM),
                "--from",
                "json",
                "--format",
                "markdown",
                "--out",
                str(report_md),
            ]
        )
        == 4
    )
    assert report_md.is_file() and "Kinforge diff" in report_md.read_text(
        encoding="utf-8"
    )
    capsys.readouterr()

    assert main(["diff", str(urdf_a), str(urdf_b)]) == 0
    capsys.readouterr()

    junit_out = tmp_path / "junit.xml"
    json_out = tmp_path / "report.json"
    assert (
        main(
            [
                "test",
                str(PASSING_SUITE),
                str(FAILING_SUITE),
                "--junit",
                str(junit_out),
                "--json",
                str(json_out),
            ]
        )
        == 5
    )
    assert junit_out.is_file() and json_out.is_file()
    assert main(["test", str(PASSING_SUITE)]) == 0
    assert main(["test", str(MALFORMED_SUITE)]) == 1
    empty_dir = tmp_path / "no_suites"
    empty_dir.mkdir()
    assert main(["test", str(empty_dir)]) == 6
    assert main(["test", str(empty_dir), "--allow-empty"]) == 0
    capsys.readouterr()

    with pytest.raises(SystemExit) as scale_exc:
        main(
            [
                "forge",
                "--builtin",
                "cube",
                "--out",
                str(tmp_path / "s.urdf"),
                "--scale",
                "abc",
            ]
        )
    assert scale_exc.value.code == 2
    assert main(["view", str(SIMPLE_ARM), "--package", "bad_spec"]) == 2
    assert "--package" in capsys.readouterr().err

    from kinforge.viewer import viser_app

    html_out = tmp_path / "scene.html"
    monkeypatch.setattr(
        viser_app,
        "export_html",
        lambda model, out, resolver=None: Path(out).write_text(
            "<html/>", encoding="utf-8"
        ),
    )
    monkeypatch.setattr(viser_app, "serve", lambda *a, **kw: None)
    assert main(["view", str(urdf_a), "--html", str(html_out)]) == 0
    assert html_out.is_file()
    partial_urdf = tmp_path / "partial_view.urdf"
    partial_urdf.write_text(
        "<robot name='r'><link name='a'/><gazebo reference='a'/></robot>",
        encoding="utf-8",
    )
    assert main(["view", str(partial_urdf)]) == 0
    assert (
        main(
            [
                "forge",
                "--builtin",
                "cube",
                "--out",
                str(tmp_path / "f.urdf"),
                "--mass",
                "1",
                "--view",
            ]
        )
        == 0
    )
    capsys.readouterr()


def test_cli_migrate_lint_completion_and_debug_in_process(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """In-process migrate, lint, completion, and --debug paths preserve exit contracts."""
    v0 = tmp_path / "v0.json"
    v0.write_bytes(SIMPLE_ARM.read_bytes())

    assert main(["migrate", str(v0), "--check"]) == 1
    assert "/version" in capsys.readouterr().err

    assert main(["migrate", str(v0)]) == 0
    assert '"version": "1.0"' in capsys.readouterr().out

    out_v1 = tmp_path / "v1.json"
    assert main(["migrate", str(v0), "--out", str(out_v1), "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().err)[0]["after"] == "1.0"

    assert main(["migrate", str(out_v1)]) == 0
    assert "Nothing to migrate" in capsys.readouterr().err
    assert main(["migrate", str(out_v1), "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().err) == []

    assert main(["migrate", str(v0), "--in-place"]) == 0
    capsys.readouterr()
    assert '"version": "1.0"' in v0.read_text(encoding="utf-8")

    assert (
        main(
            [
                "migrate",
                str(out_v1),
                "--out",
                str(out_v1),
                "--to",
                "1.0",
                "--format",
                "json",
            ]
        )
        == 1
    )
    assert json.loads(capsys.readouterr().err)[0]["code"] == "KF116"
    assert main(["migrate", str(out_v1), "--to", "1.0"]) == 1
    assert "KF116" in capsys.readouterr().err

    assert main(["lint", str(IMPLICIT)]) == 0
    assert "KFL504" in capsys.readouterr().out
    assert (
        main(["lint", str(IMPLICIT), "--warnings-as-errors", "--format", "json"]) == 1
    )
    assert json.loads(capsys.readouterr().out)["findings"][0]["code"] == "KFL504"

    monkeypatch.setenv("SHELL", "/usr/bin/fish")
    assert main(["completion"]) == 0
    assert "~/.bashrc" in capsys.readouterr().out

    monkeypatch.setattr(cli, "argcomplete", None)
    monkeypatch.setenv("SHELL", "/bin/zsh")
    assert main(["completion"]) == 0
    comp_out = capsys.readouterr().out
    assert "kinforge[completion]" in comp_out and "bashcompinit" in comp_out

    monkeypatch.setattr(
        cli, "_compile_file", lambda path: (_ for _ in ()).throw(RuntimeError("boom"))
    )
    assert main(["--debug", "validate", str(SIMPLE_ARM)]) == 3
    assert "Traceback" in capsys.readouterr().err
