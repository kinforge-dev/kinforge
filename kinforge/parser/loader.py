from __future__ import annotations

import codecs
import hashlib
import json
import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NoReturn, Union

from pydantic import ValidationError

from kinforge.errors import Diagnostic, SchemaValidationError, pointer
from kinforge.parser.diagnostics import validation_diagnostics
from kinforge.parser.models_v0 import DocumentV0
from kinforge.parser.models_v1 import DocumentV1
from kinforge.parser.models_v1_1 import DocumentV11

DocumentAny = Union[DocumentV0, DocumentV1, DocumentV11]

MAX_INPUT_BYTES = 16 * 1024 * 1024
MAX_JSON_DEPTH = 64
MAX_INT_DIGITS = 4300

_BOMS: tuple[tuple[bytes, str], ...] = (
    (codecs.BOM_UTF8, "UTF-8"),
    (codecs.BOM_UTF32_LE, "UTF-32 LE"),
    (codecs.BOM_UTF32_BE, "UTF-32 BE"),
    (codecs.BOM_UTF16_LE, "UTF-16 LE"),
    (codecs.BOM_UTF16_BE, "UTF-16 BE"),
)


def _fail_read(message: str, cause: BaseException | None = None) -> NoReturn:
    issue = Diagnostic("", "KF101", f"Failed to read JSON: {message}")
    if cause is not None:
        raise SchemaValidationError(diagnostics=(issue,)) from cause
    raise SchemaValidationError(diagnostics=(issue,))


def _read_bytes(file_path: Path) -> bytes:
    try:
        size = file_path.stat().st_size
        if size > MAX_INPUT_BYTES:
            _fail_read(
                f"input size ({size} bytes) exceeds maximum ({MAX_INPUT_BYTES} bytes)"
            )
        return file_path.read_bytes()
    except OSError as e:
        _fail_read(str(e), e)


def _decode(raw: bytes) -> str:
    for bom, label in _BOMS:
        if raw.startswith(bom):
            _fail_read(
                f"byte-order mark ({label} BOM) is not allowed; save as UTF-8 without BOM"
            )
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as e:
        _fail_read(f"invalid UTF-8 encoding ({e})", e)


def _parse_int(token: str) -> int:
    digits = len(token) - (1 if token.startswith("-") else 0)
    if digits > MAX_INT_DIGITS:
        raise ValueError(
            f"integer literal ({digits} digits) exceeds maximum ({MAX_INT_DIGITS} digits)"
        )
    return int(token)


class _ObjectTracker:
    """Record duplicate object keys while json.loads builds dicts bottom-up."""

    def __init__(self) -> None:
        self.repeated: dict[int, tuple[dict[str, Any], list[str]]] = {}
        self.shadowed: dict[int, list[tuple[str, Any]]] = {}

    def hook(self, pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        obj: dict[str, Any] = {}
        dups: list[str] = []
        overwritten: list[tuple[str, Any]] = []
        for key, value in pairs:
            if key in obj:
                if key not in dups:
                    dups.append(key)
                overwritten.append((key, obj[key]))
            obj[key] = value
        if dups:
            self.repeated[id(obj)] = (obj, dups)
            self.shadowed[id(obj)] = overwritten
        return obj


def _iter_children(
    node: Any, shadowed: dict[int, list[tuple[str, Any]]]
) -> Iterator[tuple[str | int, Any]]:
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, (dict, list)):
                yield key, value
        for key, old_value in shadowed.get(id(node), ()):
            if isinstance(old_value, (dict, list)):
                yield key, old_value
    else:
        for idx, item in enumerate(node):
            if isinstance(item, (dict, list)):
                yield idx, item


# A JSON string, or one bracket outside strings. Strings are matched whole so
# brackets inside them and escaped quotes are ignored.
_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|[\[\]{}]', re.DOTALL)


def _check_text_depth(text: str) -> None:
    """Reject deep nesting before parsing.

    The json module recurses in C, and how it fails on very deep input differs
    between Python versions (RecursionError or a misleading syntax error). A
    linear scan of the text gives the same answer everywhere. Counting
    brackets also covers values hidden by duplicate keys.
    """
    depth = 0
    for match in _TOKEN.finditer(text):
        char = match.group()
        if char in "[{":
            depth += 1
            if depth > MAX_JSON_DEPTH:
                _fail_read(f"nesting depth exceeds maximum ({MAX_JSON_DEPTH})")
        elif char in "]}":
            depth = max(depth - 1, 0)


def _duplicate_key_issues(
    root: dict[str, Any], tracker: _ObjectTracker
) -> tuple[Diagnostic, ...]:
    issues: set[Diagnostic] = set()
    stack: list[tuple[tuple[str | int, ...], Any]] = [((), root)]
    while stack:
        path, node = stack.pop()
        entry = tracker.repeated.get(id(node))
        if entry is not None:
            loc = pointer(*path)
            for key in entry[1]:
                issues.add(Diagnostic(loc, "KF103", f"Duplicate object key {key!r}"))
        for step, child in _iter_children(node, tracker.shadowed):
            stack.append(((*path, step), child))
    return tuple(issues)


def _object_from_text(text: str) -> dict[str, Any]:
    _check_text_depth(text)
    tracker = _ObjectTracker()
    try:
        data = json.loads(
            text,
            object_pairs_hook=tracker.hook,
            parse_int=_parse_int,
        )
    except ValueError as e:
        _fail_read(str(e), e)

    if not isinstance(data, dict):
        issue = Diagnostic("", "KF103", "Expected a JSON object")
        raise SchemaValidationError(diagnostics=(issue,))
    if tracker.repeated:
        raise SchemaValidationError(diagnostics=_duplicate_key_issues(data, tracker))
    return data


def object_from_bytes(raw: bytes) -> dict[str, Any]:
    """Parse JSON bytes with the same limits and checks as a file."""
    if len(raw) > MAX_INPUT_BYTES:
        _fail_read(
            f"input size ({len(raw)} bytes) exceeds maximum ({MAX_INPUT_BYTES} bytes)"
        )
    return _object_from_text(_decode(raw))


def object_from_text(text: str) -> dict[str, Any]:
    """Parse JSON text with the same limits and checks as a file."""
    try:
        raw = text.encode("utf-8")
    except UnicodeEncodeError as e:
        _fail_read(f"text is not valid Unicode ({e})", e)
    return object_from_bytes(raw)


def read_object(path: str | Path) -> dict[str, Any]:
    return _object_from_text(_decode(_read_bytes(Path(path))))


def read_object_with_digest(path: str | Path) -> tuple[dict[str, Any], str]:
    """Read a JSON object and the SHA-256 of the exact bytes that were parsed."""
    raw = _read_bytes(Path(path))
    return _object_from_text(_decode(raw)), hashlib.sha256(raw).hexdigest()


def load_document(path: str | Path) -> DocumentAny:
    """Read, validate and, for schema 1.1, load the component files it declares."""
    document = Path(path)
    return parse_object(read_object(document), base_dir=document.resolve().parent)


def parse_object(
    data: object, *, base_dir: str | os.PathLike[str] | None = None
) -> DocumentAny:
    """Validate a decoded JSON object with the same rules as a file load.

    ``base_dir`` is the directory that component paths are relative to. It is
    needed only when the document declares components.
    """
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
            document = DocumentV11.model_validate(data)
            document.attach_components(Path(base_dir) if base_dir is not None else None)
            return document
    except ValidationError as e:
        raise SchemaValidationError(diagnostics=validation_diagnostics(e)) from e

    issue = Diagnostic(
        "/version",
        "KF102",
        f"Unsupported version {ver!r} (expected '0.1', '1.0' or '1.1')",
    )
    raise SchemaValidationError(diagnostics=(issue,))
