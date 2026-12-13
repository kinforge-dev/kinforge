"""Check names while source indices are still available."""

from __future__ import annotations

from typing import TYPE_CHECKING, Iterable

from kinforge.errors import Diagnostic, pointer
from kinforge.utils.names import FRAME_JOINT_SUFFIX

if TYPE_CHECKING:
    from kinforge.parser.models_v0 import Assembly, ModelDef


def invalid_segment(name: str) -> bool:
    return not name or name != name.strip() or "/" in name or "::" in name


def _check_group(
    entries: Iterable[tuple[str, str]], reserved: bool = False
) -> list[Diagnostic]:
    first: dict[str, str] = {}
    issues = []
    for name, path in entries:
        if invalid_segment(name):
            issues.append(Diagnostic(path, "KF204", f"Invalid local name {name!r}"))
        elif reserved and name.endswith(FRAME_JOINT_SUFFIX):
            issues.append(
                Diagnostic(
                    path,
                    "KF204",
                    f"Invalid local name {name!r}: the suffix {FRAME_JOINT_SUFFIX!r} "
                    "is reserved for generated frame joints",
                )
            )
        elif name in first:
            issues.append(
                Diagnostic(
                    path, "KF205", f"Duplicate name {name!r}", related=(first[name],)
                )
            )
        else:
            first[name] = path
    return issues


def declaration_issues(model: ModelDef, assemblies: list[Assembly]) -> list[Diagnostic]:
    # Frames lower to links, so they share the body name space.
    links = [
        (b.name, pointer("model", "bodies", i, "name"))
        for i, b in enumerate(model.bodies)
    ]
    links.extend(
        (f.name, pointer("model", "frames", i, "name"))
        for i, f in enumerate(model.frames)
    )
    issues = _check_group(links, reserved=True)
    issues.extend(
        _check_group(
            [
                (j.name, pointer("model", "joints", i, "name"))
                for i, j in enumerate(model.joints)
            ],
            reserved=True,
        )
    )
    issues.extend(
        _check_group(
            (a.name, pointer("assemblies", i, "name")) for i, a in enumerate(assemblies)
        )
    )
    for i, assembly in enumerate(assemblies):
        for field, members in (
            ("bodies", assembly.bodies),
            ("joints", assembly.joints),
        ):
            issues.extend(
                _check_group(
                    (name, pointer("assemblies", i, field, k))
                    for k, name in enumerate(members)
                )
            )
    return issues
