from pathlib import Path
from typing import Any

from pydantic import ValidationError

from kinforge.errors import SchemaValidationError
from kinforge.parser.diagnostics import validation_diagnostics
from kinforge.parser.loader import read_object
from kinforge.parser.models_v0 import DocumentV0


def validate_document(data: dict[str, Any]) -> DocumentV0:
    try:
        return DocumentV0.model_validate(data)
    except ValidationError as e:
        raise SchemaValidationError(diagnostics=validation_diagnostics(e)) from e


def load_and_validate(path: Path) -> DocumentV0:
    return validate_document(read_object(path))
