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
import socket
import sys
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


def _capture(name: str, out: Path, playwright, gif: bool) -> None:
    model = _compile_file(str(ROOT / "examples" / f"{name}.json"))
    viewer = Viewer(model, port=_free_port())
    browser = playwright.chromium.launch(args=BROWSER_ARGS)
    try:
        page = browser.new_page(viewport={"width": 800, "height": 600})
        page.goto(viewer.url)
        for _ in range(100):
            if viewer.server.get_clients():
                break
            time.sleep(0.2)
        client = next(iter(viewer.server.get_clients().values()))
        camera = camera_for(build_scene(model))
        target = initial_state(model)
        ramp = [i / STEPS for i in range(STEPS + 1)] if (gif and target) else [1.0]
        frames = []
        # The first renders can come back before lights and meshes settle.
        for _ in range(3):
            _grab(client, camera)
        for s in ramp:
            viewer.apply({k: s * v for k, v in target.items()})
            frames.append(_grab(client, camera))
        if not target:
            viewer.apply({})
    finally:
        browser.close()
        viewer.close()
    box = _crop_box(frames)
    frames = [f.crop(box) for f in frames]
    frames[-1].save(out / f"{name}.png", optimize=True)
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "assets")
    parser.add_argument("--only", choices=list(EXAMPLES), default=None)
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
    if args.html:
        model = _compile_file(str(ROOT / "examples" / "industrial_arm.json"))
        export_html(model, args.out / "industrial_arm.html")
        print("wrote industrial_arm.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
