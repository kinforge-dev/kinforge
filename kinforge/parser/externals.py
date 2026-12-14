"""Read the SDF files that a document's ``external_models`` name (schema 1.1)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from kinforge.errors import Diagnostic, SchemaValidationError, pointer
from kinforge.importers.sdf_model import (
    ReadBudget,
    SdfModelError,
    SdfModelInfo,
    read_sdf_model,
    resolve_model_uri,
)
from kinforge.limits import DEFAULT_LIMITS, Limits


def load_externals(
    specs: Sequence[Any], base_dir: Path | None, limits: Limits = DEFAULT_LIMITS
) -> dict[str, SdfModelInfo]:
    """Read every external model once, reporting all problems together.

    Each ``uri`` must name a file or model directory inside ``base_dir`` (the
    document's directory); every declared anchor must exist in the model. Raises
    ``SchemaValidationError`` with pointers into ``/external_models``.
    """
    loaded: dict[str, SdfModelInfo] = {}
    issues: list[Diagnostic] = []
    if specs and base_dir is None:
        issues.append(
            Diagnostic(
                pointer("external_models"),
                "KF106",
                "External models need the document's directory to resolve",
                remedy="Load the document with load_document(path), or pass base_dir.",
            )
        )
        raise SchemaValidationError(diagnostics=tuple(issues))
    if not specs:
        return loaded
    root = Path(base_dir).resolve()  # type: ignore[arg-type]
    budget = ReadBudget(limits)  # shared: a file is parsed once, the totals are bounded
    for index, spec in enumerate(specs):
        where = pointer("external_models", index)
        try:
            budget.count_include("external_models")
            target = resolve_model_uri(spec.uri, root, root)
            info = read_sdf_model(target, root=root, budget=budget)
        except SdfModelError as exc:
            issues.append(Diagnostic(f"{where}/uri", exc.code, exc.message))
            continue
        except SchemaValidationError as exc:
            issues.extend(
                Diagnostic(f"{where}/uri", d.code, d.message) for d in exc.diagnostics
            )
            continue
        known = set(info.anchors)
        for k, anchor in enumerate(spec.anchors):
            if anchor not in known:
                issues.append(
                    Diagnostic(
                        f"{where}/anchors/{k}",
                        "KF117",
                        f"{anchor!r} is not a link, frame or joint of "
                        f"{info.name!r} ({info.file}); it has "
                        f"{', '.join(sorted(known)) or 'none'}",
                    )
                )
        loaded[spec.name] = info
    if issues:
        raise SchemaValidationError(diagnostics=tuple(issues))
    return loaded
