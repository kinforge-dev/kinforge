from __future__ import annotations

import bisect
import codecs
import hashlib
import json
import os
import re
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any, NoReturn, Union

from pydantic import ValidationError

from kinforge.errors import Diagnostic, SchemaValidationError, pointer
from kinforge.limits import DEFAULT_LIMITS, Limits
from kinforge.parser.diagnostics import validation_diagnostics
from kinforge.parser.models_v0 import DocumentV0
from kinforge.parser.models_v1 import DocumentV1
from kinforge.parser.models_v1_1 import DocumentV11

DocumentAny = Union[DocumentV0, DocumentV1, DocumentV11]

# The defaults, under the names earlier versions exported.
MAX_INPUT_BYTES = DEFAULT_LIMITS.max_input_bytes
MAX_JSON_DEPTH = DEFAULT_LIMITS.max_depth
MAX_INT_DIGITS = DEFAULT_LIMITS.max_int_digits

_BOMS: tuple[tuple[bytes, str], ...] = (
    (codecs.BOM_UTF8, "UTF-8"),
    (codecs.BOM_UTF32_LE, "UTF-32 LE"),
    (codecs.BOM_UTF32_BE, "UTF-32 BE"),
    (codecs.BOM_UTF16_LE, "UTF-16 LE"),
    (codecs.BOM_UTF16_BE, "UTF-16 BE"),
)


def _fail_read(
    message: str, source: str, cause: BaseException | None = None, where: str = ""
) -> NoReturn:
    issue = Diagnostic(where, "KF101", f"Failed to read JSON from {source}: {message}")
    if cause is not None:
        raise SchemaValidationError(diagnostics=(issue,)) from cause
    raise SchemaValidationError(diagnostics=(issue,))


def _read_bytes(file_path: Path, limits: Limits) -> bytes:
    source = str(file_path)
    try:
        size = file_path.stat().st_size
        if size > limits.max_input_bytes:
            _fail_read(
                f"input size ({size} bytes) exceeds maximum "
                f"({limits.max_input_bytes} bytes)",
                source,
            )
        return file_path.read_bytes()
    except OSError as e:
        _fail_read(str(e), source, e)


def _decode(raw: bytes, source: str) -> str:
    for bom, label in _BOMS:
        if raw.startswith(bom):
            _fail_read(
                f"byte-order mark ({label} BOM) is not allowed; save as UTF-8 without BOM",
                source,
            )
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as e:
        _fail_read(f"invalid UTF-8 encoding ({e})", source, e)


def _int_parser(limit: int) -> Callable[[str], int]:
    def parse(token: str) -> int:
        digits = len(token) - (1 if token.startswith("-") else 0)
        if digits > limit:
            raise ValueError(
                f"integer literal ({digits} digits) exceeds maximum ({limit} digits)"
            )
        return int(token)

    return parse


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


def _check_text_depth(text: str, source: str, limit: int) -> None:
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
            if depth > limit:
                _fail_read(f"nesting depth exceeds maximum ({limit})", source)
        elif char in "]}":
            depth = max(depth - 1, 0)


_KEY_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|[{}\[\],:]|[^\s{}\[\],:"]+', re.DOTALL)


def _key_positions(text: str) -> dict[tuple[tuple[str | int, ...], str], list[int]]:
    """Offsets of every object key in valid JSON text, by (path of its object, key).

    One linear, iterative pass; it only runs once a duplicate key is known, to say where
    each occurrence is. Text that ``json`` accepted is the only input.
    """
    found: dict[tuple[tuple[str | int, ...], str], list[int]] = {}
    # frames: [kind, path, key-or-index, expecting]; kind "o" object, "a" array
    stack: list[list[Any]] = []

    def child_path() -> tuple[str | int, ...]:
        if not stack:
            return ()
        top = stack[-1]  # the key (object) or the index (array) of the value
        return (*top[1], top[2])

    for match in _KEY_TOKEN.finditer(text):
        lexeme = match.group()
        if lexeme == "{":
            path = child_path()
            stack.append(["o", path, None, "key"])
        elif lexeme == "[":
            path = child_path()
            stack.append(["a", path, 0, "value"])
        elif lexeme in "}]":
            if stack:
                stack.pop()
        elif lexeme == ",":
            if stack:
                top = stack[-1]
                if top[0] == "a":
                    top[2] += 1
                else:
                    top[3] = "key"
        elif lexeme == ":":
            if stack and stack[-1][0] == "o":
                stack[-1][3] = "value"
        elif stack and stack[-1][0] == "o" and stack[-1][3] == "key":
            top = stack[-1]
            top[2] = json.loads(lexeme)
            top[3] = "colon"
            found.setdefault((top[1], top[2]), []).append(match.start())
    return found


def _line_starts(text: str) -> list[int]:
    """Offsets at which each line starts, found once for every report that follows."""
    starts = [0]
    at = text.find("\n")
    while at != -1:
        starts.append(at + 1)
        at = text.find("\n", at + 1)
    return starts


def _line_column(starts: list[int], offset: int) -> tuple[int, int]:
    line = bisect.bisect_right(starts, offset)
    return line, offset - starts[line - 1] + 1


MAX_DUPLICATE_REPORTS = 1000  # more are not built; the error keeps 100 of these anyway


def _duplicate_key_issues(
    root: dict[str, Any], tracker: _ObjectTracker, text: str
) -> tuple[Diagnostic, ...]:
    """One KF103 per repeated key, at the pointer of the repeated key itself.

    Each names where the first occurrence is, so the author can see which value won.
    """
    positions = _key_positions(text)
    starts = _line_starts(text)
    issues: set[Diagnostic] = set()
    stack: list[tuple[tuple[str | int, ...], Any]] = [((), root)]
    while stack:
        path, node = stack.pop()
        entry = tracker.repeated.get(id(node))
        if entry is not None:
            for key in entry[1]:
                offsets = positions.get((path, key), [])
                if len(offsets) < 2:  # not locatable: report on the object as before
                    issues.add(
                        Diagnostic(
                            pointer(*path), "KF103", f"Duplicate object key {key!r}"
                        )
                    )
                    continue
                first = _line_column(starts, offsets[0])
                for later in offsets[1:]:
                    if len(issues) >= MAX_DUPLICATE_REPORTS:
                        return tuple(issues)
                    line, column = _line_column(starts, later)
                    issues.add(
                        Diagnostic(
                            pointer(*path, key),
                            "KF103",
                            f"Duplicate object key {key!r} at line {line}, column "
                            f"{column}; the first is at line {first[0]}, column "
                            f"{first[1]}, and the last one wins",
                        )
                    )
        for step, child in _iter_children(node, tracker.shadowed):
            stack.append(((*path, step), child))
    return tuple(issues)


def _check_array_sizes(root: Any, source: str, limit: int) -> None:
    """Reject an array with more than ``limit`` items, naming where it is."""
    stack: list[tuple[tuple[str | int, ...], Any]] = [((), root)]
    while stack:
        path, node = stack.pop()
        if isinstance(node, list):
            if len(node) > limit:
                _fail_read(
                    f"array has {len(node)} items, more than the maximum ({limit})",
                    source,
                    where=pointer(*path),
                )
            children: Iterator[tuple[str | int, Any]] = enumerate(node)
        elif isinstance(node, dict):
            children = iter(node.items())
        else:
            continue
        for step, child in children:
            if isinstance(child, (dict, list)):
                stack.append(((*path, step), child))


def _object_from_text(text: str, source: str, limits: Limits) -> dict[str, Any]:
    _check_text_depth(text, source, limits.max_depth)
    tracker = _ObjectTracker()
    try:
        data = json.loads(
            text,
            object_pairs_hook=tracker.hook,
            parse_int=_int_parser(limits.max_int_digits),
        )
    except ValueError as e:
        _fail_read(str(e), source, e)
    _check_array_sizes(data, source, limits.max_array_items)

    if not isinstance(data, dict):
        issue = Diagnostic("", "KF103", "Expected a JSON object")
        raise SchemaValidationError(diagnostics=(issue,))
    if tracker.repeated:
        raise SchemaValidationError(
            diagnostics=_duplicate_key_issues(data, tracker, text)
        )
    return data


def object_from_bytes(
    raw: bytes, source: str = "<bytes>", limits: Limits = DEFAULT_LIMITS
) -> dict[str, Any]:
    """Parse JSON bytes with the same limits and checks as a file.

    ``source`` labels the diagnostics, as the file name does for a file.
    """
    if len(raw) > limits.max_input_bytes:
        _fail_read(
            f"input size ({len(raw)} bytes) exceeds maximum "
            f"({limits.max_input_bytes} bytes)",
            source,
        )
    return _object_from_text(_decode(raw, source), source, limits)


def object_from_text(
    text: str, source: str = "<text>", limits: Limits = DEFAULT_LIMITS
) -> dict[str, Any]:
    """Parse JSON text with the same limits and checks as a file."""
    try:
        raw = text.encode("utf-8")
    except UnicodeEncodeError as e:
        _fail_read(f"text is not valid Unicode ({e})", source, e)
    return object_from_bytes(raw, source, limits)


def check_object(
    data: Mapping[str, Any], source: str = "<mapping>", limits: Limits = DEFAULT_LIMITS
) -> None:
    """The size checks that apply to already decoded data (array lengths).

    Nesting depth, integer digits and duplicate keys are properties of text, and
    are not checked on a mapping.
    """
    _check_array_sizes(data, source, limits.max_array_items)


def read_object(path: str | Path, limits: Limits = DEFAULT_LIMITS) -> dict[str, Any]:
    source = Path(path)
    return _object_from_text(
        _decode(_read_bytes(source, limits), str(source)), str(source), limits
    )


def read_object_with_digest(
    path: str | Path, limits: Limits = DEFAULT_LIMITS
) -> tuple[dict[str, Any], str]:
    """Read a JSON object and the SHA-256 of the exact bytes that were parsed."""
    source = Path(path)
    raw = _read_bytes(source, limits)
    data = _object_from_text(_decode(raw, str(source)), str(source), limits)
    return data, hashlib.sha256(raw).hexdigest()


def load_document(path: str | Path, limits: Limits = DEFAULT_LIMITS) -> DocumentAny:
    """Read, validate and, for schema 1.1, load the component files it declares.

    ``limits`` bounds the document and every component file it names.
    """
    document = Path(path)
    return parse_object(
        read_object(document, limits),
        base_dir=document.resolve().parent,
        limits=limits,
    )


def parse_object(
    data: object,
    *,
    base_dir: str | os.PathLike[str] | None = None,
    limits: Limits = DEFAULT_LIMITS,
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
            directory = Path(base_dir) if base_dir is not None else None
            document.attach_components(directory, limits)
            document.attach_externals(directory, limits)
            return document
    except ValidationError as e:
        raise SchemaValidationError(diagnostics=validation_diagnostics(e)) from e

    issue = Diagnostic(
        "/version",
        "KF102",
        f"Unsupported version {ver!r} (expected '0.1', '1.0' or '1.1')",
    )
    raise SchemaValidationError(diagnostics=(issue,))
