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

Writes industrial_arm.gif (joints moving to their initial_joints),
industrial_arm.png and dual_arm.png. With --html it also writes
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
from pathlib import Path

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kinforge.cli import _compile_file  # noqa: E402
from kinforge.viewer.scene import build_scene, camera_for, initial_state  # noqa: E402
from kinforge.viewer.viser_app import Viewer, export_html  # noqa: E402

BROWSER_ARGS = [
    "--use-angle=swiftshader",
    "--enable-unsafe-swiftshader",
    "--ignore-gpu-blocklist",
    "--force-color-profile=srgb",
]
SIZE = (960, 720)  # width, height of each render in pixels
STEPS = 24  # frames from zero to the initial joints; the GIF plays them back
GIF_COLORS = 64
GIF_FRAME_MS = 60
MARGIN = 24
EXAMPLES = {"industrial": "industrial_arm", "dual": "dual_arm"}
DEMOS = [*EXAMPLES, "ur5e", "roundtrip"]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


def _crop_box(frames: list[Image.Image]) -> tuple[int, int, int, int]:
    """One crop box around everything drawn in any frame, so the GIF is steady."""
    box: tuple[int, int, int, int] | None = None
    for frame in frames:
        diff = ImageChops.difference(frame, Image.new("RGB", frame.size, "white"))
        found = diff.point(lambda v: 255 if v > 6 else 0).getbbox()
        if found:
            box = (
                found
                if box is None
                else (
                    min(box[0], found[0]),
                    min(box[1], found[1]),
                    max(box[2], found[2]),
                    max(box[3], found[3]),
                )
            )
    assert box is not None, "nothing was drawn"
    w, h = frames[0].size
    return (
        max(0, box[0] - MARGIN),
        max(0, box[1] - MARGIN),
        min(w, box[2] + MARGIN),
        min(h, box[3] + MARGIN),
    )


def _grab(client, camera) -> Image.Image:
    client.camera.position, client.camera.look_at = camera
    client.camera.up_direction = (0.0, 0.0, 1.0)
    time.sleep(0.15)
    array = client.get_render(height=SIZE[1], width=SIZE[0], transport_format="png")
    image = Image.fromarray(array).convert("RGBA")
    page = Image.new("RGBA", image.size, "white")
    page.alpha_composite(image)
    return page.convert("RGB")


def _frames(
    viewer: Viewer, camera, poses: list[dict[str, float]], playwright
) -> list[Image.Image]:
    """Render ``poses`` (qualified joint positions) in headless Chromium."""
    browser = playwright.chromium.launch(args=BROWSER_ARGS)
    try:
        page = browser.new_page(viewport={"width": 800, "height": 600})
        page.goto(viewer.url)
        for _ in range(100):
            if viewer.server.get_clients():
                break
            time.sleep(0.2)
        client = next(iter(viewer.server.get_clients().values()))
        # The first renders can come back before lights and meshes settle.
        for _ in range(3):
            _grab(client, camera)
        frames = []
        for pose in poses:
            viewer.apply(pose)
            frames.append(_grab(client, camera))
        return frames
    finally:
        browser.close()


def _write(
    name: str,
    frames: list[Image.Image],
    out: Path,
    still: int,
    width: int | None = None,
) -> None:
    box = _crop_box(frames)
    frames = [f.crop(box) for f in frames]
    if width is not None and frames[0].width > width:
        height = round(frames[0].height * width / frames[0].width)
        frames = [f.resize((width, height), Image.Resampling.LANCZOS) for f in frames]
    frames[still].save(out / f"{name}.png", optimize=True)
    if len(frames) > 1:
        loop = frames + frames[-2:0:-1]
        palette = frames[len(frames) // 2].quantize(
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
            duration=GIF_FRAME_MS,
            loop=0,
            optimize=True,
        )
        (out / f"{name}.gif").write_bytes(buffer.getvalue())
    print(f"wrote {name}: {', '.join(p.name for p in sorted(out.glob(name + '.*')))}")


def _capture(name: str, out: Path, playwright, gif: bool) -> None:
    model = _compile_file(str(ROOT / "examples" / f"{name}.json"))
    viewer = Viewer(model, port=_free_port())
    try:
        target = initial_state(model)
        ramp = [i / STEPS for i in range(STEPS + 1)] if (gif and target) else [1.0]
        poses = [{k: s * v for k, v in target.items()} for s in ramp]
        frames = _frames(viewer, camera_for(build_scene(model)), poses, playwright)
    finally:
        viewer.close()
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
UR5E_WIDTH = 560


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
            camera = camera_for(build_scene(view.model))
            frames = _frames(viewer, camera, poses, playwright)
        finally:
            viewer.close()
    _write("ur5e", frames, out, still=UR5E_FRAMES // 4, width=UR5E_WIDTH)


ROUNDTRIP_POSE = [0.3, -1.4, 1.5, -1.7, -1.57, 0.6]
JOINT_ORDER = [
    "shoulder_pan_joint",
    "shoulder_lift_joint",
    "elbow_joint",
    "wrist_1_joint",
    "wrist_2_joint",
    "wrist_3_joint",
]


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
        server.scene.add_grid(
            "/ground",
            width=2.6,
            height=1.6,
            cell_size=0.2,
            position=(0.55, 0.0, 0.0),
            cell_color=(215, 222, 231),
            section_color=(177, 188, 202),
        )
        for i, path in enumerate((urdf, again)):
            server.scene.add_frame(
                f"/r{i}", show_axes=False, position=(1.1 * i, 0.0, 0.0)
            )
            robot = roundtrip.load(path, packages, meshes=True)
            # Kinforge exports joints sorted by name, so set them by name.
            values = dict(zip(JOINT_ORDER, ROUNDTRIP_POSE, strict=True))
            ViserUrdf(server, robot, root_node_name=f"/r{i}").update_cfg(
                numpy.array([values[name] for name in robot.actuated_joint_names])
            )
        browser = playwright.chromium.launch(args=BROWSER_ARGS)
        try:
            page = browser.new_page(viewport={"width": 800, "height": 600})
            page.goto(f"http://127.0.0.1:{server.get_port()}")
            for _ in range(100):
                if server.get_clients():
                    break
                time.sleep(0.2)
            client = next(iter(server.get_clients().values()))
            # Far away with a narrow view, so the two robots are seen alike.
            client.camera.fov = 0.3
            camera = ((0.55, -5.2, 1.0), (0.55, 0.0, 0.4))
            for _ in range(3):
                _grab(client, camera)
            image = _grab(client, camera)
        finally:
            browser.close()
            server.stop()
    image = image.crop(_crop_box([image]))
    draw = ImageDraw.Draw(image)
    draw.text(
        (10, 8),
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
        if args.only in (None, "industrial"):
            _capture("industrial_arm", args.out, playwright, gif=True)
        if args.only in (None, "dual"):
            _capture("dual_arm", args.out, playwright, gif=False)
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
