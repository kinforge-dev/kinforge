"""Migrate decoded Kinforge JSON documents between supported schema versions."""

from copy import deepcopy
from dataclasses import dataclass, replace
from typing import Any

from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.errors import Diagnostic, KinforgeError
from kinforge.parser.loader import DocumentAny, parse_object
from kinforge.review.diff import compare_documents

__all__ = ["MigrationChange", "migrate"]


@dataclass(frozen=True)
class MigrationChange:
    """One field replacement in a migration report."""

    pointer: str
    before: str
    after: str


_FORWARD_STEPS = {("0.1", "1.0"): MigrationChange("/version", "0.1", "1.0")}


def _compile(document: DocumentAny) -> CompiledModel:
    if document.version == "1.0":
        return compile_v1(document)
    return compile_v0(document)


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
    document_dict: dict[str, Any], target: str = "1.0"
) -> tuple[dict[str, Any], list[MigrationChange]]:
    """Return a migrated copy and its field changes, or raise a Kinforge error."""
    source = parse_object(document_dict)
    if target != "1.0":
        raise KinforgeError(
            diagnostics=(
                Diagnostic(
                    "/version",
                    "KF105",
                    f"Unsupported migration from {source.version!r} to {target!r}",
                    remedy="Use '1.0' as the migration target.",
                ),
            )
        )

    original = _compile(source)
    result = deepcopy(document_dict)
    if source.version == target:
        return result, []

    change = _FORWARD_STEPS[source.version, target]
    result["version"] = change.after
    migrated = parse_object(result)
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
