#!/usr/bin/env python3
"""Regenerate the README and docs media from the real viewer.

Every image is a capture of ``kinforge.viewer.viser_app.Viewer`` running in
headless Chromium, so the media shows exactly what ``kinforge view`` shows.

Setup (once):

    pip install -e ".[viewer]" playwright
    python -m playwright install chromium

Run from the repository root:

    python tools/render_media.py                 # everything -> docs/assets/
    python tools/render_media.py --out /tmp/media --only industrial

Every image has the same size and aspect (CANVAS) and the same camera angle,
lighting and background. The camera frames the whole animation: a first pass
renders every pose without the floor grid, and the union of what was drawn
(plus a fixed margin) is cropped to the canvas, so nothing is clipped and the
subject fills the frame. The floor grid is sized to the model.

Writes industrial_arm.gif (joints moving to their initial_joints),
industrial_arm.png. With --html it also writes
industrial_arm.html, a self-contained page of about 830 KB that is not
committed. Chromium is forced onto its software renderer (SwiftShader) on
every platform. Identical output across machines is not verified, so
regenerate on one platform.
"""

from __future__ import annotations

import argparse
import io
import math
import socket
import sys
import tempfile
import time
import types
from pathlib import Path

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kinforge.cli import _compile_file  # noqa: E402
from kinforge.viewer.scene import build_scene, initial_state  # noqa: E402
from kinforge.viewer.viser_app import Viewer, export_html  # noqa: E402

BROWSER_ARGS = [
    "--use-angle=swiftshader",
    "--enable-unsafe-swiftshader",
    "--ignore-gpu-blocklist",
    "--force-color-profile=srgb",
]
CANVAS = (800, 500)  # width, height of every image, in pixels
PREVIEW = (480, 300)  # the framing pass, same aspect as CANVAS
RENDER = (1600, 1000)  # the final pass, cropped and scaled down to CANVAS
FOV = 0.5  # vertical field of view in radians, the same for every image
AZIMUTH, ELEVATION = math.radians(-55.0), math.radians(24.0)
MARGIN = 0.06  # of the subject's larger side, kept around it
STEPS = 24  # frames from zero to the initial joints; the GIF plays them back
GIF_COLORS = 64
GIF_FRAME_MS = 60
GIF_BYTES = 600_000  # frames are dropped until a GIF is under this
# name -> (document under examples/, file name of the media, animate to initial_joints)
EXAMPLES = {
    "industrial": ("industrial_arm", "industrial_arm", True),
    "palletizing": ("palletizing_cell/cell", "palletizing_cell", False),
}
DEMOS = [*EXAMPLES, "ur5e", "roundtrip"]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


class _Capture:
    """One headless Chromium looking at a viewer; renders at a given camera."""

    def __init__(self, viewer: Viewer, playwright) -> None:
        self.viewer = viewer
        self.browser = playwright.chromium.launch(args=BROWSER_ARGS)
        page = self.browser.new_page(viewport={"width": 800, "height": 600})
        page.goto(viewer.url)
        for _ in range(100):
            if viewer.server.get_clients():
                break
            time.sleep(0.2)
        self.client = next(iter(viewer.server.get_clients().values()))

    def close(self) -> None:
        self.browser.close()

    def render(self, camera, size: tuple[int, int]) -> Image.Image:
        position, look_at = camera
        self.client.camera.position = position
        self.client.camera.look_at = look_at
        self.client.camera.up_direction = (0.0, 0.0, 1.0)
        self.client.camera.fov = FOV
        time.sleep(0.15)
        array = self.client.get_render(
            height=size[1], width=size[0], transport_format="png"
        )
        image = Image.fromarray(array).convert("RGBA")
        page = Image.new("RGBA", image.size, "white")
        page.alpha_composite(image)
        return page.convert("RGB")


def _camera(points: list[tuple[float, float, float]]):
    """A camera that sees every point from the shared angle, far enough away."""
    lows = [min(p[k] for p in points) for k in range(3)]
    highs = [max(p[k] for p in points) for k in range(3)]
    center = [(lo + hi) / 2 for lo, hi in zip(lows, highs, strict=True)]
    half = math.dist(lows, highs) / 2
    radius = half * 1.25 + 0.3  # bodies are bigger than their origins
    distance = radius / math.tan(FOV / 2)
    direction = (
        math.cos(ELEVATION) * math.sin(AZIMUTH) * -1,
        math.cos(ELEVATION) * math.cos(AZIMUTH) * -1,
        math.sin(ELEVATION),
    )
    position = tuple(c + distance * d for c, d in zip(center, direction, strict=True))
    return position, tuple(center)


def _drawn(image: Image.Image) -> tuple[int, int, int, int] | None:
    diff = ImageChops.difference(image, Image.new("RGB", image.size, "white"))
    return diff.point(lambda v: 255 if v > 6 else 0).getbbox()


def _union(boxes: list[tuple[int, int, int, int] | None]) -> tuple[int, int, int, int]:
    found = [b for b in boxes if b is not None]
    assert found, "nothing was drawn"
    return (
        min(b[0] for b in found),
        min(b[1] for b in found),
        max(b[2] for b in found),
        max(b[3] for b in found),
    )


def _canvas_box(subject, size: tuple[int, int]) -> tuple[float, float, float, float]:
    """The subject plus a margin, grown to the canvas aspect around its centre."""
    x0, y0, x1, y1 = subject
    margin = MARGIN * max(x1 - x0, y1 - y0)
    x0, y0, x1, y1 = x0 - margin, y0 - margin, x1 + margin, y1 + margin
    aspect = CANVAS[0] / CANVAS[1]
    width, height = x1 - x0, y1 - y0
    if width / height < aspect:
        width = height * aspect
    else:
        height = width / aspect
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return cx - width / 2, cy - height / 2, cx + width / 2, cy + height / 2


def _to_canvas(
    image: Image.Image, box: tuple[float, float, float, float]
) -> Image.Image:
    """Crop ``box`` (white outside the image) and scale it to CANVAS."""
    x0, y0, x1, y1 = box
    page = Image.new("RGB", (round(x1 - x0), round(y1 - y0)), "white")
    page.paste(image, (round(-x0), round(-y0)))
    return page.resize(CANVAS, Image.Resampling.LANCZOS)


def _render(capture, camera, poses, apply, set_grid) -> list[Image.Image]:
    """Render ``poses`` framed on the union of all of them, at CANVAS size.

    ``apply(pose)`` poses the scene and ``set_grid(visible)`` shows or hides the
    floor grid, which is left out of the framing pass.
    """
    # The first renders can come back before lights and meshes settle.
    for _ in range(3):
        capture.render(camera, PREVIEW)
    set_grid(False)
    boxes = []
    for pose in poses:
        apply(pose)
        boxes.append(_drawn(capture.render(camera, PREVIEW)))
    box = _canvas_box(_union(boxes), PREVIEW)
    scale = RENDER[0] / PREVIEW[0]
    big = tuple(v * scale for v in box)
    set_grid(True)
    frames = []
    for pose in poses:
        apply(pose)
        frames.append(_to_canvas(capture.render(camera, RENDER), big))
    return frames


def _extent_points(
    model, poses: list[dict[str, float]]
) -> list[tuple[float, float, float]]:
    """Corners of every body's world bounding box, so large bodies (a floor slab)
    are inside the framing, not only their origins."""
    from kinforge.analysis.bounds import world_bounds

    points = []
    for pose in poses:
        for body in world_bounds(model, mode="zero", overrides=pose).bodies:
            if body.bounds is None:
                continue
            lo, hi = body.bounds.minimum, body.bounds.maximum
            points.extend(
                (x, y, z)
                for x in (lo[0], hi[0])
                for y in (lo[1], hi[1])
                for z in (lo[2], hi[2])
            )
    return points


def _media(
    viewer: Viewer,
    model,
    poses: list[dict[str, float]],
    playwright,
    extents: bool = False,
) -> list[Image.Image]:
    """Render a viewer's ``poses`` (qualified joint positions) at CANVAS size."""
    points = []
    for pose in poses:
        scene = build_scene(model, mode="zero", overrides=pose)
        points.extend(node.translation for node in scene.bodies)
    if extents:
        points = _extent_points(model, poses)
    capture = _Capture(viewer, playwright)
    try:
        return _render(
            capture, _camera(points), poses, viewer.apply, viewer.set_grid_visible
        )
    finally:
        capture.close()


def _write(name: str, frames: list[Image.Image], out: Path, still: int) -> None:
    frames[still].save(out / f"{name}.png", optimize=True)
    if len(frames) > 1:
        step = 1
        while True:
            kept = frames[::step]
            loop = kept + kept[-2:0:-1]
            palette = kept[len(kept) // 2].quantize(
                GIF_COLORS, dither=Image.Dither.NONE
            )
            quantized = [
                f.quantize(palette=palette, dither=Image.Dither.NONE) for f in loop
            ]
            buffer = io.BytesIO()
            quantized[0].save(
                buffer,
                format="GIF",
                save_all=True,
                append_images=quantized[1:],
                duration=GIF_FRAME_MS * step,
                loop=0,
                optimize=True,
            )
            if buffer.tell() <= GIF_BYTES or len(kept) <= 8:
                break
            step += 1
        (out / f"{name}.gif").write_bytes(buffer.getvalue())
        print(f"  {name}.gif keeps every {step} frame(s): {buffer.tell() // 1000} KB")
    print(f"wrote {name}: {', '.join(p.name for p in sorted(out.glob(name + '.*')))}")


# Colours by what a placement is, for scenes whose instances are many copies of a few
# parts (the viewer's own palette gives each instance a different colour).
CELL_COLORS = {
    "palletizing_arm": (51, 115, 204),
    "parametric_conveyor": (84, 160, 172),
    "conveyor_stand": (96, 106, 122),
    "pallet": (196, 160, 112),
    "carton": (184, 138, 86),
}
CELL_FLOOR = (228, 232, 238)


def _role_colors(model):
    """One colour per placement from its component (the floor is a neutral grey)."""
    return {
        name: CELL_COLORS.get((inst.component or "").partition("@")[0], CELL_FLOOR)
        for name, inst in model.instances.items()
    }


def _capture(demo: str, out: Path, playwright) -> None:
    document, name, gif = EXAMPLES[demo]
    model = _compile_file(str(ROOT / "examples" / f"{document}.json"))
    from kinforge.viewer import scene

    default_colors = scene.instance_colors
    if demo == "palletizing":
        scene.instance_colors = _role_colors  # this scene only, restored below
    viewer = Viewer(model, port=_free_port())
    try:
        target = initial_state(model)
        ramp = [i / STEPS for i in range(STEPS + 1)] if (gif and target) else [1.0]
        poses = [{k: s * v for k, v in target.items()} for s in ramp]
        # a scene with a floor slab and large frames is framed on its bounding boxes
        frames = _media(viewer, model, poses, playwright, extents=demo != "industrial")
    finally:
        viewer.close()
        scene.instance_colors = default_colors
    _write(name, frames, out, still=-1)


# A smooth loop through the UR5e's range: (low, high, phase in turns).
UR5E_MOTION = {
    "shoulder_pan_joint": (-0.9, 0.9, 0.0),
    "shoulder_lift_joint": (-1.9, -1.0, 0.25),
    "elbow_joint": (0.8, 2.0, 0.5),
    "wrist_1_joint": (-2.1, -1.0, 0.75),
    "wrist_2_joint": (-1.9, -1.2, 0.1),
    "wrist_3_joint": (-1.2, 1.2, 0.4),
}
UR5E_FRAMES = 40


def _ur5e(out: Path, playwright, cache: Path | None) -> None:
    sys.path.insert(0, str(ROOT / "tools"))
    import ur5e

    from kinforge.viewer.inputs import load_urdf

    with tempfile.TemporaryDirectory() as scratch:
        urdf, packages = ur5e.prepare(cache or Path(scratch))
        view = load_urdf(urdf, packages)
        viewer = Viewer(view.model, port=_free_port(), resolver=view.resolver)
        try:
            poses = []
            for i in range(UR5E_FRAMES):
                turn = i / UR5E_FRAMES
                poses.append(
                    {
                        joint: low
                        + (high - low)
                        * (0.5 + 0.5 * math.sin(2 * math.pi * (turn + phase)))
                        for joint, (low, high, phase) in UR5E_MOTION.items()
                    }
                )
            frames = _media(viewer, view.model, poses, playwright)
        finally:
            viewer.close()
    _write("ur5e", frames, out, still=UR5E_FRAMES // 4)


ROUNDTRIP_POSE = {
    "shoulder_pan_joint": 0.3,
    "shoulder_lift_joint": -1.4,
    "elbow_joint": 1.5,
    "wrist_1_joint": -1.7,
    "wrist_2_joint": -1.57,
    "wrist_3_joint": 0.6,
}
ROUNDTRIP_GAP = 1.1  # metres between the two robots


def _roundtrip(out: Path, playwright, cache: Path | None) -> None:
    """The UR5e as read (left) and as Kinforge exports it (right), both drawn by
    viser's own URDF loader, so neither is drawn by Kinforge's scene."""
    sys.path.insert(0, str(ROOT / "tools"))
    import numpy
    import roundtrip
    import ur5e
    import viser
    from PIL import ImageDraw
    from viser.extras import ViserUrdf

    with tempfile.TemporaryDirectory() as scratch:
        urdf, packages = ur5e.prepare(cache or Path(scratch))
        again = roundtrip.reexport(urdf, urdf.with_name("ur5e_kinforge.urdf"))
        server = viser.ViserServer(host="127.0.0.1", port=_free_port(), verbose=False)
        server.scene.set_up_direction("+z")
        server.gui.configure_theme(show_logo=False, show_share_button=False)
        server.scene.configure_default_lights(cast_shadow=False)
        grid = server.scene.add_grid(
            "/ground",
            width=3.0,
            height=3.0,
            cell_size=0.25,
            position=(
                ROUNDTRIP_GAP / 2 * math.cos(AZIMUTH),
                -ROUNDTRIP_GAP / 2 * math.sin(AZIMUTH),
                0.0,
            ),
            cell_color=(215, 222, 231),
            section_color=(177, 188, 202),
        )
        robots, points = [], []
        for i, path in enumerate((urdf, again)):
            # Along the screen's horizontal, so the two robots sit side by side.
            offset = (
                ROUNDTRIP_GAP * i * math.cos(AZIMUTH),
                -ROUNDTRIP_GAP * i * math.sin(AZIMUTH),
                0.0,
            )
            server.scene.add_frame(f"/r{i}", show_axes=False, position=offset)
            robot = roundtrip.load(path, packages, meshes=True)
            robots.append((ViserUrdf(server, robot, root_node_name=f"/r{i}"), robot))
            robot.update_cfg(
                numpy.array([ROUNDTRIP_POSE[n] for n in robot.actuated_joint_names])
            )
            for link in robot.link_map:
                x, y, z = robot.get_transform(link)[:3, 3]
                points.append((x + offset[0], y + offset[1], z + offset[2]))

        def apply(pose: dict[str, float]) -> None:
            # Kinforge exports joints sorted by name, so set them by name.
            for drawn, robot in robots:
                drawn.update_cfg(
                    numpy.array([pose[n] for n in robot.actuated_joint_names])
                )

        def set_grid(visible: bool) -> None:
            grid.visible = visible

        shim = types.SimpleNamespace(
            url=f"http://127.0.0.1:{server.get_port()}", server=server
        )
        capture = _Capture(shim, playwright)
        try:
            (image,) = _render(
                capture, _camera(points), [ROUNDTRIP_POSE], apply, set_grid
            )
        finally:
            capture.close()
            server.stop()
    draw = ImageDraw.Draw(image)
    draw.text(
        (16, 12),
        "original URDF (left)  |  re-exported by Kinforge (right)",
        fill=(60, 60, 60),
    )
    image.save(out / "ur5e_roundtrip.png", optimize=True)
    print("wrote ur5e_roundtrip.png")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "assets")
    parser.add_argument("--only", choices=DEMOS, default=None)
    parser.add_argument(
        "--ur5e",
        action="store_true",
        help="also render the UR5e (downloads the description; needs xacro)",
    )
    parser.add_argument(
        "--cache", type=Path, default=None, help="where to keep the UR5e download"
    )
    parser.add_argument(
        "--html", action="store_true", help="also write industrial_arm.html"
    )
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        for demo in EXAMPLES:
            if args.only in (None, demo):
                _capture(demo, args.out, playwright)
        if args.only == "ur5e" or (args.only is None and args.ur5e):
            _ur5e(args.out, playwright, args.cache)
        if args.only == "roundtrip" or (args.only is None and args.ur5e):
            _roundtrip(args.out, playwright, args.cache)
    if args.html:
        model = _compile_file(str(ROOT / "examples" / "industrial_arm.json"))
        export_html(model, args.out / "industrial_arm.html")
        print("wrote industrial_arm.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
