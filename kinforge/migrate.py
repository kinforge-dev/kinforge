"""Migrate decoded Kinforge JSON documents between supported schema versions."""

import os
from copy import deepcopy
from dataclasses import dataclass, replace
from typing import Any

from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.errors import Diagnostic, KinforgeError
from kinforge.parser.loader import DocumentAny, parse_object
from kinforge.parser.models_v0 import DocumentV0
from kinforge.review.diff import compare_documents

__all__ = ["MigrationChange", "migrate"]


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
    if target not in _TARGETS or (
        source.version != target and (source.version, target) not in _FORWARD_STEPS
    ):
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
    if source.version == target:
        return result, []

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
