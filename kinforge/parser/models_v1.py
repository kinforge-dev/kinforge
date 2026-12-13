from __future__ import annotations

from typing import Dict, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from kinforge.errors import Diagnostic, pointer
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
    initial_joints: Dict[str, float] = Field(default_factory=dict)


class DocumentV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal["1.0"]
    model: ModelDef
    assemblies: list[Assembly] = Field(default_factory=list)
    instances: list[InstanceV1] = Field(default_factory=list)

    @model_validator(mode="after")
    def _basic_checks(self) -> "DocumentV1":
        joint_names = {j.name for j in self.model.joints}
        issues = declaration_issues(self.model, self.assemblies)
        for i, inst in enumerate(self.instances):
            for name in inst.initial_joints:
                if name not in joint_names:
                    issues.append(
                        Diagnostic(
                            pointer("instances", i, "initial_joints", name),
                            "KF203",
                            f"instance {inst.name!r} initial_joints references unknown joint {name!r}",
                            related=(pointer("model", "joints"),),
                        )
                    )
        if issues:
            raise ReferenceIssues(issues)
        return self
