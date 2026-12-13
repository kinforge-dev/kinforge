from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

from kinforge.model.body import Body
from kinforge.model.frame import Frame
from kinforge.model.graph import KinematicGraph
from kinforge.model.instance import Pose as InstancePose
from kinforge.model.joint import Joint
from kinforge.model.numeric import check_vector


@dataclass(frozen=True)
class CompiledInstance:
    """
    Metadata for an instantiated assembly.
    """

    name: str
    namespace: Optional[str]
    root_body: str
    pose: Optional[InstancePose] = None
    initial_joints: Optional[Dict[str, float]] = None


@dataclass
class CompiledModel:
    """
    Flattened model produced by the compiler.
    """

    bodies: Dict[str, Body]
    joints: Dict[str, Joint]
    frames: Dict[str, Frame]
    instances: Dict[str, CompiledInstance]

    def validate(self) -> None:
        """Check the complete model, including state attached during lowering."""
        self.validate_values()
        graph = self.graph()
        roots = set(graph.roots())
        if not self.instances and len(roots) != 1:
            raise ValueError(f"Expected one implicit root, found {sorted(roots)}")
        for inst in self.instances.values():
            if inst.root_body not in roots:
                raise ValueError(
                    f"Instance {inst.name!r} has invalid root {inst.root_body!r}"
                )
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
            for name, value in (inst.initial_joints or {}).items():
                key = f"{inst.namespace}/{name}" if inst.namespace else name
                if "/" in name or key not in self.joints:
                    raise ValueError(
                        f"Unknown initial joint {name!r} for {inst.name!r}"
                    )
                self.joints[key].validate_state(value)

    def graph(self) -> KinematicGraph:
        g = KinematicGraph(bodies=self.bodies, joints=self.joints)
        g.validate()
        return g
