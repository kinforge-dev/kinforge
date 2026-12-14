"""kinforge forge: mass properties, STL parsing, units, safety and the command."""

from __future__ import annotations

import math
import struct
import sys
from pathlib import Path

import pytest

from kinforge.cli import main
from kinforge.errors import KinforgeError
from kinforge.forge import builtins
from kinforge.forge.mass import analyse, bounding_box, inertia
from kinforge.forge.stl import MAX_TRIANGLES, parse_stl, read_stl, write_binary_stl
from kinforge.importers.urdf import read_urdf


def cube(side: float = 1.0, center=(0.0, 0.0, 0.0)):
    h = side / 2
    c = tuple(center)
    v = [
        (c[0] + x * h, c[1] + y * h, c[2] + z * h)
        for x in (-1, 1)
        for y in (-1, 1)
        for z in (-1, 1)
    ]
    faces = [
        (0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
        (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3),
    ]  # fmt: skip
    return [(v[a], v[b], v[c_]) for a, b, c_ in faces]


def flat(triangles) -> list[float]:
    return [c for tri in triangles for vertex in tri for c in vertex]


@pytest.fixture
def scratch(tmp_path: Path) -> Path:
    return tmp_path


# --- mass properties ---------------------------------------------------------


def test_unit_cube_inertia_is_m_over_six() -> None:
    solid = analyse(cube())
    assert solid.closed and not solid.flipped
    assert solid.volume == pytest.approx(1.0)
    assert solid.center == pytest.approx((0, 0, 0), abs=1e-12)
    ixx, iyy, izz, ixy, ixz, iyz = inertia(solid, 6.0)
    assert (ixx, iyy, izz) == pytest.approx((1.0, 1.0, 1.0), rel=1e-12)
    assert (ixy, ixz, iyz) == pytest.approx((0, 0, 0), abs=1e-12)


def test_an_off_centre_cube_moves_the_centre_of_mass_only() -> None:
    solid = analyse(cube(2.0, center=(10.0, -4.0, 3.0)))
    assert solid.center == pytest.approx((10.0, -4.0, 3.0), rel=1e-12)
    assert inertia(solid, 12.0)[0] == pytest.approx(12 * 4 / 6, rel=1e-9)


def test_a_faceted_cylinder_matches_the_analytic_inertia() -> None:
    radius, height, mass = 0.05, 0.2, 3.0
    solid = analyse(builtins.triangles("cylinder"))
    ixx, iyy, izz, *_ = inertia(solid, mass)
    transverse = mass * (radius**2 / 4 + height**2 / 12)
    assert ixx == pytest.approx(transverse, rel=2e-3)
    assert iyy == pytest.approx(transverse, rel=2e-3)
    assert izz == pytest.approx(mass * radius**2 / 2, rel=2e-3)
    assert solid.volume == pytest.approx(math.pi * radius**2 * height, rel=2e-3)


def test_a_sphere_and_an_l_bracket() -> None:
    sphere = analyse(builtins.triangles("sphere"))
    assert inertia(sphere, 1.0)[0] == pytest.approx(0.4 * 0.05**2, rel=1e-2)
    bracket = analyse(builtins.triangles("bracket"))
    assert bracket.volume == pytest.approx(0.0028 * 0.03)
    assert bracket.center == pytest.approx(
        (0.0271428571, 0.0271428571, 0.015), rel=1e-6
    )


def test_inward_winding_is_corrected_and_flagged() -> None:
    flipped = [(a, c, b) for a, b, c in cube()]
    solid = analyse(flipped)
    assert solid.closed and solid.flipped
    assert inertia(solid, 6.0)[0] == pytest.approx(1.0, rel=1e-12)


def test_an_open_mesh_falls_back_to_the_bounding_box() -> None:
    open_mesh = cube(2.0)[:-1]  # one triangle missing
    solid = analyse(open_mesh)
    assert not solid.closed and "open" in solid.reason
    assert solid.volume == pytest.approx(8.0)
    assert inertia(solid, 12.0)[0] == pytest.approx(12 * (4 + 4) / 12)


def test_a_flat_mesh_is_an_error() -> None:
    with pytest.raises(ValueError, match="flat"):
        analyse([((0, 0, 0), (1, 0, 0), (0, 1, 0))])


def test_builtins_are_closed_deterministic_and_listed() -> None:
    assert builtins.names() == ("bracket", "cube", "cylinder", "sphere")
    for name in builtins.names():
        assert analyse(builtins.triangles(name)).closed, name
        assert builtins.stl_bytes(name) == builtins.stl_bytes(name)
    assert bounding_box(builtins.triangles("cube")).size == pytest.approx((0.1,) * 3)


# --- STL parsing -------------------------------------------------------------


def test_binary_and_ascii_stl_round_trip() -> None:
    triangles = cube()
    data = write_binary_stl(triangles)
    assert flat(parse_stl(data)) == pytest.approx(flat(triangles))
    ascii_stl = (
        "solid c\n"
        + "".join(
            "facet normal 0 0 0\nouter loop\n"
            + "".join(f"vertex {x} {y} {z}\n" for x, y, z in tri)
            + "endloop\nendfacet\n"
            for tri in triangles
        )
        + "endsolid c\n"
    )
    assert flat(parse_stl(ascii_stl.encode())) == pytest.approx(flat(triangles))


def test_a_binary_stl_whose_header_says_solid_is_still_binary() -> None:
    data = bytearray(write_binary_stl(cube()))
    data[0:5] = b"solid"
    assert len(parse_stl(bytes(data))) == 12


@pytest.mark.parametrize(
    "make,message",
    [
        (lambda: write_binary_stl(cube())[:-7], "Not an STL"),  # truncated
        (lambda: b"", "no triangles|Not an STL"),
        (lambda: b"hello world", "Not an STL"),
        (lambda: b"solid x\nfacet\nvertex 1 2\n", "needs three numbers"),
        (lambda: b"solid x\nvertex 0 0 0\nvertex 1 0 0\n", "whole triangles"),
        (lambda: b"solid x\nvertex 0 0 abc\n", "Bad vertex on line 2"),
        (lambda: b"solid x\n" + b"x" * 5000 + b"\n", "longer than"),
        (lambda: b"solid x\nvertex 0 0 nan\nvertex 1 0 0\nvertex 0 1 0\n", "NaN"),
        (lambda: b"\xff\xfe" + b"solid" + b"\x80" * 40, "Not an STL|UTF-8"),
    ],
)
def test_a_malformed_stl_is_a_kf101_error(make, message: str) -> None:
    with pytest.raises(KinforgeError) as caught:
        parse_stl(make(), "bad.stl")
    (diagnostic,) = caught.value.diagnostics
    assert diagnostic.code == "KF101"
    import re

    assert re.search(message, diagnostic.message), diagnostic.message


def test_a_binary_stl_with_a_nan_or_a_huge_count_is_refused() -> None:
    data = bytearray(write_binary_stl(cube()[:1]))
    struct.pack_into("<f", data, 84 + 12, float("nan"))
    with pytest.raises(KinforgeError, match="NaN"):
        parse_stl(bytes(data))
    huge = bytes(80) + struct.pack("<I", MAX_TRIANGLES + 1)
    with pytest.raises(KinforgeError):
        parse_stl(huge)


def test_read_stl_reports_a_missing_file(scratch: Path) -> None:
    with pytest.raises(KinforgeError):
        read_stl(scratch / "nope.stl")


# --- the command -------------------------------------------------------------


def run(*argv: str) -> int:
    return main(["forge", *argv])


def test_forge_a_builtin_writes_a_loadable_urdf(scratch: Path) -> None:
    out = scratch / "cube.urdf"
    assert run("--builtin", "cube", "--out", str(out), "--mass", "6") == 0
    assert (scratch / "meshes" / "cube.stl").read_bytes() == builtins.stl_bytes("cube")
    (body,) = read_urdf(out).model.bodies.values()
    assert body.mass == 6.0
    assert body.inertial.ixx == pytest.approx(6 * 0.1**2 / 6)
    assert body.visual.uri == "meshes/cube.stl" and body.visual.scale is None


def test_forge_sdf_validates_and_keeps_the_mesh_relative(scratch: Path) -> None:
    out = scratch / "sphere.sdf"
    assert run("--builtin", "sphere", "--out", str(out), "--density", "1000") == 0
    text = out.read_text()
    assert "<uri>meshes/sphere.stl</uri>" in text and "<mass>" in text


def test_millimetres_scale_the_mesh_and_the_mass_properties(scratch: Path) -> None:
    mesh = scratch / "block.stl"
    mesh.write_bytes(write_binary_stl(cube(100.0)))  # 100 "mm" on a side
    out = scratch / "block.urdf"
    assert run(str(mesh), "--out", str(out), "--units", "mm", "--mass", "6") == 0
    (body,) = read_urdf(out).model.bodies.values()
    assert body.visual.scale == pytest.approx((0.001,) * 3)
    assert body.inertial.ixx == pytest.approx(6 * 0.1**2 / 6, rel=1e-9)
    metres = scratch / "metres.stl"
    metres.write_bytes(write_binary_stl(cube(0.1)))
    other = scratch / "metres.urdf"
    assert run(str(metres), "--out", str(other), "--mass", "6") == 0
    (again,) = read_urdf(other).model.bodies.values()
    assert again.inertial.ixx == pytest.approx(
        body.inertial.ixx, rel=1e-6
    )  # float32 STL
    assert (
        run(
            str(mesh),
            "--out",
            str(scratch / "s.urdf"),
            "--units",
            "mm",
            "--scale",
            "2",
            "--mass",
            "1",
        )
        == 0
    )
    (scaled,) = read_urdf(scratch / "s.urdf").model.bodies.values()
    assert scaled.visual.scale == pytest.approx((0.002,) * 3)


def test_default_density_warns_and_strict_refuses(
    scratch: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = scratch / "c.urdf"
    assert run("--builtin", "cube", "--out", str(out)) == 0
    assert "KF115" in capsys.readouterr().err
    assert "<!-- kinforge forge: the mass is approximate" in out.read_text()
    (body,) = read_urdf(out).model.bodies.values()
    assert body.mass == pytest.approx(1.0)  # 1000 kg/m^3 * 0.001 m^3
    refused = scratch / "r.urdf"
    assert run("--builtin", "cube", "--out", str(refused), "--strict") == 1
    assert (
        not refused.exists()
        and not (scratch / "meshes" / "cube.stl").parent.joinpath("x").exists()
    )
    assert (
        run("--builtin", "cube", "--out", str(refused), "--strict", "--mass", "1") == 0
    )


def test_open_and_flipped_meshes_are_reported(
    scratch: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = scratch / "open.stl"
    broken.write_bytes(write_binary_stl(cube()[:-1]))
    assert run(str(broken), "--out", str(scratch / "o.urdf"), "--mass", "1") == 0
    assert "KF113" in capsys.readouterr().err
    inward = scratch / "inward.stl"
    inward.write_bytes(write_binary_stl([(a, c, b) for a, b, c in cube()]))
    assert run(str(inward), "--out", str(scratch / "i.urdf"), "--mass", "1") == 0
    assert "KF114" in capsys.readouterr().err
    assert (
        run(str(broken), "--out", str(scratch / "x.urdf"), "--mass", "1", "--strict")
        == 1
    )


def test_box_collision_uses_the_bounding_box_origin(scratch: Path) -> None:
    mesh = scratch / "off.stl"
    mesh.write_bytes(write_binary_stl(cube(2.0, center=(1.0, 2.0, 3.0))))
    out = scratch / "off.urdf"
    assert run(str(mesh), "--out", str(out), "--collision", "box", "--mass", "1") == 0
    (body,) = read_urdf(out).model.bodies.values()
    assert body.collision.type == "box" and body.collision.size == pytest.approx(
        (2.0,) * 3
    )
    assert body.collision.origin.xyz == pytest.approx((1.0, 2.0, 3.0))
    assert body.inertial.com.xyz == pytest.approx((1.0, 2.0, 3.0))


def test_existing_different_files_need_force_and_identical_ones_do_not(
    scratch: Path,
) -> None:
    out = scratch / "c.urdf"
    assert run("--builtin", "cube", "--out", str(out), "--mass", "1") == 0
    assert run("--builtin", "cube", "--out", str(out), "--mass", "1") == 0  # same bytes
    assert run("--builtin", "cube", "--out", str(out), "--mass", "2") == 1
    assert read_urdf(out).model.bodies["cube"].mass == 1.0
    (scratch / "meshes" / "cube.stl").write_bytes(b"other")
    assert run("--builtin", "cube", "--out", str(out), "--mass", "1") == 1
    assert run("--builtin", "cube", "--out", str(out), "--mass", "1", "--force") == 0
    assert (scratch / "meshes" / "cube.stl").read_bytes() == builtins.stl_bytes("cube")


def test_path_safety(scratch: Path) -> None:
    real = scratch / "real"
    real.mkdir()
    out_dir = scratch / "out"
    out_dir.mkdir()
    (out_dir / "meshes").symlink_to(real, target_is_directory=True)
    assert (
        run("--builtin", "cube", "--out", str(out_dir / "c.urdf"), "--mass", "1") == 1
    )
    assert not list(real.iterdir())
    weird = scratch / "we ird..name.stl"
    weird.write_bytes(write_binary_stl(cube()))
    ok = scratch / "ok"
    assert run(str(weird), "--out", str(ok / "r.urdf"), "--mass", "1") == 0
    assert [p.name for p in (ok / "meshes").iterdir()] == ["we_ird_name.stl"]
    (body,) = read_urdf(ok / "r.urdf").model.bodies.values()
    assert body.visual.uri == "meshes/we_ird_name.stl"
    (scratch / "dir.stl").mkdir()
    assert run(str(scratch / "dir.stl"), "--out", str(scratch / "d.urdf")) == 1


def test_usage_errors(scratch: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = str(scratch / "x.urdf")
    assert run("--out", out) == 2  # no input
    assert run("--builtin", "cube", "x.stl", "--out", out) == 2
    assert run("--builtin", "nope", "--out", out) == 2
    assert run("--builtin", "cube") == 2  # no --out
    assert run("--builtin", "cube", "--out", str(scratch / "x.txt")) == 2
    assert run("--builtin", "cube", "--out", str(scratch / "x.sdf"), "--view") == 2
    with pytest.raises(SystemExit) as caught:
        run("--builtin", "cube", "--out", out, "--mass", "1", "--density", "2")
    assert caught.value.code == 2
    with pytest.raises(SystemExit):
        run("--builtin", "cube", "--out", out, "--scale", "0")
    capsys.readouterr()


def test_list_builtin_prints_every_mesh(capsys: pytest.CaptureFixture[str]) -> None:
    assert run("--list-builtin") == 0
    out = capsys.readouterr().out
    for name in builtins.names():
        assert name in out


def test_a_json_input_matches_build(scratch: Path) -> None:
    source = Path(__file__).resolve().parents[1] / "examples" / "simple_arm.json"
    a, b = scratch / "a.urdf", scratch / "b.urdf"
    assert main(["build", str(source), "--out", str(a)]) == 0
    assert run(str(source), "--out", str(b)) == 0
    assert a.read_bytes().replace(b'name="a"', b"") == b.read_bytes().replace(
        b'name="b"', b""
    )


def test_obj_and_dae_need_the_mesh_extra(
    scratch: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    obj = scratch / "m.obj"
    obj.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
    monkeypatch.setitem(sys.modules, "trimesh", None)
    assert run(str(obj), "--out", str(scratch / "o.urdf")) == 2
    assert 'pip install "kinforge[mesh]"' in capsys.readouterr().err
    assert run(str(scratch / "m.xyz"), "--out", str(scratch / "o.urdf")) == 1


def test_obj_through_trimesh_when_installed(scratch: Path) -> None:
    pytest.importorskip("trimesh")
    lines = ["v %g %g %g" % tuple(p) for p in sorted({q for t in cube() for q in t})]
    index = {p: i + 1 for i, p in enumerate(sorted({q for t in cube() for q in t}))}
    lines += ["f %d %d %d" % tuple(index[p] for p in t) for t in cube()]
    obj = scratch / "cube.obj"
    obj.write_text("\n".join(lines) + "\n")
    out = scratch / "cube.urdf"
    assert run(str(obj), "--out", str(out), "--mass", "6") == 0
    (body,) = read_urdf(out).model.bodies.values()
    assert body.visual.uri == "meshes/cube.obj"
    assert body.inertial.ixx == pytest.approx(1.0, rel=1e-9)
    assert (scratch / "meshes" / "cube.obj").read_text() == obj.read_text()


def test_a_dae_declares_its_own_unit(scratch: Path) -> None:
    trimesh = pytest.importorskip("trimesh")
    pytest.importorskip("collada")
    source = scratch / "metre.dae"
    trimesh.creation.box((1.0, 1.0, 1.0)).export(source)
    text = source.read_text().replace(
        "<asset>", '<asset><unit name="millimeter" meter="0.001"/>', 1
    )
    (scratch / "mm.dae").write_text(text)
    out = scratch / "mm.urdf"
    assert run(str(scratch / "mm.dae"), "--out", str(out), "--mass", "6") == 0
    (body,) = read_urdf(out).model.bodies.values()
    # a 1 mm cube: viewers apply the file's unit, so the mass properties do too,
    # and the URDF scale does not repeat it
    assert body.inertial.ixx == pytest.approx(6 * 1e-6 / 6, rel=1e-9)
    assert body.visual.scale is None


def test_view_without_viser_prints_a_hint(
    scratch: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setitem(sys.modules, "viser", None)
    out = scratch / "c.urdf"
    assert run("--builtin", "cube", "--out", str(out), "--mass", "1", "--view") == 2
    assert out.exists()  # the robot was written; only the viewer is missing
    assert 'pip install "kinforge[viewer]"' in capsys.readouterr().err


def _ascii_stl(triangles) -> bytes:
    return (
        "solid t\n"
        + "".join(
            "facet normal 0 0 0\n outer loop\n"
            + "".join(f"  vertex {x!r} {y!r} {z!r}\n" for x, y, z in tri)
            + " endloop\nendfacet\n"
            for tri in triangles
        )
        + "endsolid t\n"
    ).encode()


def test_the_triangle_cap_applies_while_streaming(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from kinforge.forge import stl

    monkeypatch.setattr(stl, "MAX_TRIANGLES", 12)
    assert len(parse_stl(_ascii_stl(cube()))) == 12  # exactly at the cap
    with pytest.raises(KinforgeError, match="More than 12 triangles"):
        parse_stl(_ascii_stl(cube() + cube()[:1]))
    with pytest.raises(KinforgeError, match="exceed"):
        parse_stl(write_binary_stl(cube() + cube()[:1]))


def test_ascii_parsing_does_not_hold_a_token_list_of_the_whole_file() -> None:
    import tracemalloc

    many = [t for _ in range(4000) for t in cube()]  # 48,000 triangles
    data = _ascii_stl(many)
    tracemalloc.start()
    triangles = parse_stl(data)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert len(triangles) == len(many)
    # the result alone is about three times the text; splitting the whole file
    # into strings first took about nine times
    assert peak < 6 * len(data), (peak, len(data))
