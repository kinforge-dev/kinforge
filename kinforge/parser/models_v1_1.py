"""Schema 1.1: version 1.0 plus optional body ``inertial``, geometry ``origin`` and instance ``static``."""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Literal, Optional, Tuple

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    PrivateAttr,
    StrictBool,
    model_validator,
)

from kinforge.errors import Diagnostic, pointer
from kinforge.limits import DEFAULT_LIMITS, Limits
from kinforge.model.inertia import Inertial, InertialRequest
from kinforge.model.pose import Pose as ModelPose
from kinforge.parser.diagnostics import ReferenceIssues
from kinforge.parser.identities import invalid_segment
from kinforge.parser.models_v0 import (
    Assembly,
    Body,
    Geometry,
    Joint,
    JointLimits,
    ModelDef,
    Pose,
)
from kinforge.parser.models_v1 import InstanceV1, reference_issues

if TYPE_CHECKING:
    from kinforge.importers.sdf_model import SdfModelInfo
    from kinforge.parser.components import LoadedComponent

_REFERENCE = re.compile(r"^([A-Za-z][A-Za-z0-9_]*)@([0-9]+(?:\.[0-9]+)*)$")


class InertialV11(BaseModel):
    """Mass properties about the centre of mass, in kg and kg*m^2.

    The tensor components are expressed in the axes of the centre-of-mass
    frame ``pose``, which is relative to the body frame. The three products of
    inertia default to zero.

    Instead of a tensor an author may write ``"from": "collision"`` (or
    ``"visual"``): the tensor is then derived for a uniform solid from that
    primitive, and the centre of mass and its axes are the primitive's own
    placement. A tensor written out always wins, so ``from`` next to ``ixx``,
    ``iyy`` and ``izz`` has no effect. ``pose`` and the products of inertia
    belong to a written tensor and are refused without one.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    mass: float = Field(gt=0, allow_inf_nan=False)
    pose: Optional[Pose] = None
    # Required unless ``from`` is given; the default is never validated, so an
    # explicit null is still a type error at the field.
    ixx: FiniteFloat = None  # type: ignore[assignment]
    iyy: FiniteFloat = None  # type: ignore[assignment]
    izz: FiniteFloat = None  # type: ignore[assignment]
    ixy: FiniteFloat = 0.0
    ixz: FiniteFloat = 0.0
    iyz: FiniteFloat = 0.0
    derive_from: Optional[Literal["collision", "visual"]] = Field(
        default=None, alias="from"
    )

    @property
    def has_tensor(self) -> bool:
        return self.ixx is not None

    def to_model(self) -> Inertial | InertialRequest:
        if not self.has_tensor:
            assert self.derive_from is not None  # checked by the validator
            return InertialRequest(self.mass, self.derive_from)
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
        diagonal = [v is not None for v in (self.ixx, self.iyy, self.izz)]
        if any(diagonal) and not all(diagonal):
            raise ValueError("give ixx, iyy and izz together, or use from")
        if not all(diagonal):
            if self.derive_from is None:
                raise ValueError("an inertial needs ixx, iyy and izz, or from")
            if self.pose is not None or self.model_fields_set & {"ixy", "ixz", "iyz"}:
                raise ValueError(
                    "pose and the products of inertia go with a written tensor, "
                    "not with from"
                )
            return self
        model = self.to_model()
        assert isinstance(model, Inertial)
        model.validate()
        return self


class GeometryV11(Geometry):
    """A geometry that may say where it sits in its body (a URDF ``<origin>``)."""

    origin: Optional[Pose] = None


class BodyV11(Body):
    inertial: Optional[InertialV11] = None
    visual: Optional[GeometryV11] = None
    collision: Optional[GeometryV11] = None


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
    limits: Optional[JointLimitsV11] = None


class ModelDefV11(ModelDef):
    bodies: List[BodyV11]  # type: ignore[assignment]
    joints: List[JointV11] = Field(default_factory=list)  # type: ignore[assignment]


class ComponentRef(BaseModel):
    """A component the document depends on: a pinned name, version and local path."""

    model_config = ConfigDict(extra="forbid")

    name: str
    version: str
    path: str


class RepeatSpec(BaseModel):
    """Place one assembly or component ``count`` times, ``spacing`` apart.

    ``count`` is checked when the document compiles (KF308), so a bad count is
    reported at its own pointer with the limit that it broke.
    """

    model_config = ConfigDict(extra="forbid")

    count: Any
    spacing: Tuple[FiniteFloat, FiniteFloat, FiniteFloat]


class AttachSpec(BaseModel):
    """Place a placement so that its ``port`` meets ``parent`` (``instance/name``).

    ``mate`` is the pose of the child port in the parent port's basis.
    """

    model_config = ConfigDict(extra="forbid")

    parent: str
    port: str
    mate: Optional[Pose] = None


class ExternalModelSpec(BaseModel):
    """An existing SDF model placed as an opaque ``<include>`` (not imported).

    ``uri`` is a local path (or ``model://name`` under the document's directory) to an
    SDF file or a model directory. ``anchors`` names links, frames or joints of that
    model the author means to refer to; each must exist in the file.
    """

    model_config = ConfigDict(extra="forbid")

    name: str
    uri: str
    pose: Optional[Pose] = None
    anchors: List[str] = Field(default_factory=list)


class InstanceV11(InstanceV1):
    # The instance never moves in simulation.
    static: StrictBool = False
    # A placement names an assembly or a component, never both.
    assembly: Optional[str] = None  # type: ignore[assignment]
    component: Optional[str] = None
    parameters: Dict[str, Any] = Field(default_factory=dict)
    # Expands to ``<name>_0000`` ... each offset by ``index * spacing``.
    repeat: Optional[RepeatSpec] = None
    # Mate a port of this placement to a port or frame of another placement.
    attach: Optional[AttachSpec] = None


class DocumentV11(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal["1.1"]
    components: List[ComponentRef] = Field(default_factory=list)
    model: ModelDefV11
    assemblies: list[Assembly] = Field(default_factory=list)
    instances: list[InstanceV11] = Field(default_factory=list)
    external_models: List[ExternalModelSpec] = Field(default_factory=list)

    _loaded: Dict[tuple[str, str], "LoadedComponent"] = PrivateAttr(
        default_factory=dict
    )
    _externals: Dict[str, "SdfModelInfo"] = PrivateAttr(default_factory=dict)

    @property
    def loaded_components(self) -> Dict[tuple[str, str], "LoadedComponent"]:
        """Component files read when the document was loaded, by (name, version)."""
        return self._loaded

    @property
    def loaded_externals(self) -> Dict[str, "SdfModelInfo"]:
        """What was read of each external model when the document was loaded."""
        return self._externals

    def attach_externals(
        self, base_dir: Path | None, limits: Limits = DEFAULT_LIMITS
    ) -> None:
        from kinforge.parser.externals import load_externals

        self._externals = load_externals(self.external_models, base_dir, limits)

    def attach_components(
        self, base_dir: Path | None, limits: Limits = DEFAULT_LIMITS
    ) -> None:
        from kinforge.parser.components import load_components

        self._loaded = load_components(self.components, base_dir, limits)

    @model_validator(mode="after")
    def _basic_checks(self) -> "DocumentV11":
        issues = reference_issues(self.model, self.assemblies, self.instances)
        issues.extend(self._component_issues())
        issues.extend(self._external_issues())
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

    def _external_issues(self) -> list[Diagnostic]:
        issues: list[Diagnostic] = []
        placed = {inst.name: i for i, inst in enumerate(self.instances)}
        first: dict[str, int] = {}
        for i, spec in enumerate(self.external_models):
            here = pointer("external_models", i, "name")
            if invalid_segment(spec.name):
                issues.append(
                    Diagnostic(
                        here, "KF204", f"Invalid external model name {spec.name!r}"
                    )
                )
            elif spec.name in first or spec.name in placed:
                other = (
                    pointer("external_models", first[spec.name], "name")
                    if spec.name in first
                    else pointer("instances", placed[spec.name], "name")
                )
                issues.append(
                    Diagnostic(
                        here,
                        "KF301",
                        f"Duplicate placement name {spec.name!r}",
                        related=(other,),
                        remedy="Give each placement and external model a distinct name.",
                    )
                )
            first.setdefault(spec.name, i)
        return issues

    def _component_issues(self) -> list[Diagnostic]:
        issues: list[Diagnostic] = []
        declared: dict[tuple[str, str], int] = {}
        for j, ref in enumerate(self.components):
            key = (ref.name, ref.version)
            if key in declared:
                issues.append(
                    Diagnostic(
                        pointer("components", j),
                        "KF209",
                        f"component {ref.name}@{ref.version} is declared twice",
                        related=(pointer("components", declared[key]),),
                    )
                )
            declared.setdefault(key, j)
        for i, inst in enumerate(self.instances):
            here = pointer("instances", i)
            if (inst.assembly is None) == (inst.component is None):
                issues.append(
                    Diagnostic(
                        here,
                        "KF209",
                        f"instance {inst.name!r} needs exactly one of "
                        "'assembly' and 'component'",
                    )
                )
                continue
            if inst.component is None:
                if inst.parameters:
                    issues.append(
                        Diagnostic(
                            pointer("instances", i, "parameters"),
                            "KF209",
                            f"instance {inst.name!r} gives parameters but "
                            "places an assembly",
                            remedy="Parameters belong to component placements.",
                        )
                    )
                continue
            match = _REFERENCE.match(inst.component)
            if match is None or (match[1], match[2]) not in declared:
                issues.append(
                    Diagnostic(
                        pointer("instances", i, "component"),
                        "KF209",
                        f"component {inst.component!r} is not declared; "
                        "expected 'name@version' of an entry in 'components'",
                        related=(pointer("components"),),
                    )
                )
        return issues
