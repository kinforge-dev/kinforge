from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Dict, Optional

from kinforge.model.body import Body
from kinforge.model.frame import Frame
from kinforge.model.graph import KinematicGraph
from kinforge.model.instance import Pose as InstancePose
from kinforge.model.joint import Joint
from kinforge.model.numeric import check_vector


@dataclass(frozen=True)
class InstanceMembers:
    """Local template names mapped to keys in the flattened model."""

    bodies: Mapping[str, str]
    joints: Mapping[str, str]
    frames: Mapping[str, str]

    def __post_init__(self) -> None:
        for field in ("bodies", "joints", "frames"):
            object.__setattr__(
                self, field, MappingProxyType(dict(getattr(self, field)))
            )


@dataclass(frozen=True)
class CompiledInstance:
    """
    Metadata for an instantiated assembly.

    ``sources`` maps ``"instance"`` and ``"<kind>/<flattened key>"`` (kind is
    ``bodies``, ``joints`` or ``frames``) to JSON pointers in the input document.
    """

    name: str
    namespace: Optional[str]
    root_body: str
    pose: Optional[InstancePose] = None
    initial_joints: Optional[Mapping[str, float]] = None
    members: InstanceMembers | None = None
    assembly: Optional[str] = None
    sources: Optional[Mapping[str, str]] = None
    # Schema 1.1: the instance never moves in simulation. Default for older inputs.
    static: bool = False
    # Schema 1.1 components: "name@version" and the bound parameter values.
    component: Optional[str] = None
    parameters: Optional[Mapping[str, float | int | bool]] = None

    def __post_init__(self) -> None:
        if self.parameters is not None:
            object.__setattr__(
                self, "parameters", MappingProxyType(dict(self.parameters))
            )
        if self.sources is not None:
            object.__setattr__(self, "sources", MappingProxyType(dict(self.sources)))
        if self.initial_joints is not None:
            object.__setattr__(
                self, "initial_joints", MappingProxyType(dict(self.initial_joints))
            )


@dataclass
class CompiledModel:
    """
    Flattened model produced by the compiler.
    """

    bodies: Dict[str, Body]
    joints: Dict[str, Joint]
    frames: Dict[str, Frame]
    instances: Dict[str, CompiledInstance]
    version: str = "0.1"

    def members_for(self, instance: str) -> InstanceMembers:
        """Return exact membership, adapting older hand-built models by root."""
        inst = self.instances[instance]
        if inst.members is not None:
            return inst.members

        # Older Python callers provide unqualified keys and a root only.
        if len(self.instances) == 1:
            return InstanceMembers(
                {k: k for k in self.bodies},
                {k: k for k in self.joints},
                {k: k for k in self.frames},
            )
        outgoing: dict[str, list[str]] = {}
        for key, joint in self.joints.items():
            outgoing.setdefault(joint.parent, []).append(key)
        bodies = {}
        joints = {}
        pending = [inst.root_body]
        while pending:
            body = pending.pop()
            if body in bodies:
                continue
            bodies[body] = body
            for key in outgoing.get(body, []):
                joints[key] = key
                pending.append(self.joints[key].child)
        frames = {k: k for k, f in self.frames.items() if f.attached_to in bodies}
        return InstanceMembers(bodies, joints, frames)

    def _check_members(self, inst: CompiledInstance, members: InstanceMembers) -> None:
        bodies = set(members.bodies.values())
        if inst.root_body not in bodies or not self.bodies.keys() >= bodies:
            raise ValueError(f"Invalid body membership for {inst.name!r}")
        for key in members.joints.values():
            joint = self.joints.get(key)
            if joint is None or joint.parent not in bodies or joint.child not in bodies:
                raise ValueError(f"Joint {key!r} is outside instance {inst.name!r}")
        for key in members.frames.values():
            frame = self.frames.get(key)
            if frame is None or frame.attached_to not in bodies:
                raise ValueError(f"Frame {key!r} is outside instance {inst.name!r}")

    def _check_ownership(self) -> None:
        for field in ("bodies", "joints", "frames"):
            owned: set[str] = set()
            for inst in self.instances.values():
                for key in getattr(inst.members, field).values():
                    if key in owned:
                        raise ValueError(
                            f"Repeated ownership of {field} member {key!r}"
                        )
                    owned.add(key)
            if owned != getattr(self, field).keys():
                raise ValueError(f"Inconsistent ownership of {field}")

    def validate(self) -> None:
        """Check the complete model, including state attached during lowering."""
        for name, inst in self.instances.items():
            if name != inst.name:
                raise ValueError(f"Instance key {name!r} does not match {inst.name!r}")
        self.validate_values()
        graph = self.graph()
        roots = set(graph.roots())
        if not self.instances and len(roots) != 1:
            raise ValueError(f"Expected one implicit root, found {sorted(roots)}")
        for inst in self.instances.values():
            if inst.members is not None:
                self._check_members(inst, inst.members)
            if inst.root_body not in roots:
                raise ValueError(
                    f"Instance {inst.name!r} has invalid root {inst.root_body!r}"
                )
        if any(inst.members is not None for inst in self.instances.values()):
            if any(inst.members is None for inst in self.instances.values()):
                raise ValueError("Cannot mix explicit and inferred ownership")
            self._check_ownership()
        for frame in self.frames.values():
            if frame.attached_to not in self.bodies:
                raise ValueError(
                    f"Frame {frame.name!r} references unknown body {frame.attached_to!r}"
                )

    def validate_values(self) -> None:
        """Validate canonical values even for models constructed directly in Python."""
        for body in self.bodies.values():
            body.validate()
        for joint in self.joints.values():
            joint.validate()
        for frame in self.frames.values():
            if frame.pose:
                check_vector(frame.pose.xyz, "frame.xyz")
                check_vector(frame.pose.rpy, "frame.rpy")
        for inst in self.instances.values():
            if inst.pose:
                check_vector(inst.pose.xyz, "instance.xyz")
                check_vector(inst.pose.rpy, "instance.rpy")
            if not inst.initial_joints:
                continue
            joints = self.members_for(inst.name).joints
            for name, value in inst.initial_joints.items():
                key = joints.get(name)
                if key is None or key not in self.joints:
                    raise ValueError(
                        f"Unknown initial joint {name!r} for {inst.name!r}"
                    )
                self.joints[key].validate_state(value)

    def graph(self) -> KinematicGraph:
        g = KinematicGraph(bodies=self.bodies, joints=self.joints)
        g.validate()
        return g
