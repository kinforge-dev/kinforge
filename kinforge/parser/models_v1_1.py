"""Schema 1.1: version 1.0 plus optional body ``inertial`` and instance ``static``."""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    StrictBool,
    model_validator,
)

from kinforge.errors import Diagnostic, pointer
from kinforge.model.inertia import Inertial
from kinforge.model.pose import Pose as ModelPose
from kinforge.parser.diagnostics import ReferenceIssues
from kinforge.parser.models_v0 import Assembly, Body, Joint, JointLimits, ModelDef, Pose
from kinforge.parser.models_v1 import InstanceV1, reference_issues


class InertialV11(BaseModel):
    """Mass properties about the centre of mass, in kg and kg*m^2.

    The tensor components are expressed in the axes of the centre-of-mass
    frame ``pose``, which is relative to the body frame. The three products of
    inertia default to zero.
    """

    model_config = ConfigDict(extra="forbid")

    mass: float = Field(gt=0, allow_inf_nan=False)
    pose: Optional[Pose] = None
    ixx: FiniteFloat
    iyy: FiniteFloat
    izz: FiniteFloat
    ixy: FiniteFloat = 0.0
    ixz: FiniteFloat = 0.0
    iyz: FiniteFloat = 0.0

    def to_model(self) -> Inertial:
        com = None
        if self.pose is not None:
            xyz = tuple(self.pose.xyz) if self.pose.xyz is not None else None
            rpy = tuple(self.pose.rpy) if self.pose.rpy is not None else None
            com = ModelPose(xyz=xyz, rpy=rpy)  # type: ignore[arg-type]
        return Inertial(
            self.mass,
            self.ixx,
            self.iyy,
            self.izz,
            self.ixy,
            self.ixz,
            self.iyz,
            com,
        )

    @model_validator(mode="after")
    def _tensor_is_physical(self) -> "InertialV11":
        self.to_model().validate()
        return self


class BodyV11(Body):
    inertial: Optional[InertialV11] = None


class JointLimitsV11(JointLimits):
    """Position bounds plus optional effort (N·m or N) and velocity (rad/s or m/s)."""

    # Strict: a string or boolean is never a limit, as the JSON schema says.
    effort: Optional[float] = Field(
        default=None, ge=0, strict=True, allow_inf_nan=False
    )
    velocity: Optional[float] = Field(
        default=None, ge=0, strict=True, allow_inf_nan=False
    )


class JointV11(Joint):
    limits: Optional[JointLimitsV11] = None  # type: ignore[assignment]


class ModelDefV11(ModelDef):
    bodies: List[BodyV11]  # type: ignore[assignment]
    joints: List[JointV11] = Field(default_factory=list)  # type: ignore[assignment]


class InstanceV11(InstanceV1):
    # The instance never moves in simulation.
    static: StrictBool = False


class DocumentV11(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal["1.1"]
    model: ModelDefV11
    assemblies: list[Assembly] = Field(default_factory=list)
    instances: list[InstanceV11] = Field(default_factory=list)

    @model_validator(mode="after")
    def _basic_checks(self) -> "DocumentV11":
        issues = reference_issues(self.model, self.assemblies, self.instances)
        for i, body in enumerate(self.model.bodies):
            if (
                body.inertial is not None
                and body.mass is not None
                and body.mass != body.inertial.mass
            ):
                issues.append(
                    Diagnostic(
                        pointer("model", "bodies", i, "inertial", "mass"),
                        "KF103",
                        f"body {body.name!r} mass {body.mass} differs from "
                        f"inertial mass {body.inertial.mass}",
                        related=(pointer("model", "bodies", i, "mass"),),
                        remedy="Give one mass, or make both equal.",
                    )
                )
        if issues:
            raise ReferenceIssues(issues)
        return self
