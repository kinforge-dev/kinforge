"""Serialize before touching destinations, then replace complete files."""

import json
import os
import shutil
import tempfile
from collections.abc import Mapping
from pathlib import Path
from xml.etree.ElementTree import Element, ParseError, tostring  # nosec B405

from defusedxml.ElementTree import fromstring  # type: ignore[import-untyped]

from kinforge.errors import ExportError


def xml_bytes(root: Element) -> bytes:
    try:
        data: bytes = tostring(root, encoding="utf-8", xml_declaration=True)
        # ElementTree can emit illegal control characters in a string field.
        fromstring(data)
        return data
    except (ParseError, TypeError, ValueError, OSError) as exc:
        raise ExportError(f"Cannot serialize XML: {exc}") from exc


def state_bytes(values: Mapping[str, float]) -> bytes:
    normalized = {k: abs(v) if v == 0 else v for k, v in values.items()}
    try:
        return json.dumps(normalized, sort_keys=True, indent=2, allow_nan=False).encode(
            "utf-8"
        )
    except (TypeError, ValueError) as exc:
        raise ExportError(f"Cannot serialize joint state: {exc}") from exc


class _RollbackError(Exception):
    """Recovery files must survive a second filesystem failure."""


def _commit(staged: dict[Path, Path], backups: dict[Path, Path]) -> None:
    replaced = []
    try:
        for path, candidate in staged.items():
            os.replace(candidate, path)
            replaced.append(path)
    except OSError:
        try:
            for path in reversed(replaced):
                if path in backups:
                    os.replace(backups[path], path)
                else:
                    path.unlink()
        except OSError as exc:
            raise _RollbackError from exc
        raise


def write_artifacts(files: Mapping[Path, bytes], *, source: Path | None = None) -> None:
    """Stage sibling outputs on the destination filesystem. Publish in input order."""
    if not files:
        return
    parent = next(iter(files)).parent
    try:
        for path in files:
            if path.parent != parent or path == Path("-"):
                raise ExportError(f"Expected a sibling output filename, got {path}")
            if path.is_symlink() or (path.exists() and not path.is_file()):
                raise ExportError(f"Output path is not a file or is a symlink: {path}")
            if source is not None and path.exists() and path.samefile(source):
                raise ExportError(f"Output would overwrite input: {path}")
        parent.mkdir(parents=True, exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix=".kinforge-", dir=parent))
        _stage(directory, files)
    except (ValueError, OSError) as exc:
        raise ExportError(f"Cannot write build outputs: {exc}") from exc


def _stage(directory: Path, files: Mapping[Path, bytes]) -> None:
    staged: dict[Path, Path] = {}
    backups: dict[Path, Path] = {}
    preserve = False
    try:
        (directory / "old").mkdir()
        for i, (path, data) in enumerate(files.items()):
            candidate = directory / f"new-{i}"
            candidate.write_bytes(data)
            if path.exists():
                backup = directory / "old" / path.name
                shutil.copy2(path, backup)
                backups[path] = backup
                candidate.chmod(path.stat().st_mode & 0o777)
            staged[path] = candidate
        try:
            _commit(staged, backups)
        except _RollbackError as exc:
            preserve = True
            raise ExportError(
                f"Rollback failed. Recover backups from {directory / 'old'}"
            ) from exc
    finally:
        if not preserve:
            shutil.rmtree(directory)
