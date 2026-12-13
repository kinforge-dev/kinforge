"""Read the geometry origins of a URDF, which the analysis model does not keep.

``kinforge.importers.urdf.read_urdf`` keeps each link's geometry but not the
``<origin>`` that places it. A real robot needs it (the UR5e rotates every
mesh), so the viewer reads it here and passes it to ``build_scene``.
"""

from __future__ import annotations

from os import PathLike
from pathlib import Path

from defusedxml.ElementTree import parse  # type: ignore[import-untyped]

from kinforge.model.pose import Vec3
from kinforge.viewer.scene import Origins, VisualOrigin

_MAX_BYTES = 16 * 1024 * 1024


def _vector(text: str | None) -> Vec3:
    if text is None:
        return (0.0, 0.0, 0.0)
    parts = text.split()
    if len(parts) != 3:
        raise ValueError(f"Expected three numbers, got {text!r}")
    x, y, z = (float(part) for part in parts)
    return x, y, z


def read_origins(path: str | PathLike[str]) -> Origins:
    """Map link name to the origin of its visual and collision geometry.

    A link with no ``<origin>`` is absent from its role, which means the
    identity placement. Bad numbers raise ``ValueError``.
    """
    source = Path(path)
    if source.stat().st_size > _MAX_BYTES:
        raise ValueError(f"{source} exceeds the {_MAX_BYTES}-byte input limit")
    root = parse(
        str(source), forbid_dtd=True, forbid_entities=True, forbid_external=True
    ).getroot()
    found: dict[str, dict[str, VisualOrigin]] = {}
    for link in root.iter("link"):
        name = link.get("name")
        if name is None:
            continue
        for role in ("visual", "collision"):
            appearance = link.find(role)
            origin = appearance.find("origin") if appearance is not None else None
            if origin is not None:
                found.setdefault(name, {})[role] = VisualOrigin(
                    _vector(origin.get("xyz")), _vector(origin.get("rpy"))
                )
    return found
