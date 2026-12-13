"""Compare Kinforge URDF output with two independent URDF consumers.

urdfdom's ``check_urdf`` decides whether the file parses and what tree it
describes. Pinocchio loads the same file and computes link placements, which
are compared with ``forward_kinematics`` in the basis of the robot root.
World placement of the robot stays out of the comparison.
"""

from __future__ import annotations

import re
import subprocess  # nosec B404
from dataclasses import dataclass, replace
from math import atan2, hypot
from pathlib import Path
from typing import Any

from kinforge import api
from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.kinematics import StateMode, forward_kinematics
from kinforge.exporters.urdf import render_urdf

TOL_LENGTH = 1e-9
TOL_ANGLE = 1e-9
INSIDE = 1e-6
FALLBACK = 0.4  # a position for joints that declare no limits

State = tuple[str, StateMode, dict[str, float]]


@dataclass(frozen=True)
class Row:
    fixture: str
    state: str
    link: str
    translation_error: float
    angle_error: float

    @property
    def ok(self) -> bool:
        return self.translation_error <= TOL_LENGTH and self.angle_error <= TOL_ANGLE


@dataclass(frozen=True)
class Parsed:
    returncode: int
    output: str
    root: str | None
    links: int | None


def compile_file(path: Path) -> CompiledModel:
    return api.compile(api.load(path))


def members(
    model: CompiledModel, instance: str | None
) -> tuple[str, set[str], dict[str, str]]:
    """Root body, link names and local-to-qualified joint keys of the robot."""
    if instance is None and not model.instances:
        (root,) = model.graph().roots()
        names = {*model.bodies, *model.frames}
        return root, names, {k: k for k in model.joints}
    name = instance or next(iter(model.instances))
    found = model.members_for(name)
    links = {*found.bodies.values(), *found.frames.values()}
    return model.instances[name].root_body, links, dict(found.joints)


def write_urdf(model: CompiledModel, instance: str | None, out: Path) -> Path:
    out.write_bytes(render_urdf(model, robot_name=out.stem, instance=instance))
    return out


def states(model: CompiledModel, instance: str | None) -> list[State]:
    """Zero, the sidecar defaults, and each limit 1e-6 inside, alone and together."""
    _, _, joints = members(model, instance)
    movable = {
        k: model.joints[k] for k in joints.values() if model.joints[k].type != "fixed"
    }
    out: list[State] = [("zero", "zero", {}), ("default", "default", {})]
    for end in ("lower", "upper"):
        everything: dict[str, float] = {}
        for key, joint in sorted(movable.items()):
            limit = getattr(joint.limits, end, None) if joint.limits else None
            if limit is None:
                value = FALLBACK
            else:
                value = limit + INSIDE if end == "lower" else limit - INSIDE
            everything[key] = value
            out.append((f"{key}@{end}-1e-6", "zero", {key: value}))
        if len(everything) > 1:
            out.append((f"all@{end}-1e-6", "zero", everything))
    return out


def run_check_urdf(check_urdf: str, urdf: Path) -> Parsed:
    done = subprocess.run(  # nosec B603
        [check_urdf, str(urdf)], capture_output=True, text=True, timeout=60
    )
    text = done.stdout + done.stderr
    root = re.search(r"root Link: (\S+) has", text)
    children = len(re.findall(r"child\(\d+\):", text))
    return Parsed(
        done.returncode,
        text,
        root.group(1) if root else None,
        children + 1 if root else None,
    )


def _angle(a: Any, b: Any) -> float:
    """Angle of ``a^T b`` from the antisymmetric part and the trace (stable near 0)."""
    r = a.T @ b
    s = hypot(r[2, 1] - r[1, 2], r[0, 2] - r[2, 0], r[1, 0] - r[0, 1]) / 2
    return float(atan2(s, (r[0, 0] + r[1, 1] + r[2, 2] - 1) / 2))


def pinocchio_poses(
    pin: Any, urdf: Path, positions: dict[str, float], root: str
) -> dict[str, tuple[Any, Any]]:
    """Link rotation and translation relative to ``root`` for the given joint values."""
    model = pin.buildModelFromUrdf(str(urdf))
    data = model.createData()
    q = pin.neutral(model)
    for name, value in positions.items():
        if model.existJointName(name):
            q[model.joints[model.getJointId(name)].idx_q] = value
    pin.forwardKinematics(model, data, q)
    pin.updateFramePlacements(model, data)
    base = data.oMf[model.getFrameId(root, pin.FrameType.BODY)].inverse()
    poses = {}
    for frame in model.frames:
        if frame.type != pin.FrameType.BODY:
            continue
        rel = base * data.oMf[model.getFrameId(frame.name, pin.FrameType.BODY)]
        poses[frame.name] = (rel.rotation, rel.translation)
    return poses


def compare(
    pin: Any,
    model: CompiledModel,
    instance: str | None,
    urdf: Path,
    fixture: str,
    state: State,
) -> list[Row]:
    """Rows for every link of the robot in one joint state."""
    label, mode, overrides = state
    root, links, _ = members(model, instance)
    fk = forward_kinematics(model, mode=mode, overrides=overrides)
    theirs = pinocchio_poses(pin, urdf, dict(fk.positions), root)
    rows = []
    import numpy as np  # installed with Pinocchio

    for link in sorted(links):
        ours = fk.relative(link, root)
        rot, trans = theirs[link]
        dt = float(np.linalg.norm(np.array(ours.translation) - trans))
        da = _angle(np.array(ours.rotation), rot)
        rows.append(Row(fixture, label, link, dt, da))
    return rows


def flip_axis(model: CompiledModel, joint: str) -> CompiledModel:
    """A disposable copy of ``model`` with one joint axis reversed."""
    source = model.joints[joint]
    assert source.axis is not None
    flipped = replace(source, axis=tuple(-c for c in source.axis))  # type: ignore[arg-type]
    return replace(model, joints={**model.joints, joint: flipped})


def table(rows: list[Row]) -> str:
    """Markdown summary: worst error per fixture and state."""
    worst: dict[tuple[str, str], tuple[float, float, int]] = {}
    for r in rows:
        t, a, n = worst.get((r.fixture, r.state), (0.0, 0.0, 0))
        worst[r.fixture, r.state] = (
            max(t, r.translation_error),
            max(a, r.angle_error),
            n + 1,
        )
    lines = [
        "| fixture | state | links | translation error (m) | angular error (rad) |",
        "| --- | --- | --- | --- | --- |",
    ]
    lines += [
        f"| {f} | {s} | {n} | {t:.2e} | {a:.2e} |"
        for (f, s), (t, a, n) in sorted(worst.items())
    ]
    return "\n".join(lines)


def authored_inertias(model: CompiledModel, instance: str | None) -> dict[str, Any]:
    """Expected (mass, centre of mass, tensor in the link axes) for checkable links.

    Pinocchio folds a fixed joint's child into its parent joint, so only bodies
    reached through a movable joint, with no massive body welded below them, are
    returned. The root is left out: Pinocchio attaches it to the universe.
    """
    import numpy as np

    from kinforge.model.pose import Pose, Transform

    root, links, _ = members(model, instance)
    incoming = {j.child: j for j in model.joints.values() if j.child in links}
    welded = {
        j.parent
        for j in model.joints.values()
        if j.type == "fixed" and j.child in links
    }
    expected = {}
    for name in sorted(links):
        body = model.bodies.get(name)
        joint = incoming.get(name)
        if body is None or body.inertial is None or joint is None:
            continue
        if joint.type == "fixed" or name in welded:
            continue
        spec = body.inertial
        com = spec.com or Pose()
        rotation = np.array(Transform.from_pose(Pose(rpy=com.rpy)).rotation)
        tensor = rotation @ np.array(spec.tensor()) @ rotation.T
        expected[name] = (spec.mass, np.array(com.xyz or (0.0, 0.0, 0.0)), tensor)
    return expected


def pinocchio_inertias(pin: Any, urdf: Path, links: list[str]) -> dict[str, Any]:
    """Mass, lever and rotational inertia at the centre of mass per link joint."""
    model = pin.buildModelFromUrdf(str(urdf))
    found = {}
    for name in links:
        frame = model.frames[model.getFrameId(name, pin.FrameType.BODY)]
        inertia = model.inertias[frame.parentJoint]
        placement = frame.placement
        lever = placement.rotation.T @ (inertia.lever - placement.translation)
        tensor = placement.rotation.T @ inertia.inertia @ placement.rotation
        found[name] = (inertia.mass, lever, tensor)
    return found
