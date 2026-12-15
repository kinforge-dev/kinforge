"""Pack and unpack a component as one deterministic, data-only archive.

A *component package* is a directory with a ``component.json`` manifest, the component
files, any assets they use, and a small fixture (a document that places the component
and a ``kinforge test`` suite of expected poses). ``pack`` turns it into a tar archive
whose bytes depend only on the files: entries sorted, timestamps, owners and modes
fixed, no compression. ``unpack`` verifies every member's SHA-256 against the manifest
**before anything is written**, refuses unsafe members, and ``check_package`` reuses the
lock verifier (``kinforge.lock``) and ``kinforge test`` on the fixture, offline.

An archive holds data only. Nothing in it is imported, executed or installed, and a
member that is a link, a device or an escaping path is rejected. See
docs/component-distribution.md and docs/component-archive.md.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import tarfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Mapping, Optional, Tuple

from kinforge.errors import Diagnostic, SchemaValidationError, pointer
from kinforge.exporters.artifacts import write_artifacts
from kinforge.lock import (
    compute_lock,
    default_lock_path,
    read_lock,
    render_lock,
    verify_lock,
)

FORMAT = "kinforge.component-package/1"
MANIFEST = "component.json"
MAX_FILES = 1000
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_TOTAL_BYTES = 128 * 1024 * 1024
# The archive file itself: the member cap plus room for tar headers and padding.
MAX_ARCHIVE_BYTES = MAX_TOTAL_BYTES + 2 * 1024 * 1024
MAX_PATH_CHARS = 240
MAX_SEGMENT_CHARS = 120
_WINDOWS_RESERVED = re.compile(r"^(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(\..*)?$", re.I)
_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
_VERSION = re.compile(r"^[0-9]+(\.[0-9]+)*$")
_SPDX = re.compile(r"^[A-Za-z0-9.+-]+( (AND|OR|WITH) [A-Za-z0-9.+-]+)*$")
_KEYS = {
    "format",
    "name",
    "version",
    "schema_versions",
    "owner",
    "source_url",
    "licenses",
    "fixture",
}


@dataclass(frozen=True)
class PackageFile:
    path: str
    size: int
    sha256: str
    license: Optional[str]


@dataclass(frozen=True)
class PackageManifest:
    name: str
    version: str
    schema_versions: Tuple[str, ...]
    owner: str
    source_url: str
    fixture_document: str
    fixture_suite: str
    files: Tuple[PackageFile, ...]


@dataclass(frozen=True)
class ChecklistItem:
    """One file that blocks redistribution until its licence is recorded."""

    path: str
    problem: str


@dataclass(frozen=True)
class Unpacked:
    manifest: PackageManifest
    directory: Path
    archive_sha256: str


def _bad(message: str, where: str = "", code: str = "KF120") -> SchemaValidationError:
    return SchemaValidationError(diagnostics=(Diagnostic(where, code, message),))


def _safe_path(path: object) -> str:
    """A relative POSIX member path that unpacks the same way everywhere, or ``KF120``.

    Refused: escapes, absolute and drive paths, backslashes, control and bidirectional
    format characters, ``:`` (an NTFS stream), Windows device names, segments ending in
    a dot or a space, and over-long paths or segments.
    """
    if not isinstance(path, str):
        raise _bad(f"member path {path!r} is not a string")
    parts = path.split("/")
    if (
        not path
        or "\\" in path
        or ":" in path
        or len(path) > MAX_PATH_CHARS
        or PurePosixPath(path).is_absolute()
        or any(unicodedata.category(ch) in ("Cc", "Cf") for ch in path)
        or any(
            part in ("", ".", "..")
            or part[-1] in ". "
            or len(part) > MAX_SEGMENT_CHARS
            or _WINDOWS_RESERVED.match(part)
            for part in parts
        )
    ):
        raise _bad(f"unsafe member path {path!r}", pointer("files", repr(path)))
    return PurePosixPath(path).as_posix()


def _fold(path: str) -> str:
    """The key two paths share when a case-insensitive or normalizing filesystem
    would store them as one file."""
    return unicodedata.normalize("NFC", path).casefold()


def _check_layout(paths: List[str]) -> None:
    """Refuse paths that would collide on disk: equal after case folding and
    Unicode normalization, or a file that is also a directory of another path."""
    seen: Dict[str, str] = {}
    for path in sorted(paths):
        key = _fold(path)
        if key in seen:
            raise _bad(
                f"member paths {seen[key]!r} and {path!r} name the same file on a "
                "case-insensitive or normalizing filesystem",
                pointer("files", repr(path)),
            )
        seen[key] = path
    for path in paths:
        parts = _fold(path).split("/")
        for i in range(1, len(parts)):
            prefix = "/".join(parts[:i])
            if prefix in seen:
                raise _bad(
                    f"member {seen[prefix]!r} is a file and also a directory of {path!r}",
                    pointer("files", repr(path)),
                )


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- the authored manifest -----------------------------------------------------------


def _authored(directory: Path) -> Dict[str, Any]:
    path = directory / MANIFEST
    try:
        data = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise _bad(f"cannot read {path}: {exc}") from exc
    if not isinstance(data, dict) or not set(data) <= _KEYS:
        extra = sorted(set(data) - _KEYS) if isinstance(data, dict) else "not an object"
        raise _bad(f"{MANIFEST}: unexpected keys {extra}")
    required = _KEYS - {"licenses"}
    missing = sorted(required - set(data))
    if missing:
        raise _bad(f"{MANIFEST}: missing {missing}")
    problems = []
    if data["format"] != FORMAT:
        problems.append(f"format must be {FORMAT!r}")
    if not isinstance(data["name"], str) or not _NAME.match(data["name"]):
        problems.append("name must be a component name")
    if not isinstance(data["version"], str) or not _VERSION.match(data["version"]):
        problems.append("version must be digits separated by dots")
    versions = data["schema_versions"]
    if not (
        isinstance(versions, list)
        and versions
        and all(isinstance(v, str) for v in versions)
    ):
        problems.append("schema_versions must be a non-empty list of strings")
    for key in ("owner", "source_url"):
        if not isinstance(data[key], str) or not data[key].strip():
            problems.append(f"{key} must be a non-empty string")
    fixture = data["fixture"]
    if not (
        isinstance(fixture, dict)
        and set(fixture) == {"document", "suite"}
        and all(isinstance(v, str) for v in fixture.values())
    ):
        problems.append("fixture needs exactly 'document' and 'suite' paths")
    licenses = data.get("licenses", {})
    if not isinstance(licenses, dict) or not all(
        isinstance(k, str) and isinstance(v, str) and _SPDX.match(v)
        for k, v in licenses.items()
    ):
        problems.append("licenses maps a member path to an SPDX licence expression")
    if problems:
        raise _bad(f"{MANIFEST}: " + "; ".join(problems))
    return data


def _payload(directory: Path) -> Dict[str, bytes]:
    """Every regular file under ``directory`` except the manifest, by member path."""
    files: Dict[str, bytes] = {}
    total = 0
    for path in sorted(directory.rglob("*")):
        if path.is_symlink():
            raise _bad(f"{path} is a link; a package holds regular files only")
        if path.is_dir():
            continue
        if not path.is_file():
            raise _bad(f"{path} is not a regular file")
        member = _safe_path(path.relative_to(directory).as_posix())
        if member == MANIFEST:
            continue
        size = path.stat().st_size
        if size > MAX_FILE_BYTES:
            raise _bad(f"{member} is {size} bytes, over the {MAX_FILE_BYTES} limit")
        total += size
        if len(files) + 1 > MAX_FILES or total > MAX_TOTAL_BYTES:
            raise _bad("the package has too many files or bytes")
        files[member] = path.read_bytes()
    return files


# --- pack ----------------------------------------------------------------------------


def pack(directory: str | Path, out: str | Path) -> str:
    """Write the package in ``directory`` to ``out``; return the archive's SHA-256.

    The fixture's lock (``kinforge lock``) is computed and added, so the archive
    carries the digests of the fixture, the component files and the assets. The bytes
    of the archive depend only on the files.
    """
    source = Path(directory)
    authored = _authored(source)
    files = _payload(source)
    document = _safe_path(authored["fixture"]["document"])
    suite = _safe_path(authored["fixture"]["suite"])
    for needed in (document, suite):
        if needed not in files:
            raise _bad(f"the fixture file {needed!r} is not in the package")
    document_path = source / document
    lock_path = default_lock_path(document_path)
    lock_member = lock_path.relative_to(source).as_posix()
    files[lock_member] = render_lock(compute_lock(document_path, lock_path))
    licenses = authored.get("licenses", {})
    unknown = sorted(set(licenses) - set(files))
    if unknown:
        raise _bad(f"licenses names files the package does not have: {unknown}")
    manifest = {
        **{k: authored[k] for k in sorted(authored) if k != "licenses"},
        "files": [
            {
                "path": member,
                "size": len(data),
                "sha256": _sha256(data),
                "license": licenses.get(member),
            }
            for member, data in sorted(files.items())
        ],
    }
    members = {
        MANIFEST: (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
    }
    members.update(files)
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for member in sorted(members, key=lambda m: (m != MANIFEST, m)):
            info = tarfile.TarInfo(member)
            info.size = len(members[member])
            info.mtime = 0
            info.mode = 0o644
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            tar.addfile(info, io.BytesIO(members[member]))
    data = buffer.getvalue()
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    write_artifacts({Path(out): data})
    return _sha256(data)


# --- unpack --------------------------------------------------------------------------


def _read_members(archive: Path) -> Dict[str, bytes]:
    members: Dict[str, bytes] = {}
    total = 0
    try:
        if archive.stat().st_size > MAX_ARCHIVE_BYTES:
            raise _bad(f"the archive {archive} is over the size limit")
        with tarfile.open(archive, mode="r:") as tar:
            for info in tar:
                name = _safe_path(info.name)
                if not info.isreg():
                    raise _bad(f"member {name!r} is not a regular file", name)
                if name in members:
                    raise _bad(f"member {name!r} appears twice", repr(name))
                if info.size > MAX_FILE_BYTES:
                    raise _bad(f"member {name!r} is over the size limit", name)
                total += info.size
                if len(members) + 1 > MAX_FILES + 1 or total > MAX_TOTAL_BYTES:
                    raise _bad("the archive has too many members or bytes")
                handle = tar.extractfile(info)
                assert handle is not None
                members[name] = handle.read()
    except tarfile.TarError as exc:
        raise _bad(f"cannot read the archive {archive}: {exc}") from exc
    except OSError as exc:
        raise _bad(f"cannot read the archive {archive}: {exc}") from exc
    _check_layout(list(members))
    return members


def _parse_manifest(data: bytes) -> PackageManifest:
    try:
        raw = json.loads(data.decode("utf-8"))
        files = tuple(
            PackageFile(f["path"], f["size"], f["sha256"], f["license"])
            for f in raw["files"]
        )
        manifest = PackageManifest(
            raw["name"],
            raw["version"],
            tuple(raw["schema_versions"]),
            raw["owner"],
            raw["source_url"],
            raw["fixture"]["document"],
            raw["fixture"]["suite"],
            files,
        )
        if raw["format"] != FORMAT:
            raise ValueError(f"unsupported format {raw['format']!r}")
    except (KeyError, TypeError, ValueError) as exc:
        raise _bad(f"{MANIFEST} is malformed: {exc!r}") from exc
    paths = [_safe_path(f.path) for f in files]
    if len(set(paths)) != len(paths):
        raise _bad(f"{MANIFEST} lists a file twice")
    _check_layout(paths)
    document = _safe_path(manifest.fixture_document)
    suite = _safe_path(manifest.fixture_suite)
    fixture = PurePosixPath(document)
    lock = fixture.with_name(f"{fixture.stem}.lock.json").as_posix()
    for needed, what in ((document, "document"), (suite, "suite"), (lock, "lock")):
        if needed not in paths:
            raise _bad(
                f"the fixture {what} {needed!r} is not a file of the package",
                pointer("fixture", what),
            )
    return manifest


def read_manifest(archive: str | Path) -> PackageManifest:
    """The manifest of ``archive`` (structure only; ``unpack`` verifies the digests)."""
    members = _read_members(Path(archive))
    if MANIFEST not in members:
        raise _bad(f"the archive has no {MANIFEST}")
    return _parse_manifest(members[MANIFEST])


def unpack(
    archive: str | Path,
    destination: str | Path,
    *,
    expected_sha256: Optional[str] = None,
) -> Unpacked:
    """Verify ``archive`` and write its files to the new directory ``destination``.

    Every digest is checked before any file is written. A changed byte is ``KF121``
    naming the file with the recorded and the actual digest; a member the manifest
    does not list, or a listed one that is missing, is ``KF121`` too. With
    ``expected_sha256`` (from a trusted release record) the archive as a whole is
    checked first. Nothing is executed or imported.
    """
    path = Path(archive)
    try:
        if path.stat().st_size > MAX_ARCHIVE_BYTES:
            raise _bad(f"the archive {path} is over the size limit")
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        whole = digest.hexdigest()
    except OSError as exc:
        raise _bad(f"cannot read the archive {path}: {exc}") from exc
    if expected_sha256 is not None and whole != expected_sha256:
        raise _bad(
            f"the archive digest is {whole[:12]}, the release record says "
            f"{expected_sha256[:12]}",
            code="KF121",
        )
    members = _read_members(path)
    if MANIFEST not in members:
        raise _bad(f"the archive has no {MANIFEST}")
    manifest = _parse_manifest(members.pop(MANIFEST))
    listed = {f.path: f for f in manifest.files}
    problems: List[Diagnostic] = []
    for name in sorted(listed.keys() | members.keys()):
        entry, data = listed.get(name), members.get(name)
        where = pointer("files", name)
        if entry is None:
            problems.append(
                Diagnostic(
                    where, "KF121", f"{name} is in the archive but not in the manifest"
                )
            )
        elif data is None:
            problems.append(
                Diagnostic(
                    where, "KF121", f"{name} is in the manifest but not in the archive"
                )
            )
        elif _sha256(data) != entry.sha256:
            problems.append(
                Diagnostic(
                    where,
                    "KF121",
                    f"{name} changed: recorded {entry.sha256[:12]}, now {_sha256(data)[:12]}",
                    remedy="Do not use this archive; fetch it again from the release record.",
                )
            )
        elif len(data) != entry.size:
            problems.append(Diagnostic(where, "KF121", f"{name} has a different size"))
    if problems:
        raise SchemaValidationError(diagnostics=tuple(problems))
    target = Path(destination)
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise _bad(f"{target} exists and is not an empty directory")
    groups: Dict[Path, Dict[Path, bytes]] = {}
    for name, data in sorted(members.items()):
        file = target / name
        groups.setdefault(file.parent, {})[file] = data
    (target / MANIFEST).parent.mkdir(parents=True, exist_ok=True)
    write_artifacts(
        {
            target
            / MANIFEST: (
                json.dumps(_manifest_json(manifest), indent=2, sort_keys=True) + "\n"
            ).encode()
        }
    )
    for group in groups.values():
        write_artifacts(group)
    return Unpacked(manifest, target, whole)


def _manifest_json(manifest: PackageManifest) -> Mapping[str, Any]:
    return {
        "format": FORMAT,
        "name": manifest.name,
        "version": manifest.version,
        "schema_versions": list(manifest.schema_versions),
        "owner": manifest.owner,
        "source_url": manifest.source_url,
        "fixture": {
            "document": manifest.fixture_document,
            "suite": manifest.fixture_suite,
        },
        "files": [
            {"path": f.path, "size": f.size, "sha256": f.sha256, "license": f.license}
            for f in manifest.files
        ],
    }


# --- the checks that run on an unpacked package -----------------------------------------


def check_package(directory: str | Path) -> List[Diagnostic]:
    """Verify the fixture's lock and run its suite against the unpacked package.

    Offline: the lock verifier re-hashes the document, the component files and the
    assets, then ``kinforge test`` evaluates the suite on the compiled fixture.
    Returns problems (``KF112`` lock mismatches, or ``KF122`` failing tests); empty
    means the package works here.
    """
    from kinforge.api import compile as compile_document
    from kinforge.api import load
    from kinforge.assertions.report import run_suites

    root = Path(directory)
    manifest = _parse_manifest((root / MANIFEST).read_bytes())
    document = root / manifest.fixture_document
    suite = root / manifest.fixture_suite
    lock_path = default_lock_path(document)
    problems = verify_lock(document, read_lock(lock_path), lock_path)
    if problems:
        return list(problems)
    result = run_suites(compile_document(load(document)), [suite])
    if result.status != "pass":
        return [
            Diagnostic(
                pointer("fixture", "suite"),
                "KF122",
                f"the fixture suite {manifest.fixture_suite} did not pass "
                f"({result.counts.failures} failed, {result.counts.errors} errors)",
            )
        ]
    return []


def manifest_of_directory(directory: str | Path) -> PackageManifest:
    """The manifest of an unpacked package, after checking every file against it.

    The same digest, listing and size rules as ``unpack`` apply to the files on disk:
    a changed, missing or extra file is ``KF121``.
    """
    root = Path(directory)
    manifest = _parse_manifest((root / MANIFEST).read_bytes())
    files = _payload(root)
    listed = {f.path: f for f in manifest.files}
    problems: List[Diagnostic] = []
    for name in sorted(listed.keys() | files.keys()):
        entry, data = listed.get(name), files.get(name)
        where = pointer("files", name)
        if entry is None:
            problems.append(
                Diagnostic(where, "KF121", f"{name} is present but not in the manifest")
            )
        elif data is None:
            problems.append(
                Diagnostic(where, "KF121", f"{name} is in the manifest but missing")
            )
        elif _sha256(data) != entry.sha256:
            problems.append(
                Diagnostic(
                    where,
                    "KF121",
                    f"{name} changed: recorded {entry.sha256[:12]}, now {_sha256(data)[:12]}",
                )
            )
    if problems:
        raise SchemaValidationError(diagnostics=tuple(problems))
    return manifest


def distribution_checklist(manifest: PackageManifest) -> List[ChecklistItem]:
    """Files that cannot be redistributed yet: no licence entry in the manifest."""
    return [
        ChecklistItem(f.path, "no SPDX licence recorded")
        for f in manifest.files
        if not f.license
    ]
