"""Find mesh files for the viewer without leaving the directories you name.

``package://NAME/path`` resolves under the directory given for NAME, and a
relative or ``file:`` URI under the model's own directory. A path that climbs
out of its root, even through a symbolic link, is refused. Absolute paths outside the model's
directory and network URIs are never opened.
"""

from __future__ import annotations

from pathlib import Path, PureWindowsPath
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname


class MeshError(Exception):
    """A mesh reference that cannot be resolved safely, with the reason."""


def parse_packages(items: list[str]) -> dict[str, Path]:
    """Parse repeated ``NAME=DIR`` options into a package map."""
    packages: dict[str, Path] = {}
    for item in items:
        name, separator, directory = item.partition("=")
        if not separator or not name or not directory or "/" in name:
            raise ValueError(f"Expected NAME=DIR, got {item!r}")
        packages[name] = Path(directory)
    return packages


def _inside(root: Path, relative: str, uri: str) -> Path:
    base = root.resolve()
    try:
        path = (base / relative).resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise MeshError(f"Cannot resolve {uri!r}: {exc}") from exc
    if not path.is_relative_to(base):
        raise MeshError(f"Mesh path escapes its directory: {uri!r}")
    if not path.is_file():
        raise MeshError(f"Mesh file not found: {uri!r}")
    return path


def resolve_mesh(uri: str, base_dir: Path, packages: dict[str, Path]) -> Path:
    """Return the local file for ``uri`` or raise ``MeshError``."""
    if Path(uri).is_absolute() or PureWindowsPath(uri).anchor:
        raise MeshError(f"Absolute mesh path is not opened: {uri!r}")
    try:
        parsed = urlsplit(uri)
    except ValueError as exc:
        raise MeshError(f"Bad mesh URI {uri!r}") from exc
    if parsed.scheme == "package":
        name = parsed.netloc
        if name not in packages:
            raise MeshError(f"Package {name!r} is unknown; pass --package {name}=DIR")
        return _inside(packages[name], unquote(parsed.path).lstrip("/"), uri)
    if parsed.scheme == "file":
        if parsed.netloc.lower() not in ("", "localhost"):
            raise MeshError(f"Unsupported file URI: {uri!r}")
        return _inside(base_dir, url2pathname(parsed.path), uri)
    if parsed.scheme:
        raise MeshError(f"Mesh URI scheme {parsed.scheme!r} is not supported: {uri!r}")
    return _inside(base_dir, unquote(uri), uri)
