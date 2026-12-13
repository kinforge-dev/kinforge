"""Seeded generators for small version 1.0 assemblies and placements."""

from math import cos, pi, sin, sqrt
from random import Random
from typing import Literal, TypedDict


class PoseSpec(TypedDict):
    """An authored translation and roll, pitch and yaw."""

    xyz: list[float]
    rpy: list[float]


class BodySpec(TypedDict):
    """A named body with positive mass."""

    name: str
    mass: float


class Limits(TypedDict):
    """A bounded joint interval."""

    lower: float
    upper: float


class JointOptions(TypedDict, total=False):
    """Fields present only on movable joints."""

    axis: list[float]
    limits: Limits


class JointSpec(JointOptions):
    """A parent-to-child edge with an authored origin."""

    name: str
    type: Literal["fixed", "revolute", "prismatic"]
    parent: str
    child: str
    origin: PoseSpec


class FrameSpec(TypedDict):
    """A named frame attached to a body."""

    name: str
    attached_to: str
    pose: PoseSpec


class AssemblySpec(TypedDict):
    """A rooted tree of body and joint names."""

    name: str
    root: str
    bodies: list[str]
    joints: list[str]


class InstanceSpec(TypedDict):
    """A placement with local joint state."""

    name: str
    assembly: str
    namespace: str
    pose: PoseSpec
    initial_joints: dict[str, float]


class ModelSpec(TypedDict):
    """Source declarations reused by each instance."""

    bodies: list[BodySpec]
    joints: list[JointSpec]
    frames: list[FrameSpec]


class DocumentSpec(TypedDict):
    """The JSON-compatible document returned by the generator."""

    version: Literal["1.0"]
    model: ModelSpec
    assemblies: list[AssemblySpec]
    instances: list[InstanceSpec]


def _pose(rng: Random) -> PoseSpec:
    return {
        "xyz": [rng.uniform(-3.0, 3.0) for _ in range(3)],
        "rpy": [rng.uniform(-pi, pi) for _ in range(3)],
    }


def _axis(rng: Random) -> list[float]:
    azimuth, z = rng.uniform(-pi, pi), rng.uniform(-1.0, 1.0)
    # A random direction with a perturbed length exercises normalization.

    radius = sqrt(1.0 - z * z)
    direction = (radius * cos(azimuth), radius * sin(azimuth), z)
    scale = rng.uniform(0.8, 1.2)
    return [component * scale for component in direction]


def document(seed: int) -> DocumentSpec:
    """Generate one tree and place it one to five times."""
    rng = Random(seed)  # nosec B311 - seeded test data, not security
    body_names = [f"body_{i}" for i in range(rng.randint(1, 30))]
    bodies: list[BodySpec] = [
        {"name": name, "mass": rng.uniform(0.1, 10.0)} for name in body_names
    ]
    joints: list[JointSpec] = []
    for i, child in enumerate(body_names[1:], start=1):
        joint: JointSpec = {
            "name": f"joint_{i}",
            "type": rng.choice(("fixed", "revolute", "prismatic")),
            "parent": body_names[rng.randrange(i)],
            "child": child,
            "origin": _pose(rng),
        }
        if joint["type"] != "fixed":
            joint["axis"] = _axis(rng)
            joint["limits"] = {
                "lower": rng.uniform(-2.0, -0.1),
                "upper": rng.uniform(0.1, 2.0),
            }
        joints.append(joint)

    frames: list[FrameSpec] = [
        {
            "name": f"frame_{i}",
            "attached_to": rng.choice(body_names),
            "pose": _pose(rng),
        }
        for i in range(rng.randint(0, 5))
    ]
    instances: list[InstanceSpec] = []
    for i in range(rng.randint(1, 5)):
        state = {}
        for joint in joints:
            if "limits" in joint and rng.random() < 0.75:
                limits = joint["limits"]
                state[joint["name"]] = rng.uniform(limits["lower"], limits["upper"])
        instances.append(
            {
                "name": f"instance_{i}",
                "assembly": "tree",
                "namespace": f"cell_{rng.randrange(100)}/slot_{i}",
                "pose": _pose(rng),
                "initial_joints": state,
            }
        )

    return {
        "version": "1.0",
        "model": {"bodies": bodies, "joints": joints, "frames": frames},
        "assemblies": [
            {
                "name": "tree",
                "root": body_names[0],
                "bodies": body_names,
                "joints": [joint["name"] for joint in joints],
            }
        ],
        "instances": instances,
    }
