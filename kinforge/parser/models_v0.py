from __future__ import annotations

from typing import Annotated, List, Literal, Optional

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    field_validator,
    model_validator,
)

from kinforge.errors import Diagnostic, pointer
from kinforge.model.numeric import check_axis, check_limits
from kinforge.parser.diagnostics import ReferenceIssues
from kinforge.parser.identities import declaration_issues

Vec3 = List[FiniteFloat]
Dimension = Annotated[FiniteFloat, Field(gt=0)]


class Pose(BaseModel):
    model_config = ConfigDict(extra="forbid")

    xyz: Optional[Vec3] = None
    rpy: Optional[Vec3] = None

    @field_validator("xyz", "rpy")
    @classmethod
    def _vec3_len(cls, v: Optional[Vec3]) -> Optional[Vec3]:
        if v is None:
            return v
        if len(v) != 3:
            raise ValueError("must be a 3-element array")
        return v


GeometryType = Literal["box", "sphere", "cylinder", "mesh"]


class Geometry(BaseModel):
    """
    Semantic geometry. Not XML-shaped.
    """

    model_config = ConfigDict(extra="forbid")

    type: GeometryType
    # box
    size: Optional[List[Dimension]] = None
    # sphere / cylinder
    radius: Optional[Dimension] = None
    length: Optional[Dimension] = None
    # mesh
    uri: Optional[str] = None
    scale: Optional[Vec3] = None  # mesh scale

    @field_validator("size", "scale")
    @classmethod
    def _vec3_len(cls, v: Optional[Vec3]) -> Optional[Vec3]:
        if v is None:
            return v
        if len(v) != 3:
            raise ValueError("must be a 3-element array")
        return v

    @model_validator(mode="after")
    def _validate_by_type(self) -> "Geometry":
        t = self.type
        if t == "box":
            if self.size is None:
                raise ValueError("box geometry requires 'size': [x,y,z]")
        elif t == "sphere":
            if self.radius is None:
                raise ValueError("sphere geometry requires 'radius'")
        elif t == "cylinder":
            if self.radius is None or self.length is None:
                raise ValueError("cylinder geometry requires 'radius' and 'length'")
        elif t == "mesh":
            if not self.uri:
                raise ValueError("mesh geometry requires 'uri'")
            # scale optional; default to [1,1,1] in exporter
        return self


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    mass: Optional[FiniteFloat] = Field(default=None, ge=0.0)

    visual: Optional[Geometry] = None
    collision: Optional[Geometry] = None

    # future fields (v1+): inertia, material, friction, etc.


JointType = Literal["fixed", "revolute", "prismatic"]


class JointLimits(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lower: Optional[FiniteFloat] = None
    upper: Optional[FiniteFloat] = None

    @model_validator(mode="after")
    def _ordered(self) -> "JointLimits":
        check_limits(self.lower, self.upper)
        return self


class Joint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    type: JointType
    parent: str
    child: str

    axis: Optional[Vec3] = None
    origin: Optional[Pose] = None
    limits: Optional[JointLimits] = None

    @field_validator("axis")
    @classmethod
    def _validate_axis(cls, v: Optional[Vec3]) -> Optional[Vec3]:
        if v is None:
            return v
        check_axis(v)
        return v

    @model_validator(mode="after")
    def _validate_joint(self) -> "Joint":
        # Axis required for revolute/prismatic (v0 rule)
        if self.type in ("revolute", "prismatic") and self.axis is None:
            raise ValueError(f"{self.type} joint requires 'axis'")
        return self


class Frame(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    attached_to: str
    pose: Optional[Pose] = None


class ModelDef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bodies: List[Body]
    joints: List[Joint] = Field(default_factory=list)
    frames: List[Frame] = Field(default_factory=list)


class Assembly(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    root: str
    bodies: List[str]
    joints: List[str] = Field(default_factory=list)


class Instance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    assembly: str
    namespace: Optional[str] = None
    pose: Optional[Pose] = None


class DocumentV0(BaseModel):
    """
    This is the top-level input format Kinforge v0 consumes.
    """

    model_config = ConfigDict(extra="forbid")

    version: Literal["0.1"]
    model: ModelDef
    assemblies: List[Assembly] = Field(default_factory=list)
    instances: List[Instance] = Field(default_factory=list)

    def validate_body_references(self) -> None:
        body_set = {b.name for b in self.model.bodies}
        issues = []
        for i, joint in enumerate(self.model.joints):
            for field, name in (("parent", joint.parent), ("child", joint.child)):
                if name not in body_set:
                    issues.append(
                        Diagnostic(
                            pointer("model", "joints", i, field),
                            "KF201",
                            f"joint {joint.name!r} {field} {name!r} not found in bodies",
                            remedy="Use a declared body name.",
                        )
                    )
            if joint.parent == joint.child:
                issues.append(
                    Diagnostic(
                        pointer("model", "joints", i, "child"),
                        "KF202",
                        f"joint {joint.name!r} parent and child cannot be the same",
                        related=(pointer("model", "joints", i, "parent"),),
                    )
                )
        for i, frame in enumerate(self.model.frames):
            if frame.attached_to not in body_set:
                issues.append(
                    Diagnostic(
                        pointer("model", "frames", i, "attached_to"),
                        "KF201",
                        f"frame {frame.name!r} attached_to {frame.attached_to!r} not found in bodies",
                        remedy="Use a declared body name.",
                    )
                )
        if issues:
            raise ReferenceIssues(issues)

    def _validate_assembly_references(
        self, assemblies: List[Assembly], body_set: set[str], joints_set: set[str]
    ) -> None:
        for a in assemblies:
            if a.root not in set(a.bodies):
                raise ValueError(
                    f"assembly {a.name!r} root {a.root!r} must be included in its bodies list"
                )
            for bn in a.bodies:
                if bn not in body_set:
                    raise ValueError(
                        f"assembly {a.name!r} references unknown body {bn!r}"
                    )
            for jn in a.joints:
                if jn not in joints_set:
                    raise ValueError(
                        f"assembly {a.name!r} references unknown joint {jn!r}"
                    )

    def _validate_instance_references(
        self, instances: List[Instance], assembly_set: set[str]
    ) -> None:
        for inst in instances:
            if inst.assembly not in assembly_set:
                raise ValueError(
                    f"instance {inst.name!r} references unknown assembly {inst.assembly!r}"
                )

    @model_validator(mode="after")
    def _cross_reference_validation(self) -> "DocumentV0":
        issues = declaration_issues(self.model, self.assemblies)
        if issues:
            raise ReferenceIssues(issues)
        body_set = {b.name for b in self.model.bodies}
        joints_set = {j.name for j in self.model.joints}
        assembly_names = {a.name for a in self.assemblies}

        self.validate_body_references()
        self._validate_assembly_references(self.assemblies, body_set, joints_set)
        self._validate_instance_references(self.instances, assembly_names)

        return self
