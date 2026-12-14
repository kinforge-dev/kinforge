"""Mate placements by named ports: resolve ``attach`` into instance poses.

A placement may say ``attach: {parent: "<instance>/<port or frame>", port: ..., mate: ...}``
instead of a ``pose``. The child's root pose is chosen so that its own port lies at
the parent's port composed with the mate::

    T_world_childroot = T_world_parentport * T_mate * inverse(T_childroot_port)

with ``T_world_parentport = T_world_parentroot * T_parentroot_port``. A port
pose relative to its own instance root does not depend on any instance pose, so one
forward-kinematics pass serves every attachment and the rest is transform algebra
in dependency order. The mate is evaluated once, at the initial joint state; the
child does not follow later joint motion. See docs/transforms.md.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Dict, List, Mapping, Optional, Sequence

from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.compiler.repeat import Placement
from kinforge.errors import CompileError, Diagnostic, pointer
from kinforge.model.pose import Pose, Transform
from kinforge.parser.models_v0 import Pose as ParsedPose


def attachment_issues(placed: Sequence[Placement]) -> List[Diagnostic]:
    """Placements that mix ``attach`` with ``pose`` or ``repeat`` (KF309)."""
    issues = []
    seen: set[int] = set()
    for item in placed:
        spec = item.authored
        if spec.attach is None or item.source in seen:
            continue
        seen.add(item.source)
        here = pointer("instances", item.source, "attach")
        for other in ("pose", "repeat"):
            if getattr(spec, other) is not None:
                issues.append(
                    Diagnostic(
                        here,
                        "KF309",
                        f"placement {spec.name!r} has both 'attach' and {other!r}",
                        related=(pointer("instances", item.source, other),),
                        remedy=(
                            "An attached placement's pose is computed from the mate."
                            if other == "pose"
                            else "Attach each copy by name instead of repeating."
                        ),
                    )
                )
    return issues


def _port_key(
    model: CompiledModel,
    instance: str,
    name: str,
    ports: Mapping[str, Mapping[str, str]],
) -> Optional[str]:
    """The compiled frame or body of a port or local name of ``instance``."""
    members = model.members_for(instance)
    local = ports.get(instance, {}).get(name, name)
    return members.frames.get(local) or members.bodies.get(local)


def resolve_attachments(
    model: CompiledModel,
    placed: Sequence[Placement],
    ports: Mapping[str, Mapping[str, str]],
) -> None:
    """Set the pose of every attached instance of ``model`` in place.

    ``ports`` maps an instance name to its component's ``port -> frame`` table.
    Raises ``CompileError`` for an unknown parent or port (KF310) or a cycle (KF311).
    """
    attached = {
        item.instance.name: item for item in placed if item.authored.attach is not None
    }
    if not attached:
        return
    fk = forward_kinematics(model, mode="default")

    def root_port(instance: str, name: str, where: str) -> tuple[Transform, str]:
        key = _port_key(model, instance, name, ports)
        if key is None:
            raise CompileError(
                diagnostics=(
                    Diagnostic(
                        where,
                        "KF310",
                        f"{instance!r} has no port or frame {name!r}",
                    ),
                )
            )
        return fk.relative(key, model.instances[instance].root_body), key

    parents: Dict[str, str] = {}
    for name, item in attached.items():
        spec = item.authored.attach
        assert spec is not None
        here = pointer("instances", item.source, "attach")
        instance, _, port = spec.parent.partition("/")
        if not port or instance not in model.instances:
            raise CompileError(
                diagnostics=(
                    Diagnostic(
                        f"{here}/parent",
                        "KF310",
                        f"attach parent {spec.parent!r} must be '<instance>/<port or "
                        "frame>' of an existing placement",
                    ),
                )
            )
        parents[name] = instance
    order = _order(attached, parents)
    resolved: Dict[str, Transform] = {}
    for name in order:
        item = attached[name]
        spec = item.authored.attach
        assert spec is not None
        here = pointer("instances", item.source, "attach")
        parent = parents[name]
        parent_pose = (
            resolved[parent]
            if parent in resolved
            else Transform.from_pose(model.instances[parent].pose)
        )
        port = spec.parent.partition("/")[2]
        in_root, parent_key = root_port(parent, port, f"{here}/parent")
        parent_port = parent_pose.compose(in_root)
        child_port, _ = root_port(name, spec.port, f"{here}/port")
        mate = Transform.from_pose(_pose(spec.mate))
        try:
            world = parent_port.compose(mate).compose(child_port.inverse())
            pose = _snap(world.to_pose())
        except ValueError as exc:  # an offset that overflows to infinity
            raise CompileError(
                diagnostics=(
                    Diagnostic(
                        f"{here}/mate",
                        "KF310",
                        f"{name!r} cannot be placed: the mated pose is not finite "
                        f"({exc})",
                        related=(f"{here}/parent",),
                        remedy="Use a smaller mate or parent offset.",
                    ),
                )
            ) from exc
        resolved[name] = world
        model.instances[name] = replace(
            model.instances[name], pose=pose, attached_to=parent_key
        )


def _pose(given: Optional[ParsedPose]) -> Optional[Pose]:
    if given is None:
        return None
    return Pose(
        xyz=_vec(given.xyz) if given.xyz is not None else None,
        rpy=_vec(given.rpy) if given.rpy is not None else None,
    )


def _snap(pose: Pose) -> Pose:
    """Round to 1e-12 (far below physical meaning) so output has no ``-0.0`` or
    ``1e-17`` noise from the transform algebra."""

    def snap(values: Optional[Sequence[float]]) -> Optional[tuple[float, float, float]]:
        if values is None:
            return None
        x, y, z = (round(v, 12) + 0.0 for v in values)
        return x, y, z

    return Pose(xyz=snap(pose.xyz), rpy=snap(pose.rpy))


def _vec(values: Sequence[float]) -> tuple[float, float, float]:
    x, y, z = values
    return x, y, z


def _order(attached: Mapping[str, Placement], parents: Mapping[str, str]) -> List[str]:
    """Dependency order, authored order breaking ties; a cycle is KF311."""
    done: set[str] = set()
    order: List[str] = []
    waiting = list(attached)
    while waiting:
        ready = [n for n in waiting if parents[n] not in attached or parents[n] in done]
        if not ready:
            cycle = _witness(waiting, parents)
            first = attached[cycle[0]]
            raise CompileError(
                diagnostics=(
                    Diagnostic(
                        pointer("instances", first.source, "attach", "parent"),
                        "KF311",
                        "attachments form a cycle: " + " -> ".join([*cycle, cycle[0]]),
                        related=tuple(
                            pointer("instances", attached[n].source, "attach")
                            for n in cycle[1:]
                        ),
                    ),
                )
            )
        for name in ready:
            done.add(name)
            order.append(name)
        waiting = [n for n in waiting if n not in done]
    return order


def _witness(waiting: Sequence[str], parents: Mapping[str, str]) -> List[str]:
    seen: Dict[str, int] = {}
    path: List[str] = []
    node = waiting[0]
    while node not in seen:
        seen[node] = len(path)
        path.append(node)
        node = parents[node]
    return path[seen[node] :]


__all__ = ["attachment_issues", "resolve_attachments"]
