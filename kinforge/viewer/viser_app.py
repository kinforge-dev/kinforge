"""Interactive and static 3D views of a compiled model, drawn with viser.

viser is imported lazily so the rest of Kinforge works without it. Install it
with ``pip install "kinforge[viewer]"``. All decisions about what to draw come
from ``kinforge.viewer.scene``; this module only sends them to viser.
"""

from __future__ import annotations

import logging
import socket
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from kinforge.compiler.compiled import CompiledModel
from kinforge.viewer.scene import (
    TRIAD_LENGTH,
    BodyNode,
    Scene,
    build_scene,
    camera_for,
    ground_size,
    initial_state,
    joint_controls,
    quaternion_wxyz,
)

logger = logging.getLogger(__name__)

INSTALL_HINT = 'The 3D viewer needs viser: pip install "kinforge[viewer]"'
FRAME_SECONDS = 1 / 20


class ViewerUnavailable(ImportError):
    """Raised when viser is not installed."""


def _viser() -> Any:
    try:
        import viser
    except ImportError as exc:
        raise ViewerUnavailable(INSTALL_HINT) from exc
    return viser


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


def _node_name(prefix: str, key: str) -> str:
    return f"/{prefix}/{key.replace('/', '__')}"


class Viewer:
    """A viser server showing one model, with joint positions you can change."""

    def __init__(
        self, model: CompiledModel, *, host: str = "127.0.0.1", port: int = 8080
    ) -> None:
        self.model = model
        self.server = _viser().ViserServer(host=host, port=port, verbose=False)
        self._sliders: dict[str, Any] = {}
        self._bodies: dict[str, Any] = {}
        self._frames: dict[str, Any] = {}
        scene = build_scene(model)
        self.server.scene.set_up_direction("+z")
        self.server.gui.configure_theme(show_logo=False, show_share_button=False)
        position, look_at = camera_for(scene)
        self.server.initial_camera.position = position
        self.server.initial_camera.look_at = look_at
        # Shadows turn faces that look away from the light black.
        self.server.scene.configure_default_lights(cast_shadow=False)
        size = ground_size(scene)
        center = camera_for(scene)[1]
        self.server.scene.add_grid(
            "/ground",
            width=size,
            height=size,
            cell_size=size / 12,
            section_size=size / 3,
            position=(center[0], center[1], 0.0),
            cell_color=(215, 222, 231),
            section_color=(177, 188, 202),
        )
        self._draw(scene)
        for item in scene.unsupported:
            logger.warning("%s: %s", item.pointer, item.reason)

    @property
    def url(self) -> str:
        port = self.server.get_port()
        return f"http://{self.server.get_host()}:{port}"

    def _draw(self, scene: Scene) -> None:
        for node in scene.bodies:
            self._draw_body(node)
        for frame in scene.frames:
            self._frames[frame.key] = self.server.scene.add_frame(
                _node_name("frames", frame.key),
                axes_length=TRIAD_LENGTH,
                axes_radius=0.005,
                origin_radius=0.01,
                position=frame.translation,
                wxyz=quaternion_wxyz(frame.rotation),
            )

    def _draw_body(self, node: BodyNode) -> None:
        name = _node_name("bodies", node.key)
        self._bodies[node.key] = self.server.scene.add_frame(
            name,
            show_axes=False,
            position=node.translation,
            wxyz=quaternion_wxyz(node.rotation),
        )
        for i, shape in enumerate(node.shapes):
            child = f"{name}/shape{i}"
            if shape.kind == "box" and shape.size is not None:
                self.server.scene.add_box(
                    child,
                    color=node.color,
                    dimensions=shape.size,
                    position=shape.offset,
                )
            elif shape.kind == "cylinder":
                self.server.scene.add_cylinder(
                    child,
                    radius=shape.radius,
                    height=shape.length,
                    color=node.color,
                    position=shape.offset,
                )
            elif shape.kind == "sphere":
                self.server.scene.add_icosphere(
                    child, radius=shape.radius, color=node.color, position=shape.offset
                )

    def apply(self, overrides: Mapping[str, float]) -> None:
        """Move every body and frame to the pose for these joint positions."""
        scene = build_scene(self.model, mode="zero", overrides=overrides)
        for node in scene.bodies:
            handle = self._bodies[node.key]
            handle.position = node.translation
            handle.wxyz = quaternion_wxyz(node.rotation)
        for frame in scene.frames:
            handle = self._frames[frame.key]
            handle.position = frame.translation
            handle.wxyz = quaternion_wxyz(frame.rotation)

    def add_controls(self) -> None:
        """Add one slider per movable joint, driving ``apply`` live."""
        controls = joint_controls(self.model)
        folders: dict[str | None, Any] = {}
        for control in controls:
            if control.instance not in folders:
                folders[control.instance] = self.server.gui.add_folder(
                    control.instance or "model"
                )
            with folders[control.instance]:
                slider = self.server.gui.add_slider(
                    control.name,
                    min=control.lower,
                    max=control.upper,
                    step=(control.upper - control.lower) / 200,
                    initial_value=min(max(control.value, control.lower), control.upper),
                )
            slider.on_update(lambda _event: self._from_sliders())
            self._sliders[control.key] = slider
        start = initial_state(self.model)
        reset = self.server.gui.add_button("Reset to initial joints")
        zero = self.server.gui.add_button("Zero all joints")
        reset.on_click(lambda _event: self._set_all(start))
        zero.on_click(lambda _event: self._set_all({}))

    def _from_sliders(self) -> None:
        self.apply({key: s.value for key, s in self._sliders.items()})

    def _set_all(self, values: Mapping[str, float]) -> None:
        for key, slider in self._sliders.items():
            slider.value = values.get(key, 0.0)
        self._from_sliders()

    def close(self) -> None:
        self.server.stop()


def serve(
    model: CompiledModel,
    *,
    host: str = "127.0.0.1",
    port: int = 8080,
    block: bool = True,
) -> Viewer:
    """Start the interactive viewer; with ``block`` it runs until interrupted."""
    viewer = Viewer(model, host=host, port=port)
    viewer.add_controls()
    print(f"Kinforge viewer at {viewer.url} (Ctrl-C to stop)")
    if block:
        try:
            while True:
                time.sleep(1.0)
        except KeyboardInterrupt:
            viewer.close()
    return viewer


def export_html(
    model: CompiledModel, path: str | Path, *, animate: bool = True, steps: int = 24
) -> None:
    """Write a self-contained page of the model.

    With ``animate`` and declared initial joint positions, the page plays the
    joints from zero to their initial positions and back. Serve it over HTTP
    (for example ``python -m http.server``); browsers block it from ``file://``.
    """
    viewer = Viewer(model, host="127.0.0.1", port=_free_port())
    try:
        serializer = viewer.server.get_scene_serializer()
        target = initial_state(model)
        if animate and target:
            ramp = [i / steps for i in range(steps + 1)]
            for s in ramp + ramp[-2:0:-1]:
                viewer.apply({k: s * v for k, v in target.items()})
                serializer.insert_sleep(FRAME_SECONDS)
        Path(path).write_text(serializer.as_html(), encoding="utf-8")
    finally:
        viewer.close()
