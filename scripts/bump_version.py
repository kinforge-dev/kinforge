"""Prepare a patch increment for the post-merge workflow (Python 3.11+)."""

import re
import sys
import tomllib
from pathlib import Path


def bump(previous: str, current: str) -> tuple[str, str] | None:
    """Return (new version, updated file) unless this merge set a version."""
    version = tomllib.loads(current)["project"]["version"]
    if tomllib.loads(previous)["project"]["version"] != version:
        return None

    match = re.fullmatch(r"(\d+\.\d+\.)(\d+)", version, re.ASCII)
    if not match:
        raise ValueError(f"Expected major.minor.patch, got {version!r}")
    new = match[1] + str(int(match[2]) + 1)

    # Keep comments, whitespace and other tables byte-for-byte intact.
    section = re.search(r"(?ms)^\[project\][^\n]*\n(.*?)(?=^\[|\Z)", current)
    if not section:
        raise ValueError("Missing [project] table")
    field = re.search(r"""(?m)^[ \t]*version\s*=\s*["']([0-9.]+)["']""", section[1])
    if not field or field[1] != version:
        raise ValueError("Expected a literal project.version")
    start = section.start(1) + field.start(1)
    updated = current[:start] + new + current[start + len(version) :]
    if tomllib.loads(updated)["project"]["version"] != new:
        raise ValueError("Failed to update project.version")
    return new, updated


if __name__ == "__main__":
    path = Path("pyproject.toml")
    result = bump(sys.stdin.read(), path.read_text(encoding="utf-8"))
    if result:
        version, text = result
        path.write_text(text, encoding="utf-8")
        print(version)
