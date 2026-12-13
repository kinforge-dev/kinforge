"""Forward kinematics on a validated forest, independent of XML targets."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from math import cos, hypot, sin
from types import MappingProxyType
from typing import Literal

from kinforge.compiler.compiled import CompiledModel
from kinforge.model.joint import Joint
from kinforge.model.pose import Transform

StateMode = Literal["default", "zero"]


@dataclass(frozen=True)
class Kinematics:
    """World poses and the exact scalar values used for the calculation."""

    world: Mapping[str, Transform]
    positions: Mapping[str, float]
    sources: Mapping[str, str]
    mode: StateMode
    version: str

    def relative(self, target: str, reference: str | None = None) -> Transform:
        """Resolve a body or frame in the requested basis, defaulting to world."""
        try:
            pose = self.world[target]
            if reference is None:
                return pose
            return self.world[reference].inverse().compose(pose)
        except KeyError as exc:
            raise ValueError(f"Unknown body or frame {exc.args[0]!r}") from exc


def _motion(joint: Joint, position: float) -> Transform:
    if joint.type == "fixed":
        return Transform()
    axis = joint.axis
    if axis is None:
        raise ValueError(f"Missing axis on {joint.name!r}")
    norm = hypot(*axis)
    x, y, z = (component / norm for component in axis)
    if joint.type == "prismatic":
        return Transform(translation=(x * position, y * position, z * position))

    # Rodrigues' formula for rotation about the local unit axis.
    c, s = cos(position), sin(position)
    t = 1 - c
    return Transform(
        rotation=(
            (c + x * x * t, x * y * t - z * s, x * z * t + y * s),
            (y * x * t + z * s, c + y * y * t, y * z * t - x * s),
            (z * x * t - y * s, z * y * t + x * s, c + z * z * t),
        )
    )


def _resolve_state(
    model: CompiledModel, mode: StateMode, overrides: Mapping[str, float]
) -> tuple[dict[str, float], dict[str, str]]:
    if mode not in ("default", "zero"):
        raise ValueError(f"Unknown state mode {mode!r}")
    positions = {
        key: 0.0 for key, joint in model.joints.items() if joint.type != "fixed"
    }
    sources = dict.fromkeys(positions, "zero")
    if mode == "default":
        for name, inst in model.instances.items():
            if not inst.initial_joints:
                continue
            members = model.members_for(name)
            for local, value in inst.initial_joints.items():
                key = members.joints[local]
                positions[key] = value
                sources[key] = "initial_joints"
    for key, value in overrides.items():
        if key not in model.joints:
            raise ValueError(f"Unknown joint {key!r}")
        try:
            model.joints[key].validate_state(value)
        except ValueError as exc:
            raise ValueError(f"Joint {key!r}: {exc}") from exc
        positions[key] = value
        sources[key] = "override"
    return positions, sources


def forward_kinematics(
    model: CompiledModel,
    *,
    mode: StateMode = "default",
    overrides: Mapping[str, float] | None = None,
) -> Kinematics:
    """Resolve body and attached-frame poses using qualified joint overrides."""
    model.validate()
    positions, sources = _resolve_state(model, mode, overrides or {})
    world: dict[str, Transform] = {}
    for inst in model.instances.values():
        if inst.root_body in world:
            raise ValueError(f"Ambiguous placement of root {inst.root_body!r}")
        world[inst.root_body] = Transform.from_pose(inst.pose)
    if not model.instances:
        (root,) = model.graph().roots()
        world[root] = Transform()

    children: dict[str, list[tuple[str, Joint]]] = {}
    for key, joint in model.joints.items():
        children.setdefault(joint.parent, []).append((key, joint))
    pending = list(world)
    while pending:
        parent = pending.pop()
        for key, joint in children.get(parent, []):
            pivot = world[parent].compose(Transform.from_pose(joint.origin))
            world[joint.child] = pivot.compose(_motion(joint, positions.get(key, 0.0)))
            pending.append(joint.child)
    if len(world) != len(model.bodies):
        raise ValueError("Every body needs a reachable root placement")
    for name, frame in model.frames.items():
        world[name] = world[frame.attached_to].compose(Transform.from_pose(frame.pose))
    return Kinematics(
        MappingProxyType(world),
        MappingProxyType(positions),
        MappingProxyType(sources),
        mode,
        model.version,
    )
