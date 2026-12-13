"""Optional advisories for compiled Kinforge models.

KFL5xx codes identify lint findings. Pass already parsed settings to
`run_rules`, for example `{"rules": {"KFL501": {"severity": "error"}}}`.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from math import hypot, isclose
from types import MappingProxyType
from typing import Literal

from kinforge.compiler.compiled import CompiledModel
from kinforge.errors import Diagnostic, pointer

Severity = Literal["warning", "error"]
Check = Callable[[CompiledModel], Iterable[Diagnostic]]
Match = tuple[str, str, str]


@dataclass(frozen=True)
class Rule:
    """Public metadata and check for one built-in rule."""

    code: str
    default_severity: Severity
    summary: str
    fix: str
    check: Check


@dataclass(frozen=True)
class LintReport:
    """Sorted findings and the number of enabled rules evaluated."""

    rules_evaluated: int
    findings: tuple[Diagnostic, ...]


def _rule(
    code: str,
    severity: Severity,
    summary: str,
    fix: str,
    matches: Callable[[CompiledModel], Iterable[Match]],
) -> Rule:
    def check(model: CompiledModel) -> Iterator[Diagnostic]:
        sources = {}
        for instance in model.instances.values():
            if instance.sources:
                placement = instance.sources.get("instance")
                for key, source in instance.sources.items():
                    if key != "instance":
                        sources[key] = (source, placement)
        for kind, key, message in matches(model):
            flat = pointer(kind, key)
            source, placement = sources.get(f"{kind}/{key}", (flat, None))
            related = tuple(
                path
                for path in (flat, placement)
                if path is not None and path != source
            )
            yield Diagnostic(source, code, message, related, fix, severity)

    return Rule(code, severity, summary, fix, check)


def _missing_mass(model: CompiledModel) -> Iterator[Match]:
    for key, body in model.bodies.items():
        if body.mass is None:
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
        )
    }
)


@dataclass(frozen=True)
class _Suppression:
    code: str
    selector: str

    def matches(self, finding: Diagnostic) -> bool:
        if self.code != finding.code:
            return False
        paths = (finding.pointer, *finding.related)
        return self.selector in paths or any(
            pointer(kind, self.selector) in paths
            for kind in ("bodies", "joints", "frames")
        )


def _rule_options(config: object) -> dict[str, tuple[bool, Severity]]:
    if not isinstance(config, Mapping):
        raise ValueError("Lint rules must be a mapping")
    options = {}
    for code, settings in config.items():
        if code not in RULES:
            raise ValueError(f"Unknown lint rule {code!r}")
        if not isinstance(settings, Mapping) or settings.keys() - {
            "enabled",
            "severity",
        }:
            raise ValueError(f"Expected enabled and/or severity settings for {code}")
        enabled = settings.get("enabled", True)
        severity = settings.get("severity", RULES[code].default_severity)
        if not isinstance(enabled, bool) or severity not in ("warning", "error"):
            raise ValueError(
                f"Expected boolean enabled and warning or error severity for {code}"
            )
        options[code] = (enabled, severity)
    return options


def _suppressions(config: object) -> list[_Suppression]:
    if not isinstance(config, (list, tuple)):
        raise ValueError("Lint suppressions must be a list")
    suppressions = []
    for entry in config:
        if not isinstance(entry, Mapping) or entry.keys() != {
            "code",
            "selector",
            "reason",
        }:
            raise ValueError("Each lint suppression requires code, selector and reason")
        code, selector, reason = entry["code"], entry["selector"], entry["reason"]
        if not isinstance(code, str) or code not in RULES:
            raise ValueError(f"Unknown lint rule {code!r}")
        if (
            not isinstance(selector, str)
            or not isinstance(reason, str)
            or not reason.strip()
        ):
            raise ValueError(
                "Lint suppressions require a string selector and a non-empty reason"
            )
        suppressions.append(_Suppression(code, selector))
    return suppressions


def run_rules(
    model: CompiledModel, config: Mapping[str, object] | None = None
) -> LintReport:
    """Evaluate enabled rules and return findings in Diagnostic sort order.

    Config accepts a `rules` mapping of codes to enabled/severity overrides and
    a `suppressions` list of code, selector and reason mappings. A selector may
    be a flattened entity key, its JSON pointer or the placement source pointer.
    An unmatched suppression produces a KFL500 warning.
    """
    model.validate()
    config = {} if config is None else config
    if config.keys() - {"rules", "suppressions"}:
        raise ValueError("Lint configuration accepts only rules and suppressions")
    options = _rule_options(config.get("rules", {}))
    suppressions = _suppressions(config.get("suppressions", []))
    matched: set[int] = set()
    evaluated = 0
    findings = []
    for code, rule in RULES.items():
        enabled, severity = options.get(code, (True, rule.default_severity))
        if enabled:
            evaluated += 1
            for finding in rule.check(model):
                matches = {
                    i
                    for i, suppression in enumerate(suppressions)
                    if suppression.matches(finding)
                }
                matched.update(matches)
                if not matches:
                    findings.append(replace(finding, severity=severity))
    for i, suppression in enumerate(suppressions):
        if i not in matched:
            findings.append(
                Diagnostic(
                    pointer("suppressions", i),
                    "KFL500",
                    f"Suppression for {suppression.code} at {suppression.selector!r} matched no finding",
                    severity="warning",
                )
            )
    return LintReport(evaluated, tuple(sorted(findings)))
