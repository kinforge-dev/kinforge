"""Lock the inputs a model depends on: the document, component files and meshes.

``kinforge lock FILE`` writes ``<stem>.lock.json`` with a SHA-256 for each input;
``kinforge build FILE --frozen`` refuses to build when any of them differs. The
lock holds no package version (``pip`` lock files cover those) and no absolute
path, so a project copied elsewhere still verifies. See docs/lock.md.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Mapping, Optional, Tuple

from kinforge.assets import resolve_assets
from kinforge.errors import Diagnostic, KinforgeError, SchemaValidationError, pointer
from kinforge.parser.loader import load_document, read_object

FORMAT = "kinforge.lock/1"
PROFILE = "components/1"
_KEYS = {
    "format",
    "kinforge_interpretation",
    "document",
    "components",
    "assets",
    "unlocked",
}


@dataclass(frozen=True)
class ComponentLock:
    id: str
    path: str
    version: str
    sha256: str
    depends_on: Tuple[str, ...] = ()


@dataclass(frozen=True)
class AssetLock:
    uri: str
    path: str
    sha256: str
    used_by: Tuple[str, ...] = ()


@dataclass(frozen=True)
class Lock:
    document_version: str
    document_path: str
    document_sha256: str
    components: Tuple[ComponentLock, ...] = ()
    assets: Tuple[AssetLock, ...] = ()
    unlocked: Tuple[str, ...] = field(default=())


def default_lock_path(document: str | Path) -> Path:
    """``<stem>.lock.json`` beside the document."""
    path = Path(document)
    return path.with_name(f"{path.stem}.lock.json")


def canonical_sha256(data: object) -> str:
    """SHA-256 of canonical JSON (sorted keys, compact), so layout never matters."""
    text = json.dumps(
        data, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=False
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _relative(path: Path, directory: Path) -> str:
    return PurePosixPath(Path(os.path.relpath(path, directory)).as_posix()).as_posix()


def compute_lock(document: str | Path, lock_path: str | Path | None = None) -> Lock:
    """Hash the document, its declared components and its local meshes.

    Paths in the result are relative to the directory of ``lock_path`` (default:
    the document's directory). Raises ``KinforgeError`` when the document does not
    compile or a local mesh cannot be resolved.
    """
    from kinforge.api import compile as compile_document

    source = Path(document).resolve()
    directory = (
        Path(lock_path).resolve().parent if lock_path is not None else source.parent
    )
    doc = load_document(source)
    components = []
    owners: Dict[str, str] = {}
    for loaded in sorted(
        getattr(doc, "loaded_components", {}).values(), key=lambda c: c.key
    ):
        file = source.parent / loaded.relpath
        data = read_object(file)
        components.append(
            ComponentLock(
                loaded.key,
                _relative(file, directory),
                loaded.version,
                canonical_sha256(data),
            )
        )
        owners[loaded.relpath] = loaded.key
    model = compile_document(doc)
    records, issues = resolve_assets(model, source)
    # Missing, unreadable or escaping meshes cannot be locked. Absolute, package,
    # remote and other external URIs are listed as unlocked instead.
    blocking = [d for d in issues if d.code not in ("KF108", "KF109")]
    if blocking:
        raise SchemaValidationError(diagnostics=tuple(blocking))
    used: Dict[str, set[str]] = {}
    hashes: Dict[str, Tuple[str, str]] = {}
    external = set()
    for record in records:
        if record.kind not in ("relative", "file") or record.resolved_path is None:
            external.add(record.uri)
            continue
        where = record.pointer.partition("#")[0] if "#" in record.pointer else ""
        used.setdefault(record.uri, set()).add(owners.get(where, "document"))
        assert record.sha256 is not None
        hashes[record.uri] = (_relative(record.resolved_path, directory), record.sha256)
    assets = tuple(
        AssetLock(uri, hashes[uri][0], hashes[uri][1], tuple(sorted(used[uri])))
        for uri in sorted(hashes)
    )
    return Lock(
        str(getattr(doc, "version", "")),
        _relative(source, directory),
        canonical_sha256(read_object(source)),
        tuple(components),
        assets,
        tuple(sorted(external)),
    )


def lock_to_data(lock: Lock) -> Dict[str, Any]:
    return {
        "format": FORMAT,
        "kinforge_interpretation": {
            "document_version": lock.document_version,
            "profile": PROFILE,
        },
        "document": {"path": lock.document_path, "sha256": lock.document_sha256},
        "components": [
            {
                "id": c.id,
                "path": c.path,
                "version": c.version,
                "sha256": c.sha256,
                "depends_on": list(c.depends_on),
            }
            for c in lock.components
        ],
        "assets": [
            {
                "uri": a.uri,
                "path": a.path,
                "sha256": a.sha256,
                "used_by": list(a.used_by),
            }
            for a in lock.assets
        ],
        "unlocked": list(lock.unlocked),
    }


def render_lock(lock: Lock) -> bytes:
    """Canonical bytes: sorted keys, two-space indent, trailing newline."""
    text = json.dumps(lock_to_data(lock), sort_keys=True, indent=2, allow_nan=False)
    return (text + "\n").encode("utf-8")


def _bad(message: str, where: str = "") -> SchemaValidationError:
    return SchemaValidationError(diagnostics=(Diagnostic(where, "KF111", message),))


def read_lock(path: str | Path) -> Lock:
    """Read a lock strictly; any problem is a ``KF111`` error."""
    try:
        data = json.loads(Path(path).read_bytes().decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise _bad(f"Cannot read lock file {path}: {exc}") from exc
    try:
        return _parse(data)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise _bad(f"Malformed lock file {path}: {exc!r}") from exc


def _strings(values: object, what: str) -> Tuple[str, ...]:
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        raise ValueError(f"{what} must be a list of strings")
    return tuple(values)


def _parse(data: object) -> Lock:
    if not isinstance(data, dict) or set(data) != _KEYS:
        raise ValueError("unexpected or missing top-level keys")
    if data["format"] != FORMAT:
        raise ValueError(f"unsupported format {data['format']!r}")
    interp, doc = data["kinforge_interpretation"], data["document"]
    if set(interp) != {"document_version", "profile"} or set(doc) != {"path", "sha256"}:
        raise ValueError("unexpected keys in interpretation or document")
    components = []
    for item in data["components"]:
        if set(item) != {"id", "path", "version", "sha256", "depends_on"}:
            raise ValueError("unexpected keys in a component entry")
        components.append(
            ComponentLock(
                str(item["id"]),
                str(item["path"]),
                str(item["version"]),
                str(item["sha256"]),
                _strings(item["depends_on"], "depends_on"),
            )
        )
    assets = []
    for item in data["assets"]:
        if set(item) != {"uri", "path", "sha256", "used_by"}:
            raise ValueError("unexpected keys in an asset entry")
        assets.append(
            AssetLock(
                str(item["uri"]),
                str(item["path"]),
                str(item["sha256"]),
                _strings(item["used_by"], "used_by"),
            )
        )
    return Lock(
        str(interp["document_version"]),
        str(doc["path"]),
        str(doc["sha256"]),
        tuple(components),
        tuple(assets),
        _strings(data["unlocked"], "unlocked"),
    )


def _short(digest: Optional[str]) -> str:
    return digest[:12] if digest else "absent"


def verify_lock(
    document: str | Path, lock: Lock, lock_path: str | Path | None = None
) -> List[Diagnostic]:
    """Differences between ``lock`` and the inputs now on disk (``KF112``).

    Each names the first dependency chain, such as
    ``cell.json -> conveyor@1 -> meshes/roller.stl``, with both digests.
    """
    try:
        now = compute_lock(document, lock_path)
    except KinforgeError as exc:
        return [
            Diagnostic(d.pointer, "KF112", f"Cannot recompute the lock: {d.message}")
            for d in exc.diagnostics
        ] or [Diagnostic("", "KF112", f"Cannot recompute the lock: {exc}")]
    root = Path(lock.document_path).name
    found: List[Diagnostic] = []

    def differ(chain: str, where: str, expected: Optional[str], actual: Optional[str]):
        found.append(
            Diagnostic(
                where,
                "KF112",
                f"{chain}: locked {_short(expected)}, now {_short(actual)}",
                remedy="Run 'kinforge lock' to accept the change.",
            )
        )

    if lock.document_version != now.document_version:
        differ(root, pointer("version"), lock.document_version, now.document_version)
    if lock.document_sha256 != now.document_sha256:
        differ(root, pointer("document"), lock.document_sha256, now.document_sha256)
    old_c = {c.id: c for c in lock.components}
    new_c = {c.id: c for c in now.components}
    for key in sorted(old_c.keys() | new_c.keys()):
        a, b = old_c.get(key), new_c.get(key)
        if a is None or b is None or a.sha256 != b.sha256 or a.path != b.path:
            differ(
                f"{root} -> {key}",
                pointer("components", key),
                a.sha256 if a else None,
                b.sha256 if b else None,
            )
    old_a = {a.uri: a for a in lock.assets}
    new_a = {a.uri: a for a in now.assets}
    for uri in sorted(old_a.keys() | new_a.keys()):
        a, b = old_a.get(uri), new_a.get(uri)
        if a is None or b is None or a.sha256 != b.sha256 or a.path != b.path:
            users = (a or b).used_by if (a or b) else ()
            chain = " -> ".join([root, *(u for u in users if u != "document"), uri])
            differ(
                chain,
                pointer("assets", uri),
                a.sha256 if a else None,
                b.sha256 if b else None,
            )
    if lock.unlocked != now.unlocked:
        found.append(
            Diagnostic(
                pointer("unlocked"),
                "KF112",
                f"{root}: the external mesh URIs changed ({list(lock.unlocked)} -> "
                f"{list(now.unlocked)})",
                remedy="Run 'kinforge lock' to accept the change.",
            )
        )
    return found


__all__ = [
    "AssetLock",
    "ComponentLock",
    "Lock",
    "canonical_sha256",
    "compute_lock",
    "default_lock_path",
    "read_lock",
    "render_lock",
    "verify_lock",
]
