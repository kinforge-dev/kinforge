"""Public entry points for the Kinforge Python API."""

from importlib.metadata import PackageNotFoundError, version
from typing import TYPE_CHECKING

from kinforge.errors import (
    CompileError,
    Diagnostic,
    ExportError,
    KinforgeError,
    SchemaValidationError,
)
from kinforge.limits import Limits

if TYPE_CHECKING:
    from kinforge.api import BuildResult, build, compile, load, loads, render

__all__ = [
    "BuildResult",
    "CompileError",
    "Diagnostic",
    "ExportError",
    "KinforgeError",
    "Limits",
    "SchemaValidationError",
    "__version__",
    "build",
    "compile",
    "load",
    "loads",
    "render",
]

try:
    __version__ = version("kinforge")
except PackageNotFoundError:
    __version__ = "0+unknown"


def __getattr__(name: str) -> object:
    """Load the parser, compilers, and exporters on first API access."""
    if name in {"BuildResult", "build", "compile", "load", "loads", "render"}:
        from kinforge import api

        return getattr(api, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
