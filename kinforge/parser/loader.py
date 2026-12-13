import json
from pathlib import Path
from typing import Any, Union

from pydantic import ValidationError

from kinforge.errors import Diagnostic, SchemaValidationError
from kinforge.parser.diagnostics import validation_diagnostics
from kinforge.parser.models_v0 import DocumentV0
from kinforge.parser.models_v1 import DocumentV1
from kinforge.parser.models_v1_1 import DocumentV11

DocumentAny = Union[DocumentV0, DocumentV1, DocumentV11]


def read_object(path: str | Path) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as e:
        issue = Diagnostic("", "KF101", f"Failed to read JSON: {e}")
        raise SchemaValidationError(diagnostics=(issue,)) from e

    if not isinstance(data, dict):
        issue = Diagnostic("", "KF103", "Expected a JSON object")
        raise SchemaValidationError(diagnostics=(issue,))
    return data


def load_document(path: str | Path) -> DocumentAny:
    return parse_object(read_object(path))


def parse_object(data: object) -> DocumentAny:
    """Validate a decoded JSON object with the same rules as a file load."""
    if not isinstance(data, dict):
        issue = Diagnostic("", "KF103", "Expected a JSON object")
        raise SchemaValidationError(diagnostics=(issue,))
    ver = data.get("version")
    try:
        if ver == "0.1":
            return DocumentV0.model_validate(data)
        if ver == "1.0":
            return DocumentV1.model_validate(data)
        if ver == "1.1":
            return DocumentV11.model_validate(data)
    except ValidationError as e:
        raise SchemaValidationError(diagnostics=validation_diagnostics(e)) from e

    issue = Diagnostic(
        "/version",
        "KF102",
        f"Unsupported version {ver!r} (expected '0.1', '1.0' or '1.1')",
    )
    raise SchemaValidationError(diagnostics=(issue,))
