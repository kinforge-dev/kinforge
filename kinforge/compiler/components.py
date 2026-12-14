"""Bind component parameters and lower each placement to ordinary templates.

Pipeline per placement: bind (override, else default, else error), substitute
numbers into the component's model, validate the result as a model, then build
body, joint and frame templates plus one assembly. The templates belong to the
placement, so two placements of one component with different parameters never
share names. See docs/design/components.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Dict, Mapping

from pydantic import ValidationError

from kinforge.compiler.assemblies import resolve_assemblies
from kinforge.compiler.repeat import _with_values, expand_members
from kinforge.errors import CompileError, Diagnostic, pointer
from kinforge.model.assembly import Assembly
from kinforge.model.body import Body
from kinforge.model.frame import Frame
from kinforge.model.inertia import Inertial, InertialRequest
from kinforge.model.joint import Joint, JointLimits
from kinforge.model.numeric import check_state
from kinforge.model.pose import Pose
from kinforge.parser import expressions, models_v0
from kinforge.parser.components import (
    LoadedComponent,
    ParameterDef,
    SubstitutionError,
    file_pointer,
)
from kinforge.parser.components import substitute as substitute_model
from kinforge.parser.components import type_matches, walk_references, within
from kinforge.parser.diagnostics import validation_diagnostics
from kinforge.parser.models_v0 import DocumentV0
from kinforge.parser.models_v1_1 import DocumentV11, InstanceV11, ModelDefV11

Value = float | int | bool


@dataclass(frozen=True)
class Binding:
    """The effective value of one parameter and where it came from."""

    name: str
    value: Value
    source: str  # "override" or "default"
    pointer: str  # the override in the document, or the default in the file
    declared: str  # the parameter declaration in the component file


@dataclass(frozen=True)
class BoundComponent:
    instance: str
    index: int
    component: LoadedComponent
    bindings: Mapping[str, Binding]

    @property
    def values(self) -> dict[str, Value]:
        return {name: b.value for name, b in self.bindings.items()}


def geometry_origins(bodies: Any) -> Dict[str, Dict[str, Pose]]:
    """Each body's visual and collision ``origin``, for bodies that have one."""
    found: Dict[str, Dict[str, Pose]] = {}
    for body in bodies:
        for role in ("visual", "collision"):
            geometry = getattr(body, role)
            origin = getattr(geometry, "origin", None)
            if origin is not None:
                found.setdefault(body.name, {})[role] = Pose(
                    xyz=tuple(origin.xyz) if origin.xyz is not None else None,
                    rpy=tuple(origin.rpy) if origin.rpy is not None else None,
                )
    return found


@dataclass
class LoweredComponent:
    """One placement's templates, ready for the assembly instantiation."""

    key: str  # "name@version"
    assembly: Assembly
    bodies: Dict[str, Body]
    joints: Dict[str, Joint]
    frames: Dict[str, Frame]
    inertials: Dict[str, Inertial | InertialRequest]
    sources: Dict[str, str]
    values: Dict[str, Value]
    ports: Dict[str, str]
    # body -> "visual" or "collision" -> the geometry's own origin (schema 1.1)
    origins: Dict[str, Dict[str, Pose]] = field(default_factory=dict)
    # "<kind>/<name>" of a generated member -> (template pointer, repeat index)
    provenance: Dict[str, tuple[str, int]] = field(default_factory=dict)


def _declaration(component: LoadedComponent, name: str) -> str:
    return file_pointer(component.relpath, pointer("parameters", name))


def _find(doc: DocumentV11, key: str) -> LoadedComponent:
    name, _, version = key.partition("@")
    try:
        return doc.loaded_components[(name, version)]
    except KeyError:
        raise CompileError(
            diagnostics=(
                Diagnostic(
                    pointer("components"),
                    "KF210",
                    f"component {key} was not loaded; load the document with "
                    "load_document(path)",
                ),
            )
        ) from None


def bind_parameters(doc: DocumentV11) -> dict[str, BoundComponent]:
    """Bind every component placement; raise all binding errors together."""
    bound: dict[str, BoundComponent] = {}
    issues: list[Diagnostic] = []
    for index, inst in enumerate(doc.instances):
        if inst.component is None:
            continue
        component = _find(doc, inst.component)
        found, problems = _bind_one(inst, index, component)
        if not problems:
            problems = _constraint_problems(inst, component, found)
        issues.extend(problems)
        if not problems:
            bound[inst.name] = BoundComponent(inst.name, index, component, found)
    if issues:
        raise CompileError(diagnostics=tuple(issues))
    return bound


def _bind_one(
    inst: InstanceV11, index: int, component: LoadedComponent
) -> tuple[dict[str, Binding], list[Diagnostic]]:
    declared = component.definition.parameters
    issues: list[Diagnostic] = []
    for name in inst.parameters:
        if name not in declared:
            issues.append(
                Diagnostic(
                    pointer("instances", index, "parameters", name),
                    "KF212",
                    f"instance {inst.name!r} sets unknown parameter {name!r} "
                    f"of {component.key}",
                    related=(file_pointer(component.relpath, pointer("parameters")),),
                    remedy=f"Declared: {', '.join(sorted(declared)) or '(none)'}.",
                )
            )
    found: dict[str, Binding] = {}
    for name, spec in declared.items():
        decl = _declaration(component, name)
        if name in inst.parameters:
            value = inst.parameters[name]
            where = pointer("instances", index, "parameters", name)
            if not type_matches(spec.type, value):
                issues.append(
                    Diagnostic(
                        where,
                        "KF213",
                        f"parameter {name!r} expects {_expected(spec)}, "
                        f"got {value!r}",
                        related=(decl + "/type",),
                    )
                )
            elif spec.type != "boolean" and not within(spec, value):
                issues.append(_range_issue(name, spec, value, where, decl))
            else:
                found[name] = Binding(name, value, "override", where, decl)
        elif spec.has_default:
            found[name] = Binding(
                name,
                spec.default,  # type: ignore[arg-type]  # a typed default, checked at load
                "default",
                decl + "/default",
                decl,
            )
        else:
            issues.append(
                Diagnostic(
                    (
                        pointer("instances", index, "parameters")
                        if inst.parameters
                        else pointer("instances", index)
                    ),
                    "KF215",
                    f"instance {inst.name!r} does not set required parameter "
                    f"{name!r} of {component.key}",
                    related=(decl,),
                )
            )
    return found, issues


_SYMBOLS = expressions.COMPARISONS


def _constraint_problems(
    inst: InstanceV11, component: LoadedComponent, found: Mapping[str, Binding]
) -> list[Diagnostic]:
    """Constraints that the bound values violate (KF218) or cannot evaluate (KF217)."""
    values = {name: b.value for name, b in found.items()}
    issues: list[Diagnostic] = []
    for i, item in enumerate(component.definition.constraints):
        where = file_pointer(component.relpath, pointer("constraints", i, "require"))
        left, right = item.require["args"]
        names = list(
            dict.fromkeys(
                [*expressions.parameters_in(left), *expressions.parameters_in(right)]
            )
        )
        related = tuple(found[n].pointer for n in names if n in found)
        try:
            a, b = expressions.evaluate(left, values), expressions.evaluate(
                right, values
            )
        except expressions.ExprError as exc:
            issues.append(
                Diagnostic(
                    where,
                    "KF217",
                    f"{exc.message} ({_with_values(names, values)}) for "
                    f"{inst.name!r} of {component.key}",
                    related=related,
                )
            )
            continue
        symbol = _SYMBOLS[item.require["op"]]
        holds = {
            "ge": a >= b,
            "gt": a > b,
            "le": a <= b,
            "lt": a < b,
        }[item.require["op"]]
        if not holds:
            text = f"{expressions.render(left)} {symbol} {expressions.render(right)}"
            note = f": {item.message}" if item.message else ""
            issues.append(
                Diagnostic(
                    where,
                    "KF218",
                    f"constraint {text} fails for {inst.name!r} of {component.key}: "
                    f"{a:g} {symbol} {b:g} is false ({_with_values(names, values)})"
                    f"{note}",
                    related=related,
                )
            )
    return issues


def _expected(spec: ParameterDef) -> str:
    return {
        "length": "a number (m)",
        "angle": "a number (rad)",
        "mass": "a number (kg)",
        "density": "a number (kg/m^3)",
        "integer": "an integer",
        "boolean": "true or false",
    }[spec.type]


def _range_issue(
    name: str, spec: ParameterDef, value: Value, where: str, decl: str
) -> Diagnostic:
    return Diagnostic(
        where,
        "KF214",
        f"parameter {name!r} value {value} is outside "
        f"[{spec.minimum if 'minimum' in spec.model_fields_set else '-inf'}, "
        f"{spec.maximum if 'maximum' in spec.model_fields_set else 'inf'}]",
        related=(decl,),
    )


# --- lowering --------------------------------------------------------------------


def lower_component(
    bound: BoundComponent, initial_joints: Mapping[str, float]
) -> LoweredComponent:
    from kinforge.compiler.compiler_v0 import (
        _build_body_templates,
        _build_frame_templates,
        _build_joint_templates,
    )

    comp = bound.component
    definition = comp.definition
    relpath = comp.relpath
    values = bound.values
    expansion = expand_members(
        definition,
        definition.model.model_dump(),
        values,
        relpath,
        {name: b.pointer for name, b in bound.bindings.items()},
    )
    raw_model = expansion.model
    refs = {pointer("model", *path): node for path, node in walk_references(raw_model)}

    def map_pointer(ptr: str) -> str:
        for slot, template in expansion.origins.items():
            if ptr == slot or ptr.startswith(slot + "/"):
                ptr = template + ptr[len(slot) :]
                return file_pointer(relpath, ptr)
        if ptr.startswith("/assemblies/0"):
            ptr = "/assembly" + ptr[len("/assemblies/0") :]
        return file_pointer(relpath, ptr)

    def related_for(ptr: str) -> tuple[str, ...]:
        for ref_ptr, node in refs.items():
            if ptr == ref_ptr or ptr.startswith(ref_ptr + "/"):
                return tuple(
                    bound.bindings[name].pointer
                    for name in expressions.parameters_in(node)
                    if name in bound.bindings
                )
        return ()

    def mapped(items: tuple[Diagnostic, ...]) -> tuple[Diagnostic, ...]:
        return tuple(
            replace(
                item,
                related=(
                    *(map_pointer(r) for r in item.related),
                    *related_for(item.pointer),
                ),
                pointer=map_pointer(item.pointer),
            )
            for item in items
        )

    try:
        substituted = substitute_model(raw_model, values)
    except SubstitutionError as exc:
        raise CompileError(
            diagnostics=(
                Diagnostic(
                    map_pointer(pointer("model", *exc.path)),
                    "KF217",
                    f"{exc.message} ({_with_values(exc.params, values)})",
                    related=tuple(
                        bound.bindings[n].pointer
                        for n in exc.params
                        if n in bound.bindings
                    ),
                ),
            )
        ) from exc
    try:
        model = ModelDefV11.model_validate(substituted)
    except ValidationError as exc:
        issues = validation_diagnostics(exc)
        raise CompileError(
            diagnostics=mapped(
                tuple(replace(d, pointer="/model" + d.pointer) for d in issues)
            )
        ) from exc

    body_names = [b.name for b in model.bodies]
    joint_names = [j.name for j in model.joints]
    assembly_spec = definition.assembly
    v0_model = model.model_dump()
    for body in v0_model["bodies"]:
        body.pop("inertial", None)
        for role in ("visual", "collision"):
            if body.get(role):
                body[role].pop("origin", None)
    for joint in v0_model["joints"]:
        for name in ("effort", "velocity"):
            (joint.get("limits") or {}).pop(name, None)
    mini_data: dict[str, Any] = {
        "version": "0.1",
        "model": v0_model,
        "assemblies": [],
        "instances": [],
    }
    try:
        mini = DocumentV0.model_validate(mini_data)  # names and references
        declared = models_v0.Assembly(
            name=comp.name,
            root=assembly_spec.root,
            bodies=(
                [*assembly_spec.bodies, *expansion.generated["bodies"]]
                if assembly_spec.bodies is not None
                else body_names
            ),
            joints=(
                [*assembly_spec.joints, *expansion.generated["joints"]]
                if assembly_spec.joints is not None
                else joint_names
            ),
        )
        # The assembly is checked by the ordinary resolver, which locates each
        # problem; the copy skips the unlocated model-level validator.
        checked = mini.model_copy(update={"assemblies": [declared]})
        assembly = resolve_assemblies(checked)[comp.name]
    except ValidationError as exc:
        raise CompileError(diagnostics=mapped(validation_diagnostics(exc))) from exc
    except CompileError as exc:
        raise CompileError(diagnostics=mapped(exc.diagnostics)) from exc

    _check_initial_joints(bound, model, assembly, initial_joints)
    inertials = {
        b.name: b.inertial.to_model() for b in model.bodies if b.inertial is not None
    }
    sources = {
        f"{kind}/{item.name}": map_pointer(pointer("model", kind, i))
        for kind in ("bodies", "joints", "frames")
        for i, item in enumerate(getattr(model, kind))
    }
    frame_names = {f.name for f in model.frames}
    for port, frame in definition.ports.items():
        if frame not in frame_names:
            raise CompileError(
                diagnostics=(
                    Diagnostic(
                        file_pointer(relpath, pointer("ports", port)),
                        "KF201",
                        f"port {port!r} names frame {frame!r}, which the "
                        "repeats did not generate",
                        related=(file_pointer(relpath, pointer("repeats")),),
                    ),
                )
            )
    joint_templates = _build_joint_templates(mini.model.joints)
    for joint in model.joints:  # schema 1.1 effort and velocity limits
        limits = joint.limits
        if limits is not None and (
            limits.effort is not None or limits.velocity is not None
        ):
            template = joint_templates[joint.name]
            joint_templates[joint.name] = replace(
                template,
                limits=replace(
                    template.limits or JointLimits(),
                    effort=limits.effort,
                    velocity=limits.velocity,
                ),
            )
    return LoweredComponent(
        comp.key,
        assembly,
        _build_body_templates(mini.model.bodies),
        joint_templates,
        _build_frame_templates(mini.model.frames),
        inertials,
        sources,
        values,
        dict(definition.ports),
        geometry_origins(model.bodies),
        {
            key: (file_pointer(relpath, ptr), index)
            for key, (ptr, index) in expansion.provenance.items()
        },
    )


def _check_initial_joints(
    bound: BoundComponent,
    model: ModelDefV11,
    assembly: Assembly,
    initial: Mapping[str, float],
) -> None:
    joints = {j.name: j for j in model.joints}
    issues: list[Diagnostic] = []
    for name, value in initial.items():
        where = pointer("instances", bound.index, "initial_joints", name)
        joint = joints.get(name)
        if joint is None or name not in assembly.joints:
            issues.append(
                Diagnostic(
                    where,
                    "KF203",
                    f"instance {bound.instance!r} initial_joints names unknown "
                    f"joint {name!r} of {bound.component.key}",
                    related=(
                        file_pointer(
                            bound.component.relpath, pointer("model", "joints")
                        ),
                    ),
                )
            )
            continue
        limits = joint.limits
        try:
            check_state(
                value,
                joint.type,
                limits.lower if limits else None,
                limits.upper if limits else None,
            )
        except ValueError as exc:
            issues.append(Diagnostic(where, "KF103", str(exc)))
    if issues:
        raise CompileError(diagnostics=tuple(issues))


def lower_placements(doc: DocumentV11) -> dict[str, LoweredComponent]:
    """Lower every component placement, keyed by its synthetic assembly name."""
    bound = bind_parameters(doc)
    lowered: dict[str, LoweredComponent] = {}
    for inst in doc.instances:
        if inst.component is None:
            continue
        item = lower_component(bound[inst.name], inst.initial_joints)
        lowered[synthetic_key(inst)] = item
    return lowered


def synthetic_key(inst: InstanceV11) -> str:
    """A unique assembly name for one component placement."""
    return f"{inst.component}#{inst.name}"


__all__ = [
    "Binding",
    "BoundComponent",
    "LoweredComponent",
    "bind_parameters",
    "lower_component",
    "lower_placements",
    "synthetic_key",
]
