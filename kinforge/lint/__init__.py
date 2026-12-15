"""Optional advisories for compiled Kinforge models.

KFL5xx codes identify lint findings. Pass already parsed settings to
`run_rules`, for example `{"rules": {"KFL501": {"severity": "error"}}}`.
"""

import json
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import asdict, dataclass, field, replace
from math import hypot, isclose, isfinite
from os import PathLike
from pathlib import Path
from types import MappingProxyType
from typing import Literal

from kinforge.compiler.compiled import CompiledModel
from kinforge.errors import Diagnostic, SchemaValidationError, pointer
from kinforge.lint import physical

Severity = Literal["warning", "error"]
Check = Callable[..., Iterable[Diagnostic]]
Match = tuple[str, str, str]


@dataclass(frozen=True)
class Rule:
    """Public metadata and check for one built-in rule."""

    code: str
    default_severity: Severity
    summary: str
    fix: str
    check: Check
    options: Mapping[str, float] = field(default_factory=lambda: MappingProxyType({}))
    default_enabled: bool = True


@dataclass(frozen=True)
class LintReport:
    """Sorted findings and the number of enabled rules evaluated."""

    rules_evaluated: int
    findings: tuple[Diagnostic, ...]

    def to_json(self) -> str:
        """Versioned JSON: ``{"version": 1, "rules_evaluated": N, "findings": [...]}``."""
        return json.dumps(
            {
                "version": 1,
                "rules_evaluated": self.rules_evaluated,
                "findings": [asdict(f) for f in self.findings],
            },
            sort_keys=True,
            indent=2,
        )


def _bad_config(path: str, message: str) -> SchemaValidationError:
    """Invalid lint settings are user input: a coded error, never a bare ValueError."""
    return SchemaValidationError(diagnostics=(Diagnostic(path, "KF110", message),))


def load_config(path: str | PathLike[str]) -> dict[str, object]:
    """Read a JSON lint configuration file; ``run_rules`` validates its content."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        issue = Diagnostic("", "KF101", f"Failed to read lint configuration: {exc}")
        raise SchemaValidationError(diagnostics=(issue,)) from exc
    if not isinstance(data, dict):
        raise _bad_config("", "Lint configuration must be a JSON object")
    return data


def _rule(
    code: str,
    severity: Severity,
    summary: str,
    fix: str,
    matches: Callable[..., Iterable[Match]],
    options: Mapping[str, float] | None = None,
    default_enabled: bool = True,
) -> Rule:
    def check(
        model: CompiledModel, overrides: Mapping[str, float] | None = None
    ) -> Iterator[Diagnostic]:
        sources = {}
        for instance in model.instances.values():
            if instance.sources:
                placement = instance.sources.get("instance")
                for key, source in instance.sources.items():
                    if key != "instance":
                        sources[key] = (source, placement)
        found = (
            matches(model)
            if options is None
            else matches(model, {**options, **(overrides or {})})
        )
        for kind, key, message in found:
            flat = pointer(kind, key)
            source, placement = sources.get(f"{kind}/{key}", (flat, None))
            related = tuple(
                path
                for path in (flat, placement)
                if path is not None and path != source
            )
            yield Diagnostic(source, code, message, related, fix, severity)

    return Rule(
        code,
        severity,
        summary,
        fix,
        check,
        MappingProxyType(dict(options or {})),
        default_enabled,
    )


def _missing_mass(model: CompiledModel) -> Iterator[Match]:
    for key, body in model.bodies.items():
        if body.mass is None and body.inertial is None:
            yield (
                "bodies",
                key,
                f"Body {key!r} has no mass. SDF defaults to 1.0 kg and URDF omits mass",
            )


def _missing_limits(model: CompiledModel) -> Iterator[Match]:
    for key, joint in model.joints.items():
        limits = joint.limits
        if joint.type != "fixed" and (
            limits is None or (limits.lower is None and limits.upper is None)
        ):
            yield "joints", key, f"Movable joint {key!r} has no position limits"


def _non_unit_axis(model: CompiledModel) -> Iterator[Match]:
    for key, joint in model.joints.items():
        if joint.axis is not None:
            norm = hypot(*joint.axis)
            if not isclose(norm, 1.0, rel_tol=1e-6):
                yield "joints", key, f"Joint {key!r} has a non-unit axis (norm {norm:.9g})"


def _missing_collision(model: CompiledModel) -> Iterator[Match]:
    for key, body in model.bodies.items():
        if body.collision is None:
            yield "bodies", key, f"Body {key!r} has no collision geometry"


def _massless_moving_body(model: CompiledModel) -> Iterator[Match]:
    for key, joint in model.joints.items():
        if joint.type != "fixed" and model.bodies[joint.child].mass == 0:
            yield (
                "bodies",
                joint.child,
                f"Body {joint.child!r} has zero mass and is the child of movable joint {key!r}",
            )


def _attached_below_movable_joint(model: CompiledModel) -> Iterator[Match]:
    """A mated placement stays where it was mated when its parent port can move."""
    parent_of = {j.child: (key, j) for key, j in model.joints.items()}
    for name, inst in model.instances.items():
        port = inst.attached_to
        if port is None:
            continue
        body = model.frames[port].attached_to if port in model.frames else port
        movable = None
        while body in parent_of:
            key, joint = parent_of[body]
            if joint.type != "fixed":
                movable = key
                break
            body = joint.parent
        if movable is not None:
            yield (
                "bodies",
                inst.root_body,
                f"Placement {name!r} is mated to {port!r}, which moves with joint "
                f"{movable!r}; the placement is positioned once at the initial "
                "state and does not follow that joint",
            )


def _case_only_frame_name(model: CompiledModel) -> Iterator[Match]:
    bodies: dict[tuple[str, str], list[str]] = defaultdict(list)
    for key in model.bodies:
        namespace, _, local = key.rpartition("/")
        bodies[namespace, local.casefold()].append(key)
    for key in model.frames:
        namespace, _, local = key.rpartition("/")
        for body in bodies[namespace, local.casefold()]:
            if body != key:
                yield "frames", key, f"Frame {key!r} differs from body {body!r} only in case"


RULES: Mapping[str, Rule] = MappingProxyType(
    {
        rule.code: rule
        for rule in (
            _rule(
                "KFL501",
                "warning",
                "Missing mass can produce different export defaults.",
                "Specify the body's mass explicitly.",
                _missing_mass,
            ),
            _rule(
                "KFL502",
                "warning",
                "Movable joints without limits have unbounded travel.",
                "Specify the intended position limits.",
                _missing_limits,
            ),
            _rule(
                "KFL503",
                "warning",
                "Joint axes should be unit vectors for consistent interpretation.",
                "Normalize the axis to length 1.",
                _non_unit_axis,
            ),
            _rule(
                "KFL504",
                "warning",
                "Bodies without collision geometry cannot make contact.",
                "Add collision geometry if the body should make contact.",
                _missing_collision,
            ),
            _rule(
                "KFL505",
                "error",
                "A massless moving body can make dynamics ill-defined.",
                "Specify a positive mass for the moving body.",
                _massless_moving_body,
            ),
            _rule(
                "KFL506",
                "warning",
                "Case-only names are easy to confuse when referring to links.",
                "Rename the frame or body to a distinct name.",
                _case_only_frame_name,
            ),
            _rule(
                "KFL507",
                "warning",
                "Mass and primitive volume imply an implausible density.",
                "Check the mass or the size, or suppress with a reason for a proxy.",
                physical.implausible_density,
                physical.DENSITY_OPTIONS,
            ),
            _rule(
                "KFL508",
                "warning",
                "A scale on a box, sphere or cylinder is ignored by both exporters.",
                "Fold the scale into the size, radius or length.",
                physical.ignored_primitive_scale,
            ),
            _rule(
                "KFL509",
                "warning",
                "A mesh scale with a zero or negative component collapses or mirrors it.",
                "Use a positive scale on every axis.",
                physical.degenerate_mesh_scale,
            ),
            _rule(
                "KFL510",
                "warning",
                "Visual and collision geometry differ in extent on the same body.",
                "Align the two geometries, or suppress with a reason for a proxy.",
                physical.mismatched_visual_collision,
                physical.EXTENT_OPTIONS,
            ),
            _rule(
                "KFL511",
                "warning",
                "A primitive dimension is implausibly small or large.",
                "Check the units (metres) and the size, or suppress with a reason.",
                physical.implausible_dimension,
                physical.DIMENSION_OPTIONS,
            ),
            _rule(
                "KFL512",
                "warning",
                "A mesh has no measurable bounds, so size checks cannot run on it.",
                "Review the mesh scale and placement by hand, or suppress with a reason.",
                physical.mesh_bounds_unavailable,
            ),
            _rule(
                "KFL513",
                "warning",
                "A body with mass has no authored inertial tensor.",
                "Add an inertial (schema 1.1), or suppress with a reason.",
                physical.inertia_unavailable,
                default_enabled=False,
            ),
            _rule(
                "KFL514",
                "warning",
                "A mated placement does not follow a parent port that moves.",
                "Mate to a port above every movable joint, or suppress with a reason.",
                _attached_below_movable_joint,
            ),
            _rule(
                "KFL515",
                "warning",
                "Visual and collision primitive centres are offset on the same body.",
                "Align the centres, or suppress with a reason for a proxy.",
                physical.visual_collision_offset,
                physical.OFFSET_OPTIONS,
            ),
        )
    }
)


@dataclass(frozen=True)
class _Suppression:
    code: str
    selector: str

    def matches(self, finding: Diagnostic, placements: Mapping[str, str]) -> bool:
        if self.code != finding.code:
            return False
        paths = (finding.pointer, *finding.related)
        # An instance name selects everything placed by that instance.
        instance = placements.get(self.selector)
        return (
            self.selector in paths
            or (instance is not None and instance in paths)
            or any(
                pointer(kind, self.selector) in paths
                for kind in ("bodies", "joints", "frames")
            )
        )


def _rule_options(
    config: object,
) -> dict[str, tuple[bool, Severity, dict[str, float]]]:
    if not isinstance(config, Mapping):
        raise _bad_config("/rules", "Lint rules must be a mapping")
    options = {}
    for code, settings in config.items():
        if code not in RULES:
            raise _bad_config(
                pointer("rules", str(code)), f"Unknown lint rule {code!r}"
            )
        if not isinstance(settings, Mapping) or settings.keys() - {
            "enabled",
            "severity",
            "options",
        }:
            raise _bad_config(
                pointer("rules", code),
                f"Expected enabled, severity and/or options settings for {code}",
            )
        enabled = settings.get("enabled", RULES[code].default_enabled)
        severity = settings.get("severity", RULES[code].default_severity)
        if not isinstance(enabled, bool) or severity not in ("warning", "error"):
            raise _bad_config(
                pointer("rules", code),
                f"Expected boolean enabled and warning or error severity for {code}",
            )
        options[code] = (enabled, severity, _thresholds(code, settings))
    return options


def _thresholds(code: str, settings: Mapping[str, object]) -> dict[str, float]:
    """Validate a rule's ``options`` against the thresholds it declares."""
    given = settings.get("options", {})
    where = pointer("rules", code, "options")
    if not isinstance(given, Mapping) or given.keys() - RULES[code].options.keys():
        known = ", ".join(sorted(RULES[code].options)) or "none"
        raise _bad_config(where, f"Options for {code} must be a mapping of: {known}")
    for name, value in given.items():
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not isfinite(value)
            or value <= 0
        ):
            raise _bad_config(
                pointer("rules", code, "options", name),
                f"Option {name!r} of {code} must be a positive finite number",
            )
    merged = {**RULES[code].options, **given}
    for low, high in (
        ("min_density", "max_density"),
        ("min_dimension", "max_dimension"),
    ):
        if merged.get(low, 0) > merged.get(high, float("inf")):
            raise _bad_config(where, f"{low} must not exceed {high} for {code}")
    return {k: float(v) for k, v in given.items()}


def _suppressions(config: object) -> list[_Suppression]:
    if not isinstance(config, (list, tuple)):
        raise _bad_config("/suppressions", "Lint suppressions must be a list")
    suppressions = []
    for i, entry in enumerate(config):
        if not isinstance(entry, Mapping) or entry.keys() != {
            "code",
            "selector",
            "reason",
        }:
            raise _bad_config(
                pointer("suppressions", i),
                "Each lint suppression requires code, selector and reason",
            )
        code, selector, reason = entry["code"], entry["selector"], entry["reason"]
        if not isinstance(code, str) or code not in RULES:
            raise _bad_config(
                pointer("suppressions", i, "code"), f"Unknown lint rule {code!r}"
            )
        if (
            not isinstance(selector, str)
            or not isinstance(reason, str)
            or not reason.strip()
        ):
            raise _bad_config(
                pointer("suppressions", i),
                "Lint suppressions require a string selector and a non-empty reason",
            )
        suppressions.append(_Suppression(code, selector))
    return suppressions


def run_rules(
    model: CompiledModel, config: Mapping[str, object] | None = None
) -> LintReport:
    """Evaluate enabled rules and return findings in Diagnostic sort order.

    Config accepts a `rules` mapping of codes to enabled/severity/options overrides and
    a `suppressions` list of code, selector and reason mappings. A selector may
    be a flattened entity key, its JSON pointer, the placement source pointer or
    an instance name.
    An unmatched suppression of an enabled rule produces a KFL500 warning.
    Invalid settings raise ``SchemaValidationError`` with code KF110.
    """
    model.validate()
    config = {} if config is None else config
    if config.keys() - {"rules", "suppressions"}:
        raise _bad_config("", "Lint configuration accepts only rules and suppressions")
    options = _rule_options(config.get("rules", {}))
    suppressions = _suppressions(config.get("suppressions", []))
    placements = {
        name: inst.sources["instance"]
        for name, inst in model.instances.items()
        if inst.sources and "instance" in inst.sources
    }
    matched: set[int] = set()
    disabled: set[str] = set()
    evaluated = 0
    findings = []
    for code, rule in RULES.items():
        enabled, severity, overrides = options.get(
            code, (rule.default_enabled, rule.default_severity, {})
        )
        if not enabled:
            disabled.add(code)
        else:
            evaluated += 1
            for finding in rule.check(model, overrides):
                matches = {
                    i
                    for i, suppression in enumerate(suppressions)
                    if suppression.matches(finding, placements)
                }
                matched.update(matches)
                if not matches:
                    findings.append(replace(finding, severity=severity))
    for i, suppression in enumerate(suppressions):
        # A rule that is switched off cannot match, so its suppressions are not stale.
        if i not in matched and suppression.code not in disabled:
            findings.append(
                Diagnostic(
                    pointer("suppressions", i),
                    "KFL500",
                    f"Suppression for {suppression.code} at {suppression.selector!r} matched no finding",
                    severity="warning",
                )
            )
    return LintReport(evaluated, tuple(sorted(findings)))
