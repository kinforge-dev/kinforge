"""Bounded expansion of repeated members of a component, and of placements.

A component file may hold ``repeats``: groups of body, joint and frame
templates with ``{i}`` in their names, a ``count`` and a ``spacing``. After the
parameters are bound the groups expand into ordinary members appended to the
component's model, so every later check (names, references, graph) treats them
like hand-written ones. The limits are checked before anything is allocated.
See docs/design/components.md. This module reads the parser's models; the parser must
never import it (the dependency runs parser -> compiler only through the models).
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from math import isfinite
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from kinforge.errors import CompileError, Diagnostic, pointer
from kinforge.parser import expressions
from kinforge.parser.components import (
    NAME_FIELDS,
    ComponentFile,
    RepeatGroup,
    file_pointer,
    is_integer,
    is_reference_candidate,
)
from kinforge.parser.models_v0 import Pose
from kinforge.parser.models_v1_1 import DocumentV11, InstanceV11

MAX_REPEAT = 1024
MAX_GENERATED = 100_000
INDEX_WIDTH = 4  # fixed, so appending an item never renames the others
_KINDS = ("bodies", "joints", "frames")


@dataclass
class Expansion:
    """The model with every group expanded, and where each member came from."""

    model: Dict[str, Any]
    # "/model/bodies/5" -> "/repeats/0/bodies/0": expanded slot to template slot
    origins: Dict[str, str] = field(default_factory=dict)
    # "bodies/roller_0003" -> (template pointer in the file, index)
    provenance: Dict[str, Tuple[str, int]] = field(default_factory=dict)
    generated: Dict[str, List[str]] = field(
        default_factory=lambda: {kind: [] for kind in _KINDS}
    )


def _eval_error(
    exc: expressions.ExprError,
    where: str,
    values: Mapping[str, Any],
    binding_pointers: Mapping[str, str],
) -> CompileError:
    return CompileError(
        diagnostics=(
            Diagnostic(
                where,
                "KF217",
                f"{exc.message} ({_with_values(exc.params, values)})",
                related=tuple(
                    binding_pointers[n] for n in exc.params if n in binding_pointers
                ),
            ),
        )
    )


def _with_values(names: Sequence[str], values: Mapping[str, Any]) -> str:
    return (
        ", ".join(f"{n}={expressions.short(values[n])}" for n in names if n in values)
        or "no parameters"
    )


def _count(
    group: RepeatGroup,
    values: Mapping[str, Any],
    where: str,
    related: Tuple[str, ...],
    binding_pointers: Mapping[str, str],
) -> int:
    raw = group.count
    value: Any = raw
    if is_reference_candidate(raw):
        try:
            value = expressions.evaluate(raw, values)
        except expressions.ExprError as exc:
            raise _eval_error(exc, where, values, binding_pointers) from exc
        if value.is_integer():
            value = int(value)
    if not is_integer(value) or not 1 <= value <= MAX_REPEAT:
        raise CompileError(
            diagnostics=(
                Diagnostic(
                    where,
                    "KF308",
                    f"repeat count must be an integer from 1 to {MAX_REPEAT}, "
                    f"got {value!r}",
                    related=related,
                ),
            )
        )
    return int(value)


def _shift(container: Any, delta: List[float]) -> None:
    """Add ``delta`` to ``container['xyz']``, keeping a reference a reference."""
    if not isinstance(container, dict):
        return
    xyz = container.setdefault("xyz", [0, 0, 0])
    if not isinstance(xyz, list) or len(xyz) != 3:
        return  # model validation reports it
    for axis, step in enumerate(delta):
        item = xyz[axis]
        if expressions.is_expression(item):
            xyz[axis] = {"op": "add", "args": [item, step]}
        elif is_reference_candidate(item):
            xyz[axis] = {**item, "offset": item.get("offset", 0) + step}
        elif isinstance(item, (int, float)) and not isinstance(item, bool):
            xyz[axis] = item + step


def expand_members(
    definition: ComponentFile,
    model: Mapping[str, Any],
    values: Mapping[str, Any],
    relpath: str,
    binding_pointers: Mapping[str, str],
) -> Expansion:
    """Append the generated members of every group to a copy of ``model``.

    ``model`` is the component's raw model and ``values`` the bound parameters.
    Raises ``CompileError`` (KF308) when a count or the total is out of bounds.
    """
    result = Expansion(model=copy.deepcopy(dict(model)))
    plan: List[Tuple[int, RepeatGroup, int, List[float]]] = []
    total = 0
    for n, group in enumerate(definition.repeats):
        where = file_pointer(relpath, pointer("repeats", n, "count"))
        related = (
            tuple(
                binding_pointers[name]
                for name in expressions.parameters_in(group.count)
                if name in binding_pointers
            )
            if is_reference_candidate(group.count)
            else ()
        )
        count = _count(group, values, where, related, binding_pointers)
        total += count * sum(len(getattr(group, kind)) for kind in _KINDS)
        if total > MAX_GENERATED:
            raise CompileError(
                diagnostics=(
                    Diagnostic(
                        where,
                        "KF308",
                        f"the repeats generate more than {MAX_GENERATED} members (bodies, joints and frames)",
                        related=related,
                    ),
                )
            )
        spacing = []
        for axis, item in enumerate(group.spacing):
            try:
                spacing.append(expressions.evaluate(item, values))
            except expressions.ExprError as exc:
                at = file_pointer(relpath, pointer("repeats", n, "spacing", axis))
                raise _eval_error(exc, at, values, binding_pointers) from exc
        plan.append((n, group, count, spacing))
    for kind in _KINDS:
        slots = result.model.setdefault(kind, [])
        for n, group, count, spacing in plan:
            for m, template in enumerate(getattr(group, kind)):
                _expand_template(
                    result, kind, slots, n, m, group, count, spacing, template
                )
    return result


def _expand_template(
    result: Expansion,
    kind: str,
    slots: List[Any],
    n: int,
    m: int,
    group: RepeatGroup,
    count: int,
    spacing: List[float],
    template: Mapping[str, Any],
) -> None:
    holder = {"bodies": None, "joints": "origin", "frames": "pose"}[kind]
    anchor = {"bodies": None, "joints": "parent", "frames": "attached_to"}[kind]
    # Members attached inside the group move with it; the others are placed.
    outside = anchor is not None and group.placeholder not in str(
        template.get(anchor, "")
    )
    source = pointer("repeats", n, kind, m)
    for k in range(count):
        text = f"{k:0{INDEX_WIDTH}d}"
        member = copy.deepcopy(dict(template))
        for name in NAME_FIELDS[kind]:
            if isinstance(member.get(name), str):
                member[name] = member[name].replace(group.placeholder, text)
        if outside and holder is not None and k:
            _shift(member.setdefault(holder, {}), [k * step for step in spacing])
        result.origins[pointer("model", kind, len(slots))] = source
        result.provenance[f"{kind}/{member['name']}"] = (source, k)
        result.generated[kind].append(member["name"])
        slots.append(member)


# --- repeated placements ---------------------------------------------------------


@dataclass(frozen=True)
class Placement:
    """One instance after expansion, with the authored placement it came from."""

    instance: InstanceV11  # never carries ``repeat``
    source: int  # index in ``document.instances``
    authored: InstanceV11
    repeat_index: Optional[int]


def expand_placements(
    doc: DocumentV11, size_of: Callable[[InstanceV11], int]
) -> List[Placement]:
    """Expand ``repeat`` on instances into ``<name>_0000``, ``<name>_0001``, ...

    Counts and the total number of bodies are checked before anything is
    generated (KF308). ``size_of`` gives the bodies one copy of a placement adds.
    """
    plan: List[Tuple[int, InstanceV11, int]] = []
    total = 0
    for i, inst in enumerate(doc.instances):
        count = 1
        where = pointer("instances", i)
        if inst.repeat is not None:
            where = pointer("instances", i, "repeat", "count")
            count = inst.repeat.count
            if not is_integer(count) or not 1 <= count <= MAX_REPEAT:
                raise CompileError(
                    diagnostics=(
                        Diagnostic(
                            where,
                            "KF308",
                            f"repeat count must be an integer from 1 to "
                            f"{MAX_REPEAT}, got {count!r}",
                        ),
                    )
                )
        total += count * size_of(inst)
        if total > MAX_GENERATED:
            raise CompileError(
                diagnostics=(
                    Diagnostic(
                        where,
                        "KF308",
                        f"the placements generate more than {MAX_GENERATED} bodies",
                    ),
                )
            )
        plan.append((i, inst, int(count) if inst.repeat is not None else 0))
    placed: List[Placement] = []
    for i, inst, count in plan:
        if inst.repeat is None:
            placed.append(Placement(inst, i, inst, None))
            continue
        spacing = inst.repeat.spacing
        base = inst.pose.xyz if inst.pose and inst.pose.xyz else (0.0, 0.0, 0.0)
        rpy = inst.pose.rpy if inst.pose else None
        for k in range(count):
            text = f"{k:0{INDEX_WIDTH}d}"
            xyz = [
                base[0] + k * spacing[0],
                base[1] + k * spacing[1],
                base[2] + k * spacing[2],
            ]
            if not all(isfinite(v) for v in xyz):
                raise CompileError(
                    diagnostics=(
                        Diagnostic(
                            pointer("instances", i, "repeat", "spacing"),
                            "KF308",
                            f"the offset of copy {k} of {inst.name!r} is not a "
                            "finite number",
                            related=(
                                (pointer("instances", i, "pose"),) if inst.pose else ()
                            ),
                            remedy="Use a smaller spacing.",
                        ),
                    )
                )
            pose = Pose(xyz=xyz, rpy=rpy)
            member = inst.model_copy(
                update={
                    "name": f"{inst.name}_{text}",
                    "namespace": f"{inst.namespace}_{text}" if inst.namespace else None,
                    "pose": pose,
                    "repeat": None,
                }
            )
            placed.append(Placement(member, i, inst, k))
    return placed


def remap_pointer(ptr: str, placed: Sequence[Placement]) -> str:
    """Point an ``/instances/<expanded index>`` pointer at the authored instance."""
    parts = ptr.split("/")
    if len(parts) > 2 and parts[1] == "instances" and parts[2].isdigit():
        index = int(parts[2])
        if index < len(placed):
            parts[2] = str(placed[index].source)
            return "/".join(parts)
    return ptr
