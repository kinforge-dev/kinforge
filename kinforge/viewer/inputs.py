"""What ``kinforge view`` needs besides a model: origins and a mesh resolver."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from kinforge.compiler.compiled import CompiledModel
from kinforge.importers.urdf import read_urdf
from kinforge.viewer.meshes import resolve_mesh
from kinforge.viewer.scene import Origins
from kinforge.viewer.urdf_origins import read_origins


@dataclass(frozen=True)
class ViewInput:
    model: CompiledModel
    origins: Origins | None
    resolver: Callable[[str], Path]
    skipped: int = 0  # URDF items outside Kinforge's subset (KF104), not drawn


def mesh_resolver(source: Path, packages: dict[str, Path]) -> Callable[[str], Path]:
    """A resolver rooted at ``source``'s directory and the named packages."""
    base = source.parent

    def resolve(uri: str) -> Path:
        return resolve_mesh(uri, base, packages)

    return resolve


def load_urdf(path: str | Path, packages: dict[str, Path]) -> ViewInput:
    """Read a pre-expanded URDF with the origins that place its geometry."""
    source = Path(path)
    imported = read_urdf(source)
    return ViewInput(
        imported.model,
        read_origins(source),
        mesh_resolver(source, packages),
        len(imported.coverage),
    )
