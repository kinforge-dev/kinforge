"""Read an existing SDF model well enough to place it, and say what was not read.

Kinforge does not import SDF. An *external model* is placed as an opaque
``<include>``; this reader only learns what a placement needs: the model's name and
pose, its canonical link, the names of the top-level links, joints and frames that can
be declared as anchors, the SHA-256 of every file read, and a list of what Kinforge
did not inspect (plugins, sensors, nested models and includes it did not follow).

Nothing here executes or downloads anything. Every path, including each nested
``<include>``, must stay inside the document's directory: an include that resolves
outside it, a remote or Fuel URI and an unresolved ``model://`` name are recorded as
not inspected, never followed. The XML is parsed with ``defusedxml`` (DTDs, entities
and external references refused) after the file size, the nesting depth and the number
of elements have been bounded.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import cast
from urllib.parse import unquote, urlsplit
from xml.etree.ElementTree import Element, ParseError  # nosec B405

from defusedxml.common import DefusedXmlException  # type: ignore[import-untyped]
from defusedxml.ElementTree import parse  # type: ignore[import-untyped]

from kinforge.assets import _local_path
from kinforge.errors import Diagnostic, SchemaValidationError
from kinforge.limits import DEFAULT_LIMITS, Limits

MAX_INCLUDE_DEPTH = 8
MAX_XML_DEPTH = 64
MAX_ELEMENTS = 200_000
MAX_UNINSPECTED = 1000

_NOT_INSPECTED = ("plugin", "sensor", "include", "model", "actor", "light")


@dataclass(frozen=True)
class SdfFile:
    """A file that was read: its path relative to the root and its SHA-256."""

    path: str
    sha256: str


@dataclass(frozen=True)
class Uninspected:
    """Content Kinforge did not look into, located by its element path."""

    kind: str
    path: str
    detail: str = ""


@dataclass(frozen=True)
class SdfModelInfo:
    """What a placement needs to know about an SDF model."""

    name: str
    pose: str | None
    relative_to: str | None
    canonical_link: str | None
    links: tuple[str, ...]
    joints: tuple[str, ...]
    frames: tuple[str, ...]
    models: tuple[str, ...]
    includes: tuple[str, ...]
    files: tuple[SdfFile, ...]
    uninspected: tuple[Uninspected, ...]
    file: str

    @property
    def anchors(self) -> tuple[str, ...]:
        """Names a placement may declare as anchors: links, frames and joints."""
        return tuple(sorted({*self.links, *self.frames, *self.joints}))


class ReadBudget:
    """What one read of SDF files may spend, shared by every include it follows.

    Each distinct file is read and parsed once (``cache``, keyed by its resolved path),
    ``<include>`` elements are counted whether or not they hit the cache, and the bytes
    of distinct files are added up, so a small world cannot fan out into hours of work.
    """

    def __init__(self, limits: Limits = DEFAULT_LIMITS) -> None:
        self.limits = limits
        self.includes = 0
        self.bytes = 0
        self.cache: dict[Path, SdfModelInfo] = {}

    def count_include(self, where: str) -> None:
        self.includes += 1
        if self.includes > self.limits.max_instances:
            raise BudgetExceeded(
                "KF117",
                f"{where}: more than {self.limits.max_instances} <include> elements "
                "in one read",
            )

    def add_bytes(self, size: int, where: str) -> None:
        self.bytes += size
        if self.bytes > self.limits.max_total_bytes:
            raise BudgetExceeded(
                "KF117",
                f"{where}: the SDF files read so far exceed {self.limits.max_total_bytes} "
                "bytes in total",
            )


class SdfModelError(Exception):
    """A reading problem, with the diagnostic code it is reported as."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class BudgetExceeded(SdfModelError):
    """A read spent more than its budget; the whole read stops, nothing is demoted."""


def resolve_model_uri(uri: str, base: Path, root: Path) -> Path:
    """The SDF file a model URI names, inside ``root``; ``SdfModelError`` otherwise.

    A relative path or ``file://`` URI is resolved against ``base`` (the directory of
    the file that names it), and ``model://name/...`` against ``root`` or its
    ``models`` folder (no search path and no environment variable is read). A
    directory means its ``model.sdf``.
    """
    split = _split(uri)
    if split is None:
        raise SdfModelError("KF109", f"The model URI {uri!r} cannot be used")
    scheme, text = split
    if scheme == "model":
        path = root / text
        if not path.exists() and (root / "models" / text).exists():
            path = root / "models" / text
    else:
        kind, local = _local_path(uri)
        if local is None:
            code = "KF108" if kind == "absolute" else "KF109"
            raise SdfModelError(code, f"Non-relocatable {kind} model URI {uri!r}")
        path = local if kind == "file" else base / local
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise SdfModelError("KF106", f"Cannot resolve model {uri!r}: {exc}") from exc
    if not resolved.is_relative_to(root):
        raise SdfModelError(
            "KF107", f"The model path escapes the document directory: {uri!r}"
        )
    if resolved.is_dir():
        resolved = resolved / "model.sdf"
    if not resolved.is_file():
        raise SdfModelError("KF106", f"The model file is missing: {uri!r}")
    return resolved


def _split(uri: str) -> tuple[str, str] | None:
    try:
        parts = urlsplit(uri)
    except ValueError:
        return None
    if parts.scheme == "model":
        text = unquote(parts.netloc + parts.path)
        return "model", text.lstrip("/")
    return parts.scheme, uri


def read_sdf_model(
    path: str | Path,
    *,
    root: str | Path | None = None,
    max_depth: int = MAX_INCLUDE_DEPTH,
    limits: Limits = DEFAULT_LIMITS,
    budget: ReadBudget | None = None,
) -> SdfModelInfo:
    """Read the one model in an SDF file (or a model directory's ``model.sdf``).

    ``root`` is the directory nothing may leave (default: the file's directory).
    Raises ``SchemaValidationError`` (KF117 for a file that is not one readable model,
    KF118 for an include cycle or an include chain deeper than ``max_depth``; the
    chain is in the message) and, for a path outside ``root``, KF107. ``budget`` is
    shared by several reads of one document (a file is then parsed once and the
    include count and bytes are added up, KF117 past ``limits``); by default each call
    has its own.
    """
    try:
        info = read_model(path, root, max_depth, budget or ReadBudget(limits))
    except SdfModelError as exc:
        raise SchemaValidationError(
            diagnostics=(Diagnostic("", exc.code, exc.message),)
        ) from exc
    return info


def read_model(
    path: str | Path, root: str | Path | None, max_depth: int, budget: ReadBudget
) -> SdfModelInfo:
    """``read_sdf_model`` without its conversion: raises ``SdfModelError`` as it is."""
    target = Path(path)
    base = (Path(root) if root is not None else target.parent).resolve()
    return _read(target.resolve(), base, max_depth, budget, ())


def _chain(chain: tuple[Path, ...], file: Path, root: Path) -> str:
    return " -> ".join(_rel(item, root) for item in (*chain, file))


def _read(
    file: Path, root: Path, max_depth: int, budget: ReadBudget, chain: tuple[Path, ...]
) -> SdfModelInfo:
    rel = _rel(file, root)
    if file in chain or len(chain) >= max_depth:
        shown = _chain(chain, file, root)
        why = "includes itself" if file in chain else f"nests more than {max_depth}"
        raise SdfModelError("KF118", f"The include chain {why}: {shown}")
    cached = budget.cache.get(file)
    if cached is not None:
        return cached
    try:
        data = _bytes(file, rel, budget.limits)
        budget.add_bytes(len(data), rel)
    except BudgetExceeded as exc:
        raise BudgetExceeded(
            exc.code, f"{exc.message} (include chain {_chain(chain, file, root)})"
        ) from exc
    digest = sha256(data).hexdigest()
    model = _model_element(data, rel)
    name = model.get("name") or ""
    if not name:
        raise SdfModelError("KF117", f"{rel}: the model has no name")
    uninspected: list[Uninspected] = []
    files = [SdfFile(rel, digest)]
    seen_files = {files[0]}
    included: list[str] = []
    top: dict[str, list[str]] = {"link": [], "joint": [], "frame": [], "model": []}
    for child in model:
        if child.tag in top and child.get("name"):
            top[child.tag].append(child.get("name", ""))
    uninspected.extend(_walk(model, f"model[{name}]"))
    for child in model:
        if child.tag != "include":
            continue
        uri = (child.findtext("uri") or "").strip()
        given = (child.findtext("name") or "").strip()
        place = f"model[{name}]/include[{given or uri}]"
        try:
            budget.count_include(_chain(chain, file, root))
        except BudgetExceeded as exc:
            raise BudgetExceeded(
                exc.code, f"{exc.message} (include chain {_chain(chain, file, root)})"
            ) from exc
        sub = _follow(uri, file.parent, root, max_depth, budget, (*chain, file), place)
        if isinstance(sub, Uninspected):
            uninspected.append(sub)
            included.append(given or uri)
        else:
            included.append(given or sub.name)
            for item in sub.files:
                if item not in seen_files:
                    seen_files.add(item)
                    files.append(item)
            if len(uninspected) <= 2 * MAX_UNINSPECTED:  # the list is capped on return
                uninspected.extend(
                    Uninspected(u.kind, f"{place}/{u.path}", u.detail)
                    for u in sub.uninspected
                )
    pose = model.find("pose")
    canonical = (model.findtext("canonical_link") or "").strip() or None
    info = SdfModelInfo(
        name=name,
        pose=_text(pose),
        relative_to=pose.get("relative_to") if pose is not None else None,
        canonical_link=canonical,
        links=tuple(top["link"]),
        joints=tuple(top["joint"]),
        frames=tuple(top["frame"]),
        models=tuple(top["model"]),
        includes=tuple(included),
        files=tuple(files),
        uninspected=_cap(uninspected),
        file=rel,
    )
    budget.cache[file] = info
    return info


def _follow(
    uri: str,
    base: Path,
    root: Path,
    max_depth: int,
    budget: ReadBudget,
    chain: tuple[Path, ...],
    place: str,
) -> SdfModelInfo | Uninspected:
    if not uri:
        return Uninspected("include", place, "the include has no uri")
    try:
        target = resolve_model_uri(uri, base, root)
    except SdfModelError as exc:
        return Uninspected("include", place, f"not followed: {exc.message}")
    return _read(target, root, max_depth, budget, chain)


def _walk(model: Element, here: str) -> Iterator[Uninspected]:
    """Plugins, sensors and nested content anywhere below the top-level model."""
    stack = [(model, here)]
    while stack:
        node, path = stack.pop()
        for child in node:
            tag = child.tag
            label = f"{tag}[{child.get('name')}]" if child.get("name") else tag
            where = f"{path}/{label}"
            if tag in ("plugin", "sensor", "model", "actor", "light"):
                yield Uninspected(tag, where)
            elif tag == "include" and node is not model:
                yield Uninspected("include", where, "inside a nested element")
            if len(where) < 400:
                stack.append((child, where))


def _cap(items: list[Uninspected]) -> tuple[Uninspected, ...]:
    ordered = sorted(items, key=lambda u: (u.path, u.kind, u.detail))
    if len(ordered) <= MAX_UNINSPECTED:
        return tuple(ordered)
    omitted = len(ordered) - MAX_UNINSPECTED
    kept = ordered[:MAX_UNINSPECTED]
    kept.append(Uninspected("more", "", f"{omitted} more entries not listed"))
    return tuple(kept)


def _text(node: Element | None) -> str | None:
    if node is None or node.text is None:
        return None
    text = " ".join(node.text.split())
    return text[:200] or None


def _rel(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.name


def _bytes(file: Path, rel: str, limits: Limits) -> bytes:
    try:
        size = file.stat().st_size
        if size > limits.max_input_bytes:
            raise SdfModelError(
                "KF117",
                f"{rel}: {size} bytes exceed the maximum ({limits.max_input_bytes})",
            )
        return file.read_bytes()
    except OSError as exc:
        raise SdfModelError("KF106", f"{rel}: cannot read the file ({exc})") from exc


def _parse_root(data: bytes, rel: str) -> Element:
    """The ``<sdf>`` element of a bounded, safely parsed file."""
    if data.count(b"<") > 2 * MAX_ELEMENTS:  # bounds depth and size before parsing
        raise SdfModelError(
            "KF117",
            f"{rel}: more than {MAX_ELEMENTS} elements or {MAX_XML_DEPTH} levels",
        )
    try:
        root = parse(
            BytesIO(data), forbid_dtd=True, forbid_entities=True, forbid_external=True
        ).getroot()
    except (ParseError, DefusedXmlException, LookupError, ValueError) as exc:
        raise SdfModelError("KF117", f"{rel}: not readable XML ({exc})") from exc
    _bound(root, rel)
    if root.tag != "sdf":
        raise SdfModelError("KF117", f"{rel}: the root element is not <sdf>")
    return cast(Element, root)


def _model_element(data: bytes, rel: str) -> Element:
    root = _parse_root(data, rel)
    models = [child for child in root if child.tag == "model"]
    others = sorted({child.tag for child in root if child.tag != "model"})
    if "world" in others:
        raise SdfModelError(
            "KF117", f"{rel}: this is a world file; name a file with one <model>"
        )
    if len(models) != 1 or others:
        found = len(models)
        raise SdfModelError(
            "KF117",
            f"{rel}: expected exactly one <model> and nothing else under <sdf>, found "
            f"{found} model(s)" + (f" and {', '.join(others)}" if others else ""),
        )
    return models[0]


def _bound(root: Element, rel: str) -> None:
    """Refuse deep or huge trees before anything walks them recursively."""
    stack = [(root, 1)]
    count = 0
    while stack:
        node, depth = stack.pop()
        count += 1
        if depth > MAX_XML_DEPTH or count > MAX_ELEMENTS:
            raise SdfModelError(
                "KF117",
                f"{rel}: more than {MAX_XML_DEPTH} levels or {MAX_ELEMENTS} elements",
            )
        stack.extend((child, depth + 1) for child in node)


__all__ = [
    "MAX_INCLUDE_DEPTH",
    "BudgetExceeded",
    "ReadBudget",
    "read_model",
    "SdfFile",
    "SdfModelError",
    "SdfModelInfo",
    "Uninspected",
    "read_sdf_model",
    "resolve_model_uri",
]
