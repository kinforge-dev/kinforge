"""Migrate decoded Kinforge JSON documents between supported schema versions."""

import json
import os
from copy import deepcopy
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.errors import Diagnostic, KinforgeError
from kinforge.limits import DEFAULT_LIMITS, Limits
from kinforge.parser.loader import (
    DocumentAny,
    _decode,
    _read_bytes,
    object_from_text,
    parse_object,
)
from kinforge.parser.models_v0 import DocumentV0
from kinforge.review.diff import compare_documents

DEFAULT_TARGET = "1.0"

__all__ = [
    "DEFAULT_TARGET",
    "MigrationChange",
    "migrate",
    "migrate_file",
    "migrate_text",
    "patch_version",
]


@dataclass(frozen=True)
class MigrationChange:
    """One field replacement in a migration report."""

    pointer: str
    before: str
    after: str


# Every supported step changes only the version string; 1.1 adds optional
# fields, so a document that is valid in the older version stays valid.
_FORWARD_STEPS = {
    ("0.1", "1.0"): MigrationChange("/version", "0.1", "1.0"),
    ("1.0", "1.1"): MigrationChange("/version", "1.0", "1.1"),
    ("0.1", "1.1"): MigrationChange("/version", "0.1", "1.1"),
}
_TARGETS = ("1.0", "1.1")


def _compile(document: DocumentAny) -> CompiledModel:
    if isinstance(document, DocumentV0):
        return compile_v0(document)
    return compile_v1(document)


def _normalize(model: CompiledModel) -> CompiledModel:
    """Ignore compiler version and the two representations of absent state."""
    return replace(
        model,
        version="",
        instances={
            name: replace(instance, initial_joints=instance.initial_joints or None)
            for name, instance in model.instances.items()
        },
    )


def migrate(
    document_dict: dict[str, Any],
    target: str = "1.0",
    *,
    base_dir: str | os.PathLike[str] | None = None,
) -> tuple[dict[str, Any], list[MigrationChange]]:
    """Return a migrated copy and its field changes, or raise a Kinforge error.

    ``base_dir`` is the directory of the document; it is needed only when the
    document declares components, whose files are read to check the result.
    """
    source = parse_object(document_dict, base_dir=base_dir)
    if target in _TARGETS and source.version == target:
        _compile(source)  # a source that does not compile is reported as itself first
        raise KinforgeError(
            diagnostics=(
                Diagnostic(
                    "/version",
                    "KF116",
                    f"The document is already at schema version {target!r}, so there "
                    "is nothing to migrate",
                    remedy="Ask for a newer target than the document's own version.",
                ),
            )
        )
    if target not in _TARGETS or (source.version, target) not in _FORWARD_STEPS:
        raise KinforgeError(
            diagnostics=(
                Diagnostic(
                    "/version",
                    "KF105",
                    f"Unsupported migration from {source.version!r} to {target!r}",
                    remedy="Use '1.0' or '1.1' as the target; versions only move forward.",
                ),
            )
        )

    original = _compile(source)
    result = deepcopy(document_dict)
    change = _FORWARD_STEPS[source.version, target]
    result["version"] = change.after
    migrated = parse_object(result, base_dir=base_dir)
    compiled = _compile(migrated)

    differences = [
        item
        for item in compare_documents(source, migrated)
        if item.head_pointer != change.pointer
    ]
    if differences:
        raise KinforgeError(
            diagnostics=tuple(
                Diagnostic(
                    item.head_pointer or item.base_pointer or "",
                    "KF105",
                    f"Migration changed {item.kind} {item.identity!r}",
                )
                for item in differences
            )
        )
    if _normalize(original) != _normalize(compiled):
        raise KinforgeError(
            diagnostics=(
                Diagnostic("/model", "KF105", "Migration changed the compiled model"),
            )
        )
    return result, [change]


def _skip_space(text: str, at: int) -> int:
    while at < len(text) and text[at] in " \t\r\n":
        at += 1
    return at


def patch_version(text: str, new: str) -> str | None:
    """Replace only the top-level ``"version"`` value in JSON ``text``.

    Key order, spacing, line endings, number spelling and every other byte
    stay as written. Returns ``None`` when the text cannot be patched in place:
    it is not an object, has no top-level ``"version"`` string, or does not parse
    the way a JSON object does.
    """
    decoder = json.JSONDecoder()
    at = _skip_space(text, 0)
    if at >= len(text) or text[at] != "{":
        return None
    at = _skip_space(text, at + 1)
    try:
        while at < len(text) and text[at] != "}":
            key, at = decoder.raw_decode(text, at)
            at = _skip_space(text, at)
            if not isinstance(key, str) or text[at] != ":":
                return None
            start = _skip_space(text, at + 1)
            value, end = decoder.raw_decode(text, start)
            if key == "version":
                if not isinstance(value, str):
                    return None
                return text[:start] + json.dumps(new) + text[end:]
            at = _skip_space(text, end)
            if text[at] == ",":
                at = _skip_space(text, at + 1)
    except (ValueError, IndexError):
        return None
    return None


def migrate_text(
    text: str,
    target: str = "1.0",
    *,
    base_dir: str | os.PathLike[str] | None = None,
    source: str = "<text>",
    limits: Limits = DEFAULT_LIMITS,
) -> tuple[str, list[MigrationChange]]:
    """Migrate JSON text; the result differs from ``text`` only in the version value.

    Key order, indentation, line endings and the spelling of every number and string
    are kept, because only the ``"version"`` literal is rewritten. If the text cannot
    be patched in place, the migrated object is written with two-space indentation
    instead. ``source`` names the text in diagnostics.
    """
    data = object_from_text(text, source, limits)
    result, changes = migrate(data, target, base_dir=base_dir)
    patched = patch_version(text, result["version"])
    if patched is None:
        patched = json.dumps(result, indent=2, allow_nan=False) + "\n"
    return patched, changes


def migrate_file(
    path: str | os.PathLike[str],
    target: str = "1.0",
    *,
    limits: Limits = DEFAULT_LIMITS,
) -> tuple[str, list[MigrationChange]]:
    """Read ``path`` and migrate its text; component paths resolve beside it."""
    source = Path(path)
    text = _decode(_read_bytes(source, limits), str(source))
    return migrate_text(
        text,
        target,
        base_dir=source.resolve().parent,
        source=str(source),
        limits=limits,
    )
