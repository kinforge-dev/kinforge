"""Fetch Universal Robots' UR5e description and expand it to a plain URDF.

The description comes from the official ROS 2 repository at a pinned commit.
The archive is checked against a recorded SHA-256 before anything is read, and
nothing downloaded is ever committed: it lives in a cache directory you pick.

Needs network access and ``pip install xacro`` (pure Python, no ROS install).

The description is BSD-3-Clause licensed, Copyright (c) Universal Robots A/S
and the other authors listed in its LICENSE file, which is kept in the cache
next to the meshes. See docs/viewer.md.
"""

from __future__ import annotations

import hashlib
import shutil
import tarfile
import urllib.request
from pathlib import Path

REPOSITORY = "UniversalRobots/Universal_Robots_ROS2_Description"
COMMIT = "0eb1a861f7772fceb38510d90fa2f98ec668070c"  # tag 4.4.1
ARCHIVE_URL = f"https://github.com/{REPOSITORY}/archive/{COMMIT}.tar.gz"
# SHA-256 of the archive GitHub served for COMMIT when this was recorded.
# GitHub does not promise byte-stable archives, so a mismatch is reported, not
# trusted; update it together with COMMIT after checking the new archive.
ARCHIVE_SHA256 = "049b01bfc2a91018c5648c026cdfe8fa952877cf53b5eef49010a472b21b69bf"
PACKAGE = "ur_description"
LICENSE = "BSD-3-Clause"
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024


class Ur5eUnavailable(RuntimeError):
    """The UR5e description cannot be fetched or expanded here."""


def _download(url: str, target: Path) -> str:
    digest = hashlib.sha256()
    size = 0
    try:
        # The URL is the https GitHub constant above, never user input.
        request = urllib.request.urlopen(url, timeout=60)  # nosec B310
        with request as response, target.open("wb") as out:
            for chunk in iter(lambda: response.read(1 << 20), b""):
                size += len(chunk)
                if size > MAX_ARCHIVE_BYTES:
                    raise Ur5eUnavailable("archive is larger than expected")
                digest.update(chunk)
                out.write(chunk)
    except OSError as exc:
        raise Ur5eUnavailable(f"cannot download {url}: {exc}") from exc
    return digest.hexdigest()


def _extract(tar: tarfile.TarFile, destination: Path) -> None:
    """Unpack ``tar``, refusing members that would leave ``destination``."""
    if hasattr(tarfile, "data_filter"):  # Python 3.10.12, 3.11.4 and later
        tar.extractall(destination, filter="data")  # nosec B202
        return
    root = destination.resolve()
    for member in tar.getmembers():
        target = (destination / member.name).resolve()
        if not target.is_relative_to(root) or not (member.isfile() or member.isdir()):
            raise Ur5eUnavailable(f"unsafe archive member {member.name!r}")
    tar.extractall(destination)  # nosec B202 - every member was checked above


def fetch(cache: Path) -> Path:
    """Download, verify and unpack the description; return its directory."""
    source = cache / "ur_description"
    if (source / "urdf" / "ur.urdf.xacro").is_file():
        return source
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / f"{COMMIT}.tar.gz"
    found = _download(ARCHIVE_URL, archive)
    if found != ARCHIVE_SHA256:
        archive.unlink()
        raise Ur5eUnavailable(
            f"archive SHA-256 {found} does not match the recorded {ARCHIVE_SHA256}"
        )
    staging = cache / "unpack"
    shutil.rmtree(staging, ignore_errors=True)
    with tarfile.open(archive) as tar:
        _extract(tar, staging)
    (root,) = [p for p in staging.iterdir() if p.is_dir()]
    shutil.rmtree(source, ignore_errors=True)
    root.rename(source)
    shutil.rmtree(staging)
    return source


def expand(source: Path, out: Path, ur_type: str = "ur5e") -> Path:
    """Expand the xacro for ``ur_type`` to a plain URDF at ``out``."""
    try:
        import xacro
    except ImportError as exc:
        raise Ur5eUnavailable(
            "expanding the description needs: pip install xacro"
        ) from exc
    working = out.parent / "xacro_src"
    shutil.rmtree(working, ignore_errors=True)
    shutil.copytree(source / "urdf", working / "urdf")
    shutil.copytree(source / "config" / ur_type, working / "config" / ur_type)
    for path in (working / "urdf").rglob("*.xacro"):
        text = path.read_text(encoding="utf-8")
        path.write_text(
            text.replace(f"$(find {PACKAGE})", str(working)), encoding="utf-8"
        )
    try:
        document = xacro.process_file(
            str(working / "urdf" / "ur.urdf.xacro"),
            mappings={"name": ur_type, "ur_type": ur_type},
        )
    except Exception as exc:  # noqa: BLE001 - xacro raises its own error types
        raise Ur5eUnavailable(f"xacro could not expand the description: {exc}") from exc
    out.write_text(document.toxml(), encoding="utf-8")
    shutil.rmtree(working)
    return out


def prepare(cache: Path) -> tuple[Path, dict[str, Path]]:
    """Return the expanded UR5e URDF and the package map for its meshes."""
    source = fetch(cache)
    urdf = expand(source, cache / "ur5e.urdf")
    return urdf, {PACKAGE: source}
