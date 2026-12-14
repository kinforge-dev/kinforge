"""Read an SDF file as a set of placed models, for comparing two revisions.

This is not an SDF import. A file is either one ``<model>`` or one ``<world>``; each
``<model>`` and each ``<include>`` in it becomes a *placement* with a name, a pose, the
names of its links, joints and frames, and a **content digest** that covers everything
inside it. Every other child of a world (lights, physics, plugins, ...) becomes an
*opaque element* with its own digest. A comparison can therefore say that something
inside changed without pretending to know what.

An include is followed only inside the file's own directory (see
``kinforge.importers.sdf_model``); one that cannot be followed is reported in
``unreadable`` and its placement has no digest, so the comparison stays partial.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from os import PathLike
from pathlib import Path
from xml.etree.ElementTree import Element  # nosec B405

from kinforge.errors import Diagnostic, SchemaValidationError
from kinforge.importers.sdf_model import (
    MAX_INCLUDE_DEPTH,
    BudgetExceeded,
    ReadBudget,
    SdfModelError,
    SdfModelInfo,
    _bytes,
    _parse_root,
    read_model,
    resolve_model_uri,
)
from kinforge.limits import DEFAULT_LIMITS, Limits

Vec3 = tuple[float, float, float]


@dataclass(frozen=True)
class SdfPlacement:
    """A model or include in the file, compared by name."""

    name: str
    kind: str  # "model" (written inline) or "include"
    uri: str | None
    pose: tuple[Vec3, Vec3] | None
    pose_text: str | None
    links: tuple[str, ...]
    joints: tuple[str, ...]
    frames: tuple[str, ...]
    digest: str | None
    """Hash of everything inside (every file read, for an include); None if unread."""


@dataclass(frozen=True)
class SdfOpaque:
    """A world child Kinforge does not interpret, compared by its digest."""

    key: str
    digest: str


@dataclass(frozen=True)
class SdfFileInfo:
    """One SDF file as placements, opaque elements and what could not be read."""

    kind: str  # "model" or "world"
    placements: tuple[SdfPlacement, ...]
    opaque: tuple[SdfOpaque, ...]
    unreadable: tuple[Diagnostic, ...]
    sha256: str


def read_sdf_file(
    path: str | PathLike[str], *, limits: Limits = DEFAULT_LIMITS
) -> SdfFileInfo:
    """Read ``path`` as placements. Raises ``SchemaValidationError`` (KF117, KF106)."""
    file = Path(path).resolve()
    root = file.parent
    budget = ReadBudget(limits)
    try:
        data = _bytes(file, file.name, limits)
        budget.add_bytes(len(data), file.name)
        element = _parse_root(data, file.name)
        return _read(element, file, root, hashlib.sha256(data).hexdigest(), budget)
    except SdfModelError as exc:
        raise SchemaValidationError(
            diagnostics=(Diagnostic("", exc.code, exc.message),)
        ) from exc


def _read(
    sdf: Element, file: Path, root: Path, digest: str, budget: ReadBudget
) -> SdfFileInfo:
    children = list(sdf)
    worlds = [c for c in children if c.tag == "world"]
    models = [c for c in children if c.tag == "model"]
    if len(worlds) + len(models) != 1 or len(children) != 1:
        raise SdfModelError(
            "KF117",
            f"{file.name}: expected exactly one <world> or one <model> under <sdf>",
        )
    placements: list[SdfPlacement] = []
    opaque: list[SdfOpaque] = []
    unreadable: list[Diagnostic] = []
    if models:
        placements.append(_inline(models[0]))
        return _info("model", placements, opaque, unreadable, digest)
    seen: dict[str, str] = {}
    for index, child in enumerate(worlds[0]):
        if child.tag == "model":
            placement = _inline(child)
        elif child.tag == "include":
            placement = _include(child, file, root, budget, unreadable, index)
        else:
            label = child.get("name") or child.get("filename") or ""
            opaque.append(
                SdfOpaque(
                    f"{child.tag}[{label}]" if label else child.tag, _digest(child)
                )
            )
            continue
        if placement.name in seen:
            raise SdfModelError(
                "KF117",
                f"{file.name}: two placements are named {placement.name!r}",
            )
        seen[placement.name] = placement.kind
        placements.append(placement)
    return _info("world", placements, opaque, unreadable, digest)


def _info(
    kind: str,
    placements: list[SdfPlacement],
    opaque: list[SdfOpaque],
    unreadable: list[Diagnostic],
    digest: str,
) -> SdfFileInfo:
    keys = [item.key for item in opaque]
    if len(set(keys)) != len(keys):  # identical keys: tell them apart by occurrence
        counts: dict[str, int] = {}
        renamed = []
        for item in opaque:
            counts[item.key] = counts.get(item.key, 0) + 1
            renamed.append(SdfOpaque(f"{item.key}~{counts[item.key]}", item.digest))
        opaque = renamed
    return SdfFileInfo(
        kind,
        tuple(sorted(placements, key=lambda p: p.name)),
        tuple(sorted(opaque, key=lambda o: o.key)),
        tuple(sorted(unreadable)),
        digest,
    )


def _inline(model: Element) -> SdfPlacement:
    name = model.get("name") or ""
    if not name:
        raise SdfModelError("KF117", "a <model> has no name")
    pose = model.find("pose")
    parsed, text = _pose(pose)
    return SdfPlacement(
        name=name,
        kind="model",
        uri=None,
        pose=parsed,
        pose_text=text,
        links=_names(model, "link"),
        joints=_names(model, "joint"),
        frames=_names(model, "frame"),
        digest=_digest(model, skip="pose"),
    )


def _include(
    node: Element,
    file: Path,
    root: Path,
    budget: ReadBudget,
    unreadable: list[Diagnostic],
    index: int,
) -> SdfPlacement:
    budget.count_include(file.name)
    uri = (node.findtext("uri") or "").strip()
    given = (node.findtext("name") or "").strip()
    pose_node = node.find("pose")
    parsed, text = _pose(pose_node)
    info: SdfModelInfo | None = None
    why = "the include has no uri"
    if uri:
        try:
            target = resolve_model_uri(uri, file.parent, root)
            info = read_model(target, root, MAX_INCLUDE_DEPTH, budget)
        except BudgetExceeded:
            raise
        except SdfModelError as exc:
            why = exc.message
    name = given or (info.name if info is not None else "")
    if not name:
        raise SdfModelError(
            "KF117", f"{file.name}: include #{index} has no name and cannot be read"
        )
    if info is None:
        unreadable.append(
            Diagnostic(
                f"/include[{name}]",
                "KF119",
                f"include {name!r} ({uri or 'no uri'}) was not read: {why}",
            )
        )
        return SdfPlacement(
            name, "include", uri or None, parsed, text, (), (), (), None
        )
    if pose_node is None and info.pose is not None:  # the model's own pose applies
        parsed, text = _pose_text(info.pose, info.relative_to)
    lines = "".join(f"{f.path}:{f.sha256}\n" for f in info.files)
    return SdfPlacement(
        name=name,
        kind="include",
        uri=uri,
        pose=parsed,
        pose_text=text,
        links=tuple(sorted(info.links)),
        joints=tuple(sorted(info.joints)),
        frames=tuple(sorted(info.frames)),
        digest=hashlib.sha256(lines.encode()).hexdigest(),
    )


def _names(model: Element, tag: str) -> tuple[str, ...]:
    return tuple(
        sorted(c.get("name", "") for c in model if c.tag == tag and c.get("name"))
    )


def _pose(node: Element | None) -> tuple[tuple[Vec3, Vec3] | None, str | None]:
    if node is None:
        return None, None
    return _pose_text(node.text or "", node.get("relative_to"), node)


def _pose_text(
    text: str, relative_to: str | None, node: Element | None = None
) -> tuple[tuple[Vec3, Vec3] | None, str | None]:
    """The pose as six numbers, or None (with its raw text) when it is anything else."""
    raw = " ".join(text.split())[:200] or None
    if relative_to or (node is not None and set(node.attrib) - {"relative_to"}):
        return None, f"{raw or ''} relative_to={relative_to}".strip()
    try:
        values = [float(v) for v in raw.split()] if raw else []
    except ValueError:
        return None, raw
    if len(values) != 6 or not all(math.isfinite(v) for v in values):
        return None, raw
    return (
        (values[0], values[1], values[2]),
        (values[3], values[4], values[5]),
    ), raw


def _digest(element: Element, skip: str | None = None) -> str:
    """Hash of an element's tags, attributes and trimmed text, in document order.

    Whitespace and comments do not matter; attribute order does not matter; the text
    after a child counts. ``skip`` leaves out the element's own direct children with
    that tag (a model's pose, which is compared on its own). The walk is iterative, and
    the tree was bounded before it was built.
    """
    digest = hashlib.sha256()
    stack: list[tuple[Element, int]] = [(element, 0)]
    while stack:
        node, state = stack.pop()
        if state:
            digest.update(b")" + " ".join((node.tail or "").split()).encode())
            continue
        attrs = ",".join(f"{k}={v}" for k, v in sorted(node.attrib.items()))
        text = " ".join((node.text or "").split())
        digest.update(f"({node.tag}[{attrs}]{text}".encode())
        stack.append((node, 1))
        top = node is element
        stack.extend(
            (child, 0)
            for child in reversed(list(node))
            if not (top and skip and child.tag == skip)
        )
    return digest.hexdigest()


__all__ = [
    "SdfFileInfo",
    "SdfOpaque",
    "SdfPlacement",
    "read_sdf_file",
]
