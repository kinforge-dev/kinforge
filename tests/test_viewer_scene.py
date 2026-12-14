"""Tests for the renderer-neutral viewer scene; none needs viser."""

from __future__ import annotations

import sys
from math import cos, pi, sin
from pathlib import Path

import pytest

from kinforge.cli import _compile_file, main
from kinforge.compiler.compiled import CompiledInstance, CompiledModel
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.model.body import Body, Geometry
from kinforge.viewer.scene import (
    PALETTE,
    UNOWNED,
    build_scene,
    camera_for,
    ground_size,
    initial_state,
    joint_controls,
    quaternion_wxyz,
)

ROOT = Path(__file__).resolve().parents[1]
DUAL = ROOT / "examples" / "dual_arm.json"
INDUSTRIAL = ROOT / "examples" / "industrial_arm.json"


def _single(geom: Geometry) -> CompiledModel:
    body = Body("b", mass=1.0, visual=geom)
    inst = CompiledInstance("i", None, "b")
    return CompiledModel({"b": body}, {}, {}, {"i": inst})


def test_cylinder_starts_at_the_origin_and_extends_along_z() -> None:
    scene = build_scene(_single(Geometry("cylinder", radius=0.1, length=0.6)))
    (shape,) = scene.bodies[0].shapes
    assert shape.kind == "cylinder"
    assert shape.offset == (0.0, 0.0, 0.3)
    assert (shape.radius, shape.length) == (0.1, 0.6)


def test_boxes_and_spheres_are_centred_even_on_a_base_link() -> None:
    body = Body("base", visual=Geometry("box", size=(0.6, 0.6, 0.25)))
    ball = Body("ball", visual=Geometry("sphere", radius=0.2))
    model = CompiledModel(
        {"base": body, "ball": ball},
        {},
        {},
        {
            "a": CompiledInstance("a", None, "base"),
            "b": CompiledInstance("b", None, "ball"),
        },
    )
    scene = build_scene(model)
    assert {n.key: n.shapes[0].offset for n in scene.bodies} == {
        "base": (0.0, 0.0, 0.0),
        "ball": (0.0, 0.0, 0.0),
    }


def test_collision_geometry_is_the_fallback_for_a_body_without_visual() -> None:
    body = Body("c", collision=Geometry("box", size=(1.0, 1.0, 1.0)))
    model = CompiledModel({"c": body}, {}, {}, {"i": CompiledInstance("i", None, "c")})
    (shape,) = build_scene(model).bodies[0].shapes
    assert (shape.kind, shape.size) == ("box", (1.0, 1.0, 1.0))
    bare = CompiledModel({"n": Body("n")}, {}, {}, {})
    assert build_scene(bare).bodies[0].shapes == ()
    assert build_scene(bare).unsupported == ()


def test_meshes_become_shapes_for_the_renderer_to_load() -> None:
    mesh = Body(
        "m", visual=Geometry("mesh", uri="package://x/y.dae", scale=(2.0, 2.0, 2.0))
    )
    model = CompiledModel({"m": mesh}, {}, {}, {})
    scene = build_scene(model)
    (shape,) = scene.bodies[0].shapes
    assert (shape.kind, shape.uri, shape.scale) == (
        "mesh",
        "package://x/y.dae",
        (2.0, 2.0, 2.0),
    )
    assert shape.offset == (0.0, 0.0, 0.0) and scene.unsupported == ()


def test_body_and_frame_poses_come_from_forward_kinematics() -> None:
    model = _compile_file(str(INDUSTRIAL))
    kin = forward_kinematics(model)
    scene = build_scene(model)
    assert [b.key for b in scene.bodies] == sorted(model.bodies)
    for node in scene.bodies:
        assert node.translation == kin.world[node.key].translation
        assert node.rotation == kin.world[node.key].rotation
    assert {f.key for f in scene.frames} == set(model.frames)
    assert len(scene.frames) == len(model.frames) >= 1


def test_overrides_and_modes_move_the_arm() -> None:
    model = _compile_file(str(INDUSTRIAL))
    default = build_scene(model)
    zero = build_scene(model, mode="zero")
    moved = {b.key: b for b in default.bodies}
    still = {b.key: b for b in zero.bodies}
    assert any(moved[k].translation != still[k].translation for k in moved)
    state = initial_state(model)
    assert state and set(state) <= set(model.joints)
    again = build_scene(model, mode="zero", overrides=state)
    assert (again.bodies, again.frames) == (default.bodies, default.frames)


def test_each_instance_gets_its_own_colour() -> None:
    scene = build_scene(_compile_file(str(DUAL)))
    colors = {b.instance: b.color for b in scene.bodies}
    assert set(colors) == {"left_arm", "right"}
    assert len(set(colors.values())) == 2
    assert set(colors.values()) <= set(PALETTE)
    implicit = CompiledModel({"b": Body("b")}, {}, {}, {})
    assert build_scene(implicit).bodies[0].color == UNOWNED


def test_joint_controls_use_limits_and_initial_values() -> None:
    model = _compile_file(str(INDUSTRIAL))
    controls = joint_controls(model)
    assert len(controls) == sum(j.type != "fixed" for j in model.joints.values())
    start = initial_state(model)
    for control in controls:
        assert control.lower < control.upper
        assert control.value == start.get(control.key, 0.0)
        assert control.instance == "arm1"
        assert control.name == control.key.split("/", 1)[1]


def test_quaternion_matches_rotations_about_each_axis() -> None:
    for angle in (0.0, 0.7, pi / 2, 3.0, -2.0):
        for axis in range(3):
            c, s = cos(angle), sin(angle)
            rot = (
                ((1, 0, 0), (0, c, -s), (0, s, c)),
                ((c, 0, s), (0, 1, 0), (-s, 0, c)),
                ((c, -s, 0), (s, c, 0), (0, 0, 1)),
            )[axis]
            w, x, y, z = quaternion_wxyz(rot)  # type: ignore[arg-type]
            back = (
                (1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
                (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
                (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)),
            )
            for row, want in zip(back, rot, strict=True):
                assert row == pytest.approx(want, abs=1e-9)
            assert w >= 0


def test_camera_looks_at_the_scene_from_above_and_outside() -> None:
    scene = build_scene(_compile_file(str(DUAL)))
    position, look_at = camera_for(scene)
    assert position[2] > look_at[2] > 0
    assert position != look_at
    empty = build_scene(CompiledModel({"b": Body("b")}, {}, {}, {}))
    assert camera_for(empty)[0] != camera_for(empty)[1]


def test_view_without_viser_prints_a_hint_and_exits_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setitem(sys.modules, "viser", None)  # make `import viser` fail
    assert main(["view", str(DUAL)]) == 2
    err = capsys.readouterr().err.strip()
    assert err.count("\n") == 0
    assert 'pip install "kinforge[viewer]"' in err
    assert main(["view", str(DUAL), "--html", "x.html"]) == 2


def test_viser_app_exports_a_page_when_viser_is_installed(tmp_path: Path) -> None:
    pytest.importorskip("viser")
    out = tmp_path / "arm.html"
    assert main(["view", str(INDUSTRIAL), "--html", str(out)]) == 0
    html = out.read_text(encoding="utf-8")
    assert html.startswith("<!doctype html>") or "<html" in html[:200].lower()


def test_ground_grid_holds_every_body() -> None:
    scene = build_scene(_compile_file(str(DUAL)))
    xs = [b.translation[0] for b in scene.bodies]
    assert ground_size(scene) >= max(xs) - min(xs) + 0.5
    assert ground_size(
        build_scene(CompiledModel({"b": Body("b")}, {}, {}, {}))
    ) == pytest.approx(1.4)


def test_sliders_buttons_and_serve_drive_the_scene() -> None:
    pytest.importorskip("viser")
    import socket

    from kinforge.viewer.viser_app import Viewer, serve

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    model = _compile_file(str(INDUSTRIAL))
    viewer = Viewer(model, port=port)
    try:
        viewer.add_controls()
        controls = joint_controls(model)
        start = initial_state(model)
        sliders = viewer._sliders
        assert set(sliders) == {c.key for c in controls}
        key = next(k for k, v in start.items() if v != 0.0)
        assert sliders[key].value == pytest.approx(start[key])
        child = model.joints[key].child
        before = tuple(viewer._bodies[child].wxyz) + tuple(
            viewer._bodies[child].position
        )
        sliders[key].value = 0.0
        viewer._from_sliders()
        after = tuple(viewer._bodies[child].wxyz) + tuple(
            viewer._bodies[child].position
        )
        assert after != before
        viewer._set_all(start)
        assert tuple(viewer._bodies[child].wxyz) + tuple(
            viewer._bodies[child].position
        ) == pytest.approx(before)
        assert viewer.url.startswith("http://127.0.0.1:")
    finally:
        viewer.close()
    live = serve(model, port=port, block=False)
    live.close()


def test_scene_and_exporters_place_every_primitive_identically() -> None:
    from defusedxml.ElementTree import fromstring

    from kinforge.exporters.sdf import render_sdf
    from kinforge.exporters.urdf import render_urdf
    from kinforge.model.joint import Joint

    bodies = {
        "base": Body("base", mass=1.0, visual=Geometry("box", size=(0.6, 0.6, 0.25))),
        "arm": Body(
            "arm", mass=1.0, visual=Geometry("cylinder", radius=0.1, length=0.6)
        ),
        "ball": Body("ball", mass=1.0, visual=Geometry("sphere", radius=0.2)),
    }
    joints = {
        "j1": Joint("j1", "fixed", "base", "arm"),
        "j2": Joint("j2", "fixed", "arm", "ball"),
    }
    model = CompiledModel(
        bodies, joints, {}, {"i": CompiledInstance("i", None, "base")}
    )
    scene = {n.key: n.shapes[0].offset for n in build_scene(model).bodies}

    sdf = fromstring(render_sdf(model))
    for link in sdf.iter("link"):
        pose = link.find("visual/pose")
        z = float(pose.text.split()[2]) if pose is not None and pose.text else 0.0
        assert (0.0, 0.0, z) == pytest.approx(scene[link.get("name")])
    urdf = fromstring(render_urdf(model))
    for link in urdf.iter("link"):
        origin = link.find("visual/origin")
        z = float(origin.get("xyz").split()[2]) if origin is not None else 0.0
        assert (0.0, 0.0, z) == pytest.approx(scene[link.get("name")])
    assert scene == {
        "base": (0.0, 0.0, 0.0),
        "arm": (0.0, 0.0, 0.3),
        "ball": (0.0, 0.0, 0.0),
    }
