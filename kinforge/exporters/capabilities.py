"""What each export target can and cannot represent, and a preflight over it.

The table in ``CAPABILITIES`` is the single source of truth. ``preflight``
reads it and reports every feature of a compiled model that a target does not
carry over exactly. Exporters never change their output because of a finding;
they only refuse a model when a row is marked ``fatal``.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import Enum
from typing import Literal

from kinforge.compiler.compiled import CompiledModel
from kinforge.errors import Diagnostic, pointer, render_text
from kinforge.model.inertia import derive_uniform

CAPABILITIES_VERSION = 1

Target = Literal["sdf", "urdf"]
TARGETS: tuple[Target, ...] = ("sdf", "urdf")

logger = logging.getLogger(__name__)


class Mapping(str, Enum):
    """How faithfully a target carries a feature of the model."""

    exact = "exact"
    transformed = "transformed"
    approximated = "approximated"
    unsupported = "unsupported"


@dataclass(frozen=True)
class Capability:
    """One feature on one target.

    ``fatal`` marks a row for which the target cannot produce any output, so
    the exporter raises instead of writing a partial file.
    """

    feature: str
    target: Target
    mapping: Mapping
    reason: str
    remedy: str = ""
    fatal: bool = False


@dataclass(frozen=True)
class _Item:
    pointer: str
    detail: str = ""
    related: tuple[str, ...] = ()


_Detector = Callable[[CompiledModel, Target], Iterable[_Item]]


def _row(
    feature: str,
    target: Target,
    mapping: Mapping,
    reason: str,
    remedy: str = "",
    fatal: bool = False,
) -> Capability:
    return Capability(feature, target, mapping, reason, remedy, fatal)


_E, _T, _A, _U = (
    Mapping.exact,
    Mapping.transformed,
    Mapping.approximated,
    Mapping.unsupported,
)

CAPABILITIES: tuple[Capability, ...] = (
    _row(
        "implicit-model",
        "sdf",
        _U,
        "CompiledModel has no instances for SDF",
        "Declare an assembly and instance or use URDF for an implicit tree.",
        fatal=True,
    ),
    _row("implicit-model", "urdf", _E, "An implicit tree is one URDF robot"),
    _row("several-instances", "sdf", _E, "Several instances become one SDF world"),
    _row(
        "several-instances",
        "urdf",
        _U,
        "URDF merges every instance into one robot and cannot keep them apart",
        "Use SDF output, or build one instance at a time.",
    ),
    _row("instance-pose", "sdf", _E, "The instance pose is written on the SDF model"),
    _row(
        "instance-pose",
        "urdf",
        _U,
        "URDF has no place for an instance pose, so the placement is dropped",
        "Use SDF output to keep the placement.",
    ),
    _row("several-roots", "sdf", _E, "Each instance is its own SDF model"),
    _row(
        "several-roots",
        "urdf",
        _U,
        "A URDF robot is one tree, but this model has several root bodies",
        "Use SDF output, or build one instance at a time.",
    ),
    _row(
        "initial-joints",
        "sdf",
        _T,
        "Initial joint positions are not written to SDF, only to a sidecar "
        "joint_states.json file",
    ),
    _row(
        "initial-joints",
        "urdf",
        _T,
        "Initial joint positions are not written to URDF, only to a sidecar "
        "joint_states.json file",
    ),
    _row(
        "frames",
        "sdf",
        _T,
        "A frame becomes a link with a placeholder mass and a fixed joint",
    ),
    _row("frames", "urdf", _T, "A frame becomes a link with a fixed joint"),
    _row(
        "missing-mass",
        "sdf",
        _A,
        "A body without mass is written with a mass of 1.0 kg",
        "Set a mass on the body.",
    ),
    _row(
        "missing-mass",
        "urdf",
        _A,
        "A body without mass gets no inertial element, so the simulator picks a mass",
        "Set a mass on the body.",
    ),
    _row(
        "unknown-inertia",
        "sdf",
        _A,
        "A body with a mass but no inertia tensor is written with the mass alone, "
        "so the simulator chooses the inertia",
        "Give the body an inertial (schema 1.1), or derive one with "
        '"inertial": {"mass": <kg>, "from": "collision"} (or "visual").',
    ),
    _row(
        "unknown-inertia",
        "urdf",
        _A,
        "urdfdom needs an inertia tensor with the mass, so a body with a mass but "
        "no inertia tensor gets an approximate uniform-density tensor of its "
        "single primitive geometry, or no inertial element at all",
        "Give the body an inertial (schema 1.1), or derive one with "
        '"inertial": {"mass": <kg>, "from": "collision"} (or "visual").',
    ),
    _row(
        "external-model",
        "sdf",
        _T,
        "An external SDF model is placed as an <include>; its links, inertia, "
        "collisions, plugins and sensors are not inspected",
        "Queries and assertions can use the model pose and its declared anchors only.",
    ),
    _row(
        "external-model",
        "urdf",
        _A,
        "URDF cannot place an SDF model, so an external model is left out",
        "Use SDF output to keep it.",
    ),
    _row("limit-defaults", "sdf", _E, "Effort and velocity are not written"),
    _row(
        "limit-defaults",
        "urdf",
        _A,
        "URDF requires effort and velocity, which the source does not contain, "
        "so both are written as 1.0",
    ),
    _row("unlimited-joint", "sdf", _E, "A joint without limits is unbounded"),
    _row(
        "unlimited-joint",
        "urdf",
        _U,
        "A revolute or prismatic joint without limits has no limit element, "
        "which URDF requires",
        "Declare limits on the joint.",
    ),
    _row("mesh-uri", "sdf", _A, "SDF does not resolve package:// mesh URIs"),
    _row("mesh-uri", "urdf", _A, "URDF does not resolve model:// mesh URIs"),
    _row("instance-static", "sdf", _E, "The static flag is written on the SDF model"),
    _row(
        "instance-static",
        "urdf",
        _A,
        "URDF drops the instance's static flag",
        "Use SDF output to preserve static behavior.",
    ),
)


def _incoming_roots(model: CompiledModel) -> list[str]:
    children = {joint.child for joint in model.joints.values()}
    return [name for name in model.bodies if name not in children]


def _implicit_model(model: CompiledModel, target: Target) -> Iterable[_Item]:
    if not model.instances and not model.externals:
        yield _Item("/instances")


def _several_instances(model: CompiledModel, target: Target) -> Iterable[_Item]:
    if len(model.instances) > 1:
        names = ", ".join(sorted(model.instances))
        yield _Item("/instances", f"{len(model.instances)} instances ({names})")


def _is_identity(pose: object) -> bool:
    xyz = getattr(pose, "xyz", None) or (0.0, 0.0, 0.0)
    rpy = getattr(pose, "rpy", None) or (0.0, 0.0, 0.0)
    return not any(xyz) and not any(rpy)


def _instance_pose(model: CompiledModel, target: Target) -> Iterable[_Item]:
    for name, inst in model.instances.items():
        if inst.pose is not None and not _is_identity(inst.pose):
            yield _Item(pointer("instances", name, "pose"), f"instance {name!r}")


def _instance_static(model: CompiledModel, target: Target) -> Iterable[_Item]:
    for name, inst in model.instances.items():
        if inst.static:
            yield _Item(pointer("instances", name, "static"), f"instance {name!r}")


def _several_roots(model: CompiledModel, target: Target) -> Iterable[_Item]:
    roots = _incoming_roots(model)
    if len(roots) > 1:
        yield _Item(
            "/bodies",
            f"roots {', '.join(roots)}",
            tuple(pointer("bodies", root) for root in roots),
        )


def _initial_joints(model: CompiledModel, target: Target) -> Iterable[_Item]:
    for name, inst in model.instances.items():
        if not inst.initial_joints:
            continue
        members = model.members_for(name).joints
        local = sorted(inst.initial_joints)
        yield _Item(
            pointer("instances", name, "initial_joints"),
            f"instance {name!r} joints {', '.join(local)}",
            tuple(pointer("joints", members[j]) for j in local if j in members),
        )


def _frames(model: CompiledModel, target: Target) -> Iterable[_Item]:
    for key in model.frames:
        yield _Item(pointer("frames", key), f"frame {key!r}")


def _missing_mass(model: CompiledModel, target: Target) -> Iterable[_Item]:
    for key, body in model.bodies.items():
        if body.mass is None and body.inertial is None:
            yield _Item(pointer("bodies", key), f"body {key!r}")


def _unknown_inertia(model: CompiledModel, target: Target) -> Iterable[_Item]:
    for key, body in model.bodies.items():
        if body.inertial is not None or body.mass is None or not body.mass > 0:
            continue
        if target == "sdf":
            yield _Item(
                pointer("bodies", key), f"body {key!r}: only the mass is written"
            )
            continue
        derived = derive_uniform(body)
        if derived is None:
            note = "no single primitive geometry, so no inertial element and the mass is dropped"
        else:
            note = f"uniform density over its {derived[1]}, centre of mass included"
            geometry = body.collision or body.visual
            if geometry is not None and geometry.scale not in (None, (1.0, 1.0, 1.0)):
                note += "; the geometry's scale is ignored, as it is in the file"
        yield _Item(pointer("bodies", key), f"body {key!r}: {note}")


def _external_models(model: CompiledModel, target: Target) -> Iterable[_Item]:
    for name, external in model.externals.items():
        counts = Counter(kind for kind, _, _ in external.uninspected)
        listed = ", ".join(
            f"{count} {kind}{'s' if count != 1 else ''}"
            for kind, count in sorted(counts.items())
        )
        detail = f"external model {name!r} ({external.path})"
        if listed:
            detail += f": not inspected: {listed}"
        yield _Item(external.source or pointer("external_models", name), detail)


def _limited(model: CompiledModel, has_limits: bool) -> Iterable[_Item]:
    for key, joint in model.joints.items():
        if joint.type in ("revolute", "prismatic") and (
            (joint.limits is not None) == has_limits
        ):
            yield _Item(pointer("joints", key), f"joint {key!r}")


def _limit_defaults(model: CompiledModel, target: Target) -> Iterable[_Item]:
    """Joints with limits whose effort or velocity the source does not give."""
    for key, joint in model.joints.items():
        if joint.type not in ("revolute", "prismatic") or joint.limits is None:
            continue
        missing = [
            name
            for name in ("effort", "velocity")
            if getattr(joint.limits, name) is None
        ]
        if missing:
            yield _Item(
                pointer("joints", key), f"joint {key!r}: {' and '.join(missing)}"
            )


def _unlimited_joint(model: CompiledModel, target: Target) -> Iterable[_Item]:
    return _limited(model, False)


_UNRESOLVED = {"sdf": "package://", "urdf": "model://"}


def _mesh_uri(model: CompiledModel, target: Target) -> Iterable[_Item]:
    prefix = _UNRESOLVED[target]
    for key, body in model.bodies.items():
        for role, geom in (("visual", body.visual), ("collision", body.collision)):
            if geom and geom.type == "mesh" and (geom.uri or "").startswith(prefix):
                yield _Item(pointer("bodies", key, role), f"{role} mesh {geom.uri!r}")


# feature name -> (diagnostic code, detector). KF401 predates this table and
# keeps its number. KF412 belongs to URDF instance selection.
_FEATURES: dict[str, tuple[str, _Detector]] = {
    "implicit-model": ("KF401", _implicit_model),
    "several-instances": ("KF402", _several_instances),
    "instance-pose": ("KF403", _instance_pose),
    "several-roots": ("KF404", _several_roots),
    "initial-joints": ("KF405", _initial_joints),
    "frames": ("KF406", _frames),
    "missing-mass": ("KF407", _missing_mass),
    "limit-defaults": ("KF409", _limit_defaults),
    "unlimited-joint": ("KF410", _unlimited_joint),
    "mesh-uri": ("KF411", _mesh_uri),
    "instance-static": ("KF413", _instance_static),
    "unknown-inertia": ("KF414", _unknown_inertia),
    "external-model": ("KF415", _external_models),
}


def feature_code(feature: str) -> str:
    """Return the diagnostic code that reports ``feature``."""
    return _FEATURES[feature][0]


def feature_for(code: str) -> str:
    """Return the feature name behind a capability diagnostic code."""
    for feature, (known, _) in _FEATURES.items():
        if known == code:
            return feature
    raise KeyError(code)


def _scan(model: CompiledModel, target: Target, only_fatal: bool) -> list[Diagnostic]:
    findings: list[Diagnostic] = []
    for cap in CAPABILITIES:
        if cap.target != target or cap.mapping is Mapping.exact:
            continue
        if only_fatal and not cap.fatal:
            continue
        code, detect = _FEATURES[cap.feature]
        severity: Literal["error", "warning"] = (
            "error" if cap.mapping is Mapping.unsupported else "warning"
        )
        for item in detect(model, target):
            message = f"{cap.reason}: {item.detail}" if item.detail else cap.reason
            findings.append(
                Diagnostic(
                    item.pointer,
                    code,
                    message,
                    related=item.related,
                    remedy=cap.remedy,
                    severity=severity,
                )
            )
    return sorted(findings)


def preflight(model: CompiledModel, target: Target) -> list[Diagnostic]:
    """List everything ``target`` cannot carry over exactly, in a stable order.

    A finding is an ``error`` when the target cannot represent the feature at
    all and a ``warning`` otherwise. The model is not changed and nothing is
    written.
    """
    if target not in TARGETS:
        raise ValueError(f"Unknown target {target!r}")
    # When the target cannot produce output at all, nothing else is meaningful.
    return _scan(model, target, only_fatal=True) or _scan(
        model, target, only_fatal=False
    )


def blocking(model: CompiledModel, target: Target) -> list[Diagnostic]:
    """Findings for which the target cannot produce any output."""
    return _scan(model, target, only_fatal=True)


def log_findings(findings: Iterable[Diagnostic]) -> None:
    """Send findings to the logging module, never to stdout."""
    for item in findings:
        logger.warning("%s", render_text(item))


FEATURES: tuple[str, ...] = tuple(_FEATURES)


def violations(
    findings: Iterable[Diagnostic], allowed: Iterable[str] = ()
) -> list[Diagnostic]:
    """Findings that no allowed feature covers, as ``build --strict`` uses them."""
    allow = set(allowed)
    unknown = allow - set(FEATURES)
    if unknown:
        raise ValueError(f"Unknown feature {sorted(unknown)[0]!r}")
    return [item for item in findings if feature_for(item.code) not in allow]


def capabilities_markdown() -> str:
    """Render ``CAPABILITIES`` as the text of docs/target-capabilities.md."""
    rows = {(c.feature, c.target): c for c in CAPABILITIES}
    lines = [
        "# Target capabilities",
        "",
        "<!-- Generated by scripts/generate_target_capabilities.py from "
        "kinforge/exporters/capabilities.py. Do not edit by hand. -->",
        "",
        f"Capabilities table version {CAPABILITIES_VERSION}. Each row says how an "
        "exporter carries one feature of a compiled model:",
        "",
        "- `exact`: written as authored.",
        "- `transformed`: written in another form or place.",
        "- `approximated`: written with a value the source does not contain.",
        "- `unsupported`: not represented, so information is lost.",
        "",
        "`kinforge check FILE --target sdf|urdf` prints the findings for a file "
        "without writing anything. `kinforge build --strict` fails before "
        "writing on any finding that no `--allow FEATURE` covers.",
        "",
        "| Feature | Code | SDF | URDF |",
        "| --- | --- | --- | --- |",
    ]
    for feature in FEATURES:
        sdf, urdf = rows[(feature, "sdf")], rows[(feature, "urdf")]
        lines.append(
            f"| `{feature}` | {feature_code(feature)} "
            f"| {sdf.mapping.value} | {urdf.mapping.value} |"
        )
    lines += ["", "## Reasons", ""]
    for feature in FEATURES:
        lines += [f"### `{feature}` ({feature_code(feature)})", ""]
        for target in TARGETS:
            cap = rows[(feature, target)]
            text = f"- {target.upper()}, {cap.mapping.value}: {cap.reason}."
            if cap.remedy:
                text += f" {cap.remedy}"
            lines.append(text)
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"
