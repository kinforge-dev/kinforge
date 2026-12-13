"""Resolve and bundle mesh assets from a local Kinforge model."""

from collections.abc import Iterable
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path, PureWindowsPath
from typing import Literal
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname

from kinforge.compiler.compiled import CompiledModel
from kinforge.errors import Diagnostic, ExportError, pointer
from kinforge.exporters.artifacts import write_artifacts

AssetKind = Literal["relative", "file", "absolute", "package", "remote", "unsupported"]


@dataclass(frozen=True)
class ResolvedAsset:
    """One mesh reference and the verified metadata of its local file."""

    uri: str
    pointer: str
    kind: AssetKind
    resolved_path: Path | None = None
    exists: bool | None = None
    size: int | None = None
    sha256: str | None = None


def _local_path(uri: str) -> tuple[AssetKind, Path | None]:
    if Path(uri).is_absolute() or PureWindowsPath(uri).anchor:
        return "absolute", None
    try:
        parsed = urlsplit(uri)
    except ValueError:
        return "unsupported", None
    if parsed.scheme == "file":
        if (
            parsed.netloc.lower() not in ("", "localhost")
            or parsed.query
            or parsed.fragment
        ):
            return "unsupported", None
        return "file", Path(url2pathname(parsed.path))
    if parsed.scheme == "package":
        return "package", None
    if parsed.scheme in ("http", "https"):
        return "remote", None
    if parsed.scheme:
        return "unsupported", None
    decoded = unquote(uri)
    if Path(decoded).is_absolute() or PureWindowsPath(decoded).anchor:
        return "absolute", None
    return "relative", Path(decoded)


def _resolve(
    uri: str, location: str, root: Path
) -> tuple[ResolvedAsset, Diagnostic | None]:
    kind, path = _local_path(uri)
    if path is None:
        code = "KF108" if kind == "absolute" else "KF109"
        return ResolvedAsset(uri, location, kind), Diagnostic(
            location, code, f"Non-relocatable {kind} mesh URI {uri!r}"
        )
    try:
        resolved = (root / path).resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        return ResolvedAsset(uri, location, kind), Diagnostic(
            location, "KF106", f"Cannot resolve mesh {uri!r}: {exc}"
        )
    if not resolved.is_relative_to(root):
        return ResolvedAsset(uri, location, kind), Diagnostic(
            location, "KF107", f"Mesh path escapes the input directory: {uri!r}"
        )

    digest = sha256()
    size = 0
    exists = None
    try:
        exists = resolved.is_file()
        if not exists:
            raise FileNotFoundError("expected a regular file")
        with resolved.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
                size += len(chunk)
    except OSError as exc:
        return ResolvedAsset(uri, location, kind, resolved, exists), Diagnostic(
            location, "KF106", f"Mesh is missing or unreadable: {uri!r} ({exc})"
        )
    return (
        ResolvedAsset(uri, location, kind, resolved, True, size, digest.hexdigest()),
        None,
    )


def resolve_assets(
    model: CompiledModel, source_path: str | Path
) -> tuple[tuple[ResolvedAsset, ...], tuple[Diagnostic, ...]]:
    """Inspect mesh references without fetching remote or package resources.

    Relative paths and local file URIs must resolve inside the input file's
    directory. Diagnostics use authored body pointers when available.
    """
    root = Path(source_path).parent.resolve()
    sources = {
        key: location
        for inst in model.instances.values()
        for key, location in (inst.sources or {}).items()
    }
    records = []
    diagnostics = set()
    for key, body in sorted(model.bodies.items()):
        base = sources.get(f"bodies/{key}", pointer("bodies", key))
        for role, geometry in (("visual", body.visual), ("collision", body.collision)):
            if geometry is not None and geometry.type == "mesh" and geometry.uri:
                record, issue = _resolve(geometry.uri, f"{base}/{role}/uri", root)
                records.append(record)
                if issue is not None:
                    diagnostics.add(issue)
    return tuple(records), tuple(sorted(diagnostics))


def bundle_assets(
    records: Iterable[ResolvedAsset], out_dir: str | Path
) -> dict[str, str]:
    """Publish verified local meshes under assets/ and map their original URIs.

    External references receive no rewrite. An invalid or changed local
    reference aborts the bundle before any files are written.
    """
    directory = Path(out_dir) / "assets"
    files: dict[Path, bytes] = {}
    rewrites = {}
    for record in sorted(records, key=lambda item: item.uri):
        if record.kind not in ("relative", "file"):
            continue
        path = record.resolved_path
        if path is None or record.exists is not True or record.sha256 is None:
            raise ExportError(f"Cannot bundle unresolved mesh {record.uri!r}")
        try:
            if path.resolve() != path or not path.is_file():
                raise ExportError(f"Mesh path changed since resolution: {record.uri!r}")
            data = path.read_bytes()
        except (OSError, RuntimeError, ValueError) as exc:
            raise ExportError(f"Cannot read mesh {record.uri!r}: {exc}") from exc
        digest = sha256(data).hexdigest()
        if digest != record.sha256:
            raise ExportError(f"Mesh changed since resolution: {record.uri!r}")
        destination = directory / f"{digest}-{path.name}"
        files[destination] = data
        rewrites[record.uri] = destination.relative_to(out_dir).as_posix()

    if files and directory.is_symlink():
        raise ExportError(f"Asset output directory is a symlink: {directory}")
    write_artifacts(files)
    return rewrites
