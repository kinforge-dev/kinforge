"""Legacy helpers kept for compatibility; use ``kinforge.load`` instead.

They once accepted only schema 0.1. They now dispatch on the document version
like ``kinforge.load`` and warn that they are deprecated.
"""

import warnings
from pathlib import Path
from typing import Any

from kinforge.parser.loader import DocumentAny, parse_object, read_object


def validate_document(data: dict[str, Any]) -> DocumentAny:
    """Validate a decoded document of any supported version."""
    warnings.warn(
        "validate_document is deprecated; use kinforge.load(mapping)",
        DeprecationWarning,
        stacklevel=2,
    )
    return parse_object(data)


def load_and_validate(path: Path) -> DocumentAny:
    """Read and validate a file of any supported version."""
    warnings.warn(
        "load_and_validate is deprecated; use kinforge.load(path)",
        DeprecationWarning,
        stacklevel=2,
    )
    return parse_object(read_object(path), base_dir=Path(path).resolve().parent)
