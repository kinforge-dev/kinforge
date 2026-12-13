"""A renderer-neutral 3D scene built from a ``CompiledModel``.

This module is pure Python and never imports a rendering library. It decides
what to draw and where; ``kinforge.viewer.viser_app`` draws it.

Geometry offsets come from ``kinforge.model.body.geometry_origin``, the one
rule the exporters also use: a cylinder starts at its link origin and extends
along +Z (its centre is offset by ``length / 2``), and boxes and spheres are
centred on the link origin. Visual geometry is drawn, with collision geometry
as a fallback for a body that has none. Meshes become ``mesh`` shapes that
the renderer loads. Geometry that cannot be drawn is listed in
``Scene.unsupported``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from math import sqrt
from typing import Literal

from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.kinematics import StateMode, forward_kinematics
from kinforge.errors import pointer
from kinforge.model.body import Geometry, geometry_origin
from kinforge.model.pose import Matrix3, Pose, Transform, Vec3

Color = tuple[int, int, int]
Kind = Literal["box", "cylinder", "sphere", "mesh"]

PALETTE: tuple[Color, ...] = (
    (51, 115, 204),
    (230, 128, 38),
    (77, 166, 89),
    (166, 89, 166),
    (204, 77, 77),
    (89, 166, 178),
)
UNOWNED: Color = (140, 148, 160)
TRIAD_LENGTH = 0.12


@dataclass(frozen=True)
class VisualOrigin:
    """A geometry's own placement in its link, as a URDF ``<origin>`` states it."""

    xyz: Vec3 = (0.0, 0.0, 0.0)
    rpy: Vec3 = (0.0, 0.0, 0.0)


# link name -> "visual" or "collision" -> placement, for sources (URDF) that
# give each geometry an origin of its own. It replaces the geometry rule.
Origins = Mapping[str, Mapping[str, VisualOrigin]]


@dataclass(frozen=True)
class Shape:
    """One drawable, placed in its body's frame.

    ``rotation`` is set only when the source gives the geometry an orientation.
    A ``mesh`` carries its ``uri`` and ``scale``; the renderer loads it.
    """

    kind: Kind
    offset: Vec3
    size: Vec3 | None = None
    radius: float | None = None
    length: float | None = None
    rotation: Matrix3 | None = None
    uri: str | None = None
    scale: Vec3 | None = None


@dataclass(frozen=True)
class BodyNode:
    key: str
    instance: str | None
    rotation: Matrix3
    translation: Vec3
    color: Color
    shapes: tuple[Shape, ...]
    # Collision geometry, drawn when a visual mesh cannot be loaded.
    fallback: tuple[Shape, ...] = ()


@dataclass(frozen=True)
class FrameNode:
    key: str
    rotation: Matrix3
    translation: Vec3


@dataclass(frozen=True)
class Unsupported:
    pointer: str
    reason: str


@dataclass(frozen=True)
class Scene:
    bodies: tuple[BodyNode, ...]
    frames: tuple[FrameNode, ...]
    unsupported: tuple[Unsupported, ...]
    mode: str


@dataclass(frozen=True)
class JointControl:
    """A movable joint and the range a slider should offer."""

    key: str
    name: str
    instance: str | None
    type: str
    lower: float
    upper: float
    value: float


def _shape(geom: Geometry, origin: VisualOrigin | None = None) -> Shape | None:
    """The drawable for ``geom``, at the source's origin or by the geometry rule."""
    if origin is not None:
        offset = origin.xyz
        rotation: Matrix3 | None = Transform.from_pose(Pose(None, origin.rpy)).rotation
    else:
        offset = geometry_origin(geom) or (0.0, 0.0, 0.0)
        rotation = None
    if geom.type == "box" and geom.size is not None:
        return Shape("box", offset, size=geom.size, rotation=rotation)
    if geom.type == "sphere" and geom.radius is not None:
        return Shape("sphere", offset, radius=geom.radius, rotation=rotation)
    if geom.type == "cylinder" and geom.radius is not None and geom.length is not None:
        return Shape(
            "cylinder",
            offset,
            radius=geom.radius,
            length=geom.length,
            rotation=rotation,
        )
    if geom.type == "mesh" and geom.uri:
        return Shape("mesh", offset, rotation=rotation, uri=geom.uri, scale=geom.scale)
    return None


def instance_colors(model: CompiledModel) -> dict[str, Color]:
    """One colour per instance, in sorted instance order."""
    return {
        name: PALETTE[i % len(PALETTE)]
        for i, name in enumerate(sorted(model.instances))
    }


def initial_state(model: CompiledModel) -> dict[str, float]:
    """Declared initial joint positions, keyed by qualified joint key."""
    state: dict[str, float] = {}
    for name, inst in model.instances.items():
        joints = model.members_for(name).joints
        for local, value in (inst.initial_joints or {}).items():
            state[joints[local]] = value
    return state


def build_scene(
    model: CompiledModel,
    *,
    mode: StateMode = "default",
    overrides: Mapping[str, float] | None = None,
    origins: Origins | None = None,
) -> Scene:
    """Pose every body and frame of ``model`` and describe what to draw.

    ``overrides`` are qualified joint keys, as in ``forward_kinematics``.
    ``origins`` places geometries as a URDF does, instead of by the geometry rule.
    """
    kin = forward_kinematics(model, mode=mode, overrides=overrides)
    colors = instance_colors(model)
    owner = {
        key: inst
        for inst in model.instances
        for key in model.members_for(inst).bodies.values()
    }
    bodies: list[BodyNode] = []
    unsupported: list[Unsupported] = []
    for key in sorted(model.bodies):
        body = model.bodies[key]
        placed = (origins or {}).get(key, {})
        geom = body.visual or body.collision
        role = "visual" if body.visual else "collision"
        shapes: tuple[Shape, ...] = ()
        fallback: tuple[Shape, ...] = ()
        if geom is not None:
            shape = _shape(geom, placed.get(role))
            if shape is not None:
                shapes = (shape,)
            else:
                unsupported.append(
                    Unsupported(
                        pointer("bodies", key, role),
                        f"{geom.type} geometry is not drawn",
                    )
                )
        if body.visual is not None and body.collision is not None:
            other = _shape(body.collision, placed.get("collision"))
            fallback = (other,) if other is not None else ()
        transform = kin.world[key]
        inst = owner.get(key)
        bodies.append(
            BodyNode(
                key,
                inst,
                transform.rotation,
                transform.translation,
                colors.get(inst, UNOWNED) if inst else UNOWNED,
                shapes,
                fallback,
            )
        )
    frames = tuple(
        FrameNode(name, kin.world[name].rotation, kin.world[name].translation)
        for name in sorted(model.frames)
    )
    return Scene(tuple(bodies), frames, tuple(unsupported), mode)


def joint_controls(model: CompiledModel) -> list[JointControl]:
    """Revolute and prismatic joints with slider ranges and their default value."""
    start = initial_state(model)
    owner = {
        key: inst
        for inst in model.instances
        for key in model.members_for(inst).joints.values()
    }
    controls = []
    for key in sorted(model.joints):
        joint = model.joints[key]
        if joint.type == "fixed":
            continue
        limits = joint.limits
        fallback = 3.14159 if joint.type == "revolute" else 1.0
        lower = limits.lower if limits and limits.lower is not None else -fallback
        upper = limits.upper if limits and limits.upper is not None else fallback
        inst = owner.get(key)
        local = key
        if inst is not None:
            local = next(
                n for n, k in model.members_for(inst).joints.items() if k == key
            )
        controls.append(
            JointControl(
                key, local, inst, joint.type, lower, upper, start.get(key, 0.0)
            )
        )
    return controls


def quaternion_wxyz(rotation: Matrix3) -> tuple[float, float, float, float]:
    """Unit quaternion (w, x, y, z) for a rotation matrix, with w >= 0."""
    (a, b, c), (d, e, f), (g, h, i) = rotation
    trace = a + e + i
    if trace > 0:
        s = 2 * sqrt(trace + 1)
        w, x, y, z = s / 4, (h - f) / s, (c - g) / s, (d - b) / s
    elif a >= e and a >= i:
        s = 2 * sqrt(1 + a - e - i)
        w, x, y, z = (h - f) / s, s / 4, (b + d) / s, (c + g) / s
    elif e >= i:
        s = 2 * sqrt(1 + e - a - i)
        w, x, y, z = (c - g) / s, (b + d) / s, s / 4, (f + h) / s
    else:
        s = 2 * sqrt(1 + i - a - e)
        w, x, y, z = (d - b) / s, (c + g) / s, (f + h) / s, s / 4
    if w < 0:
        w, x, y, z = -w, -x, -y, -z
    return w, x, y, z


def camera_for(scene: Scene) -> tuple[Vec3, Vec3]:
    """A camera position and look-at point that frames every body."""
    points = [b.translation for b in scene.bodies] or [(0.0, 0.0, 0.0)]
    lows = tuple(min(p[k] for p in points) for k in range(3))
    highs = tuple(max(p[k] for p in points) for k in range(3))
    center = tuple((lo + hi) / 2 for lo, hi in zip(lows, highs, strict=True))
    span = max(max(hi - lo for lo, hi in zip(lows, highs, strict=True)), 0.8)
    look: Vec3 = (center[0], center[1], center[2] + 0.2 * span)
    position: Vec3 = (
        center[0] + 0.8 * span,
        center[1] - 1.0 * span,
        center[2] + 0.75 * span,
    )
    return position, look


def ground_size(scene: Scene) -> float:
    """Side length of a ground grid that comfortably holds every body."""
    xs = [b.translation[0] for b in scene.bodies] or [0.0]
    ys = [b.translation[1] for b in scene.bodies] or [0.0]
    return max(max(xs) - min(xs), max(ys) - min(ys), 0.6) + 0.8
