from pathlib import Path

from kinforge.parser.models_v0 import DocumentV0
from kinforge.parser.validator import load_and_validate


def load_document(path: str | Path) -> DocumentV0:
    return load_and_validate(Path(path))
