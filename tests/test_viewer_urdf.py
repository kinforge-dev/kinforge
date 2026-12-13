"""Viewing URDF files: origins, mesh shapes, safe mesh paths and the command."""

from __future__ import annotations

import sys
from math import pi
from pathlib import Path

import pytest

from kinforge.cli import main
from kinforge.errors import KinforgeError
from kinforge.model.pose import Pose
from kinforge.viewer.inputs import load_urdf
from kinforge.viewer.meshes import MeshError, parse_packages, resolve_mesh
from kinforge.viewer.scene import build_scene

URDF = """<?xml version="1.0"?>
<robot name="arm">
  <link name="base">
    <inertial><mass value="1.0"/></inertial>
    <visual>
      <origin xyz="0 0 0.1" rpy="0 0 {yaw}"/>
      <geometry><mesh filename="package://pkg/meshes/base.stl" scale="2 2 2"/></geometry>
    </visual>
    <collision><geometry><box size="0.2 0.2 0.2"/></geometry></collision>
  </link>
  <link name="tip">
    <inertial><mass value="1.0"/></inertial>
    <visual><geometry><cylinder radius="0.05" length="0.4"/></geometry></visual>
  </link>
  <joint name="j" type="revolute">
    <parent link="base"/><child link="tip"/>
    <origin xyz="0 0 0.3"/><axis xyz="0 0 1"/>
    <limit lower="-1" upper="1" effort="1" velocity="1"/>
  </joint>
</robot>
"""


@pytest.fixture
def urdf(tmp_path: Path) -> Path:
    path = tmp_path / "arm.urdf"
    path.write_text(URDF.format(yaw=pi / 2), encoding="utf-8")
    return path


def test_the_model_keeps_each_geometry_origin(urdf: Path) -> None:
    view = load_urdf(urdf, {})
    base = view.model.bodies["base"]
    assert base.visual.origin == Pose((0.0, 0.0, 0.1), (0.0, 0.0, pi / 2))
    assert base.collision.origin is None


def test_a_bad_origin_is_an_import_error(tmp_path: Path) -> None:
    path = tmp_path / "bad.urdf"
    path.write_text(URDF.format(yaw="x").replace('xyz="0 0 0.1"', 'xyz="1 2"'))
    with pytest.raises(KinforgeError):
        load_urdf(path, {})


def test_mesh_shapes_carry_origin_scale_and_a_collision_fallback(urdf: Path) -> None:
    view = load_urdf(urdf, {})
    scene = build_scene(view.model)
    base = next(b for b in scene.bodies if b.key == "base")
    (mesh,) = base.shapes
    assert (mesh.kind, mesh.uri, mesh.scale) == (
        "mesh",
        "package://pkg/meshes/base.stl",
        (2.0, 2.0, 2.0),
    )
    assert mesh.offset == (0.0, 0.0, 0.1)
    assert mesh.rotation is not None
    assert mesh.rotation[0][1] == pytest.approx(-1.0)  # a quarter turn about z
    assert [s.kind for s in base.fallback] == ["box"]
    tip = next(b for b in scene.bodies if b.key == "tip")
    assert tip.shapes[0].offset == (0.0, 0.0, 0.0)  # a URDF centres a cylinder
    assert tip.shapes[0].rotation is None
    assert scene.unsupported == ()


def test_a_geometry_without_an_origin_follows_the_rule(urdf: Path) -> None:
    view = load_urdf(urdf, {})
    base = next(b for b in build_scene(view.model).bodies if b.key == "base")
    assert base.fallback[0].offset == (0.0, 0.0, 0.0)  # a box is centred
    assert base.fallback[0].rotation is None


def test_mesh_resolution_stays_inside_its_directories(tmp_path: Path) -> None:
    package = tmp_path / "pkg"
    (package / "meshes").mkdir(parents=True)
    (package / "meshes" / "a.stl").write_bytes(b"x")
    outside = tmp_path / "secret.stl"
    outside.write_bytes(b"x")
    (package / "link.stl").symlink_to(outside)
    base = tmp_path / "model"
    base.mkdir()
    (base / "b.stl").write_bytes(b"x")
    packages = {"pkg": package}

    assert (
        resolve_mesh("package://pkg/meshes/a.stl", base, packages)
        == (package / "meshes" / "a.stl").resolve()
    )
    assert resolve_mesh("b.stl", base, packages) == (base / "b.stl").resolve()
    assert resolve_mesh(f"file://{base / 'b.stl'}", base, packages).name == "b.stl"
    for bad in (
        "package://pkg/../secret.stl",
        "package://pkg/link.stl",  # a symbolic link out of the package
        "package://other/a.stl",
        "package://pkg/meshes/missing.stl",
        "../secret.stl",
        str(outside),
        f"file://{outside}",
        "https://example.com/a.stl",
        "ftp://example.com/a.stl",
    ):
        with pytest.raises(MeshError):
            resolve_mesh(bad, base, packages)


def test_package_options_are_parsed_strictly() -> None:
    assert parse_packages(["a=/x", "b=rel/y"]) == {"a": Path("/x"), "b": Path("rel/y")}
    for bad in ("a", "=x", "a=", "a/b=x"):
        with pytest.raises(ValueError):
            parse_packages([bad])


def test_view_accepts_urdf_and_reports_missing_viser(
    urdf: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setitem(sys.modules, "viser", None)
    assert main(["view", str(urdf), "--package", "pkg=" + str(urdf.parent)]) == 2
    assert 'pip install "kinforge[viewer]"' in capsys.readouterr().err


def test_view_rejects_a_bad_package_option(
    urdf: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["view", str(urdf), "--package", "nonsense"]) == 2
    assert "NAME=DIR" in capsys.readouterr().err


def test_view_reports_an_unreadable_urdf(tmp_path: Path) -> None:
    bad = tmp_path / "bad.urdf"
    bad.write_text("<robot name='x'><link name='a'/>")
    assert main(["view", str(bad)]) == 1


def test_viser_draws_a_mesh_and_falls_back_when_it_is_missing(
    urdf: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    pytest.importorskip("viser")
    trimesh = pytest.importorskip("trimesh")
    import socket

    from kinforge.viewer.inputs import mesh_resolver
    from kinforge.viewer.viser_app import Viewer

    package = tmp_path / "pkg"
    (package / "meshes").mkdir(parents=True)
    trimesh.creation.box((1.0, 1.0, 1.0)).export(package / "meshes" / "base.stl")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    view = load_urdf(urdf, {"pkg": package})
    viewer = Viewer(view.model, port=port, resolver=view.resolver)
    try:
        (mesh,) = [
            s
            for b in build_scene(view.model).bodies
            for s in b.shapes
            if s.kind == "mesh"
        ]
        loaded = viewer._load_mesh(mesh)
        assert loaded.bounds[1] - loaded.bounds[0] == pytest.approx(
            [2.0, 2.0, 2.0]
        )  # scale 2
        assert "marker" not in caplog.text
    finally:
        viewer.close()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    caplog.clear()
    broken = Viewer(
        view.model,
        port=port,
        resolver=mesh_resolver(urdf, {"pkg": tmp_path / "nowhere"}),
    )
    try:
        assert not any(
            "marker" in r.message for r in caplog.records
        )  # the box is the fallback
    finally:
        broken.close()
