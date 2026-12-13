from __future__ import annotations

from typing import Dict, Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator

from kinforge.errors import Diagnostic, pointer
from kinforge.model.numeric import check_state
from kinforge.parser.diagnostics import ReferenceIssues
from kinforge.parser.identities import declaration_issues
from kinforge.parser.models_v0 import Assembly, ModelDef, Pose


class InstanceV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    assembly: str
    namespace: Optional[str] = None
    pose: Optional[Pose] = None

    # NEW in v1:
    initial_joints: Dict[str, FiniteFloat] = Field(default_factory=dict)


def reference_issues(
    model: ModelDef, assemblies: Sequence[Assembly], instances: Sequence[InstanceV1]
) -> list[Diagnostic]:
    """Check names and initial joint values shared by every 1.x document."""
    joints = {j.name: j for j in model.joints}
    members = {a.name: set(a.joints) for a in assemblies}
    issues = declaration_issues(model, list(assemblies))
    for i, inst in enumerate(instances):
        if getattr(inst, "component", None) is not None:
            continue  # schema 1.1: checked against the bound component at compile
        if getattr(inst, "assembly", "") is None:
            continue  # schema 1.1: a placement with neither is reported as KF209
        for name, value in inst.initial_joints.items():
            path = pointer("instances", i, "initial_joints", name)
            if name not in joints:
                issues.append(
                    Diagnostic(
                        path,
                        "KF203",
                        f"instance {inst.name!r} initial_joints references unknown joint {name!r}",
                        related=(pointer("model", "joints"),),
                    )
                )
                continue
            if inst.assembly in members and name not in members[inst.assembly]:
                issues.append(
                    Diagnostic(
                        path,
                        "KF206",
                        f"Joint {name!r} is outside assembly {inst.assembly!r}",
                    )
                )
                continue
            joint = joints[name]
            limits = joint.limits
            try:
                check_state(
                    value,
                    joint.type,
                    limits.lower if limits else None,
                    limits.upper if limits else None,
                )
            except ValueError as exc:
                issues.append(Diagnostic(path, "KF103", str(exc)))
    return issues


class DocumentV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal["1.0"]
    model: ModelDef
    assemblies: list[Assembly] = Field(default_factory=list)
    instances: list[InstanceV1] = Field(default_factory=list)

    @model_validator(mode="after")
    def _basic_checks(self) -> "DocumentV1":
        issues = reference_issues(self.model, self.assemblies, self.instances)
        if issues:
            raise ReferenceIssues(issues)
        return self
