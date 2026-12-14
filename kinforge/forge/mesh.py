"""Load a mesh file as triangles: STL with the standard library, OBJ and DAE with trimesh."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from pathlib import Path

from defusedxml.ElementTree import fromstring  # type: ignore[import-untyped]

from kinforge.errors import Diagnostic, SchemaValidationError
from kinforge.forge.stl import MAX_BYTES, MAX_TRIANGLES, Triangle, read_stl

MESH_HINT = 'Reading .obj and .dae files needs trimesh: pip install "kinforge[mesh]"'
SUFFIXES = (".stl", ".obj", ".dae")


@dataclass(frozen=True)
class LoadedMesh:
    """A mesh file read as triangles.

    ``file_unit`` is the length of one unit in metres that the file declares for
    itself (a DAE ``<unit meter=...>``). Viewers and simulators apply it, so the
    mass properties do too, but the URDF ``scale`` does not repeat it.
    """

    triangles: list[Triangle]
    data: bytes
    file_unit: float = 1.0


class MeshSupportMissing(ImportError):
    """trimesh or pycollada is not installed (the ``mesh`` extra)."""


def _error(path: Path, message: str) -> SchemaValidationError:
    return SchemaValidationError(diagnostics=(Diagnostic(str(path), "KF101", message),))


def _dae_unit(data: bytes) -> float:
    """The ``meter`` attribute of a Collada ``<unit>``, 1.0 when there is none."""
    try:
        root = fromstring(data)
    except Exception:  # noqa: BLE001 - trimesh already read the file
        return 1.0
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] == "unit":
            try:
                value = float(node.get("meter", "1"))
            except ValueError:
                return 1.0
            return value if isfinite(value) and value > 0 else 1.0
    return 1.0


def load_mesh(path: str | Path) -> LoadedMesh:
    """The triangles of a mesh file and the file's bytes, which are copied unchanged."""
    source = Path(path)
    suffix = source.suffix.lower()
    if suffix not in SUFFIXES:
        raise _error(
            source,
            f"Unsupported mesh format {source.suffix!r}; expected .stl, .obj or .dae",
        )
    if suffix == ".stl":
        triangles, data = read_stl(source)
        return LoadedMesh(triangles, data)
    try:
        import trimesh
    except ImportError as exc:
        raise MeshSupportMissing(MESH_HINT) from exc
    try:
        if source.stat().st_size > MAX_BYTES:
            raise _error(source, f"The file is larger than {MAX_BYTES} bytes")
        data = source.read_bytes()
        loaded = trimesh.load(str(source), force="mesh", process=False)
    except ImportError as exc:  # pycollada for .dae
        raise MeshSupportMissing(MESH_HINT) from exc
    except SchemaValidationError:
        raise
    except Exception as exc:  # noqa: BLE001 - trimesh raises many kinds of errors
        raise _error(source, f"Cannot read {source.name}: {exc}") from exc
    faces = len(getattr(loaded, "faces", ()))
    if not faces:
        raise _error(source, "The mesh has no triangles")
    if faces > MAX_TRIANGLES:
        raise _error(source, f"{faces} triangles exceed the {MAX_TRIANGLES} limit")
    corners = loaded.vertices[loaded.faces].tolist()
    triangles = [tuple(tuple(p) for p in tri) for tri in corners]
    unit = _dae_unit(data) if suffix == ".dae" else 1.0
    return LoadedMesh(triangles, data, unit)  # type: ignore[arg-type]
