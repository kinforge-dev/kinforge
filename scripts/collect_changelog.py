"""Fold changelog fragments from ``changelog.d/`` into ``CHANGELOG.md``.

A fragment is one file per change named ``<issue-or-PR>.<type>.md``. The first
part is a number (``47.added.md``) or ``+short-slug`` for a change without a
number (``+faster-diff.changed.md``). The type is one of ``added``,
``changed``, ``fixed``, ``removed`` or ``security``. The body is the changelog
entry as Markdown, usually starting with a bold title.

Usage (run from anywhere; it works on the repository holding this script)::

    python scripts/collect_changelog.py              # preview the entries, change nothing
    python scripts/collect_changelog.py --release 1.2.0 --date 2027-01-31

``--release`` turns the current ``[Unreleased]`` section plus the fragments
into a new ``## [1.2.0] - 2027-01-31`` section, leaves an empty
``[Unreleased]`` above it and deletes the fragments it folded in. Entries
already under ``[Unreleased]`` come first within their type, then the
fragments sorted by number and then by name, so the result never depends on
the order files were created or listed.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date as _date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TYPES = {
    "added": "Added",
    "changed": "Changed",
    "fixed": "Fixed",
    "removed": "Removed",
    "security": "Security",
}
NAME = re.compile(
    r"(?P<id>[0-9]+|\+[a-z0-9]+(?:-[a-z0-9]+)*)\.(?P<type>[a-z]+)\.md", re.ASCII
)
UNRELEASED = "## [Unreleased]"


class FragmentError(Exception):
    """A fragment that cannot be used, with the file named in the message."""


def fragment_problem(name: str) -> str | None:
    """Why ``name`` is not a fragment file name, or None when it is."""
    match = NAME.fullmatch(name)
    if not match:
        return (
            f"{name}: expected <number>.<type>.md or +<slug>.<type>.md, "
            f"with type one of {', '.join(TYPES)}"
        )
    if match["type"] not in TYPES:
        return f"{name}: unknown type {match['type']!r}; use one of {', '.join(TYPES)}"
    return None


def _sort_key(name: str) -> tuple[int, int, str]:
    first = name.split(".", 1)[0]
    # numbered fragments first, by number; slugs after, alphabetically
    return (0, int(first), name) if first.isdigit() else (1, 0, name)


def read_fragments(directory: Path) -> dict[str, list[tuple[str, str]]]:
    """Entries per type as (file name, bullet text), in a deterministic order."""
    found: dict[str, list[tuple[str, str]]] = {}
    problems = []
    for path in sorted(directory.glob("*.md"), key=lambda p: _sort_key(p.name)):
        if path.name.lower() == "readme.md":
            continue
        problem = fragment_problem(path.name)
        if problem:
            problems.append(problem)
            continue
        body = path.read_text(encoding="utf-8").strip()
        if not body:
            problems.append(f"{path.name}: the fragment is empty")
            continue
        kind = NAME.fullmatch(path.name)["type"]  # type: ignore[index]
        found.setdefault(kind, []).append((path.name, _bullet(body)))
    if problems:
        raise FragmentError("\n".join(problems))
    return found


def _bullet(body: str) -> str:
    lines = body.splitlines()
    if lines[0].startswith("- "):
        return "\n".join(lines)
    return "\n".join(["- " + lines[0], *(f"  {x}" if x else "" for x in lines[1:])])


def _split_unreleased(text: str) -> tuple[str, str, str]:
    """Text before the section, the section body, text from the next release on."""
    start = text.find(UNRELEASED)
    if start < 0:
        raise FragmentError("CHANGELOG.md has no '## [Unreleased]' section")
    body_start = start + len(UNRELEASED)
    nxt = re.search(r"(?m)^## ", text[body_start:])
    end = body_start + nxt.start() if nxt else len(text)
    return text[:start], text[body_start:end], text[end:]


def _subsections(body: str) -> tuple[str, list[tuple[str, str]]]:
    """The text before the first ``###`` heading, and (heading, entries) pairs."""
    parts = re.split(r"(?m)^### (.+)$", body)
    return parts[0], [
        (parts[i].strip(), parts[i + 1].strip("\n")) for i in range(1, len(parts), 2)
    ]


def render(entries: dict[str, list[tuple[str, str]]]) -> str:
    """Fragments as ``### Type`` sections in Keep a Changelog order."""
    blocks = [
        f"### {TYPES[kind]}\n\n" + "\n\n".join(text for _, text in entries[kind])
        for kind in TYPES
        if entries.get(kind)
    ]
    return "\n\n".join(blocks)


def release(
    text: str, entries: dict[str, list[tuple[str, str]]], version: str, day: str
) -> str:
    """The changelog with ``[Unreleased]`` and the fragments folded into a release."""
    before, body, after = _split_unreleased(text)
    intro, existing = _subsections(body)
    merged: dict[str, list[str]] = {}
    order = [TYPES[k] for k in TYPES]
    for heading, content in existing:
        merged.setdefault(heading, []).append(content.strip("\n"))
        if heading not in order:
            order.append(heading)
    for kind, items in entries.items():
        merged.setdefault(TYPES[kind], []).extend(text for _, text in items)
    sections = [
        f"### {heading}\n\n" + "\n\n".join(x for x in merged[heading] if x)
        for heading in order
        if merged.get(heading)
    ]
    if not sections:
        raise FragmentError(
            "Nothing to release: no fragments and nothing under [Unreleased]"
        )
    note = intro.strip()
    release_text = f"## [{version}] - {day}\n\n" + (note + "\n\n" if note else "")
    release_text += "\n\n".join(sections) + "\n"
    return f"{before}{UNRELEASED}\n\n{release_text}\n{after.lstrip(chr(10))}"


def main(argv: list[str] | None = None) -> int:
    """Preview the fragments, or fold them into a release."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--release", metavar="VERSION", help="fold into this release")
    parser.add_argument("--date", help="release date, YYYY-MM-DD (default: today)")
    parser.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    directory = args.root / "changelog.d"
    try:
        entries = read_fragments(directory)
        if not args.release:
            print(render(entries) or "No fragments.")
            return 0
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", args.release):
            raise FragmentError(f"Expected a version like 1.2.0, got {args.release!r}")
        day = args.date or _date.today().isoformat()
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day):
            raise FragmentError(f"Expected a date like 2027-01-31, got {day!r}")
        changelog = args.root / "CHANGELOG.md"
        text = release(
            changelog.read_text(encoding="utf-8"), entries, args.release, day
        )
    except FragmentError as exc:
        print(exc, file=sys.stderr)
        return 1
    changelog.write_text(text, encoding="utf-8")
    for items in entries.values():
        for name, _ in items:
            (directory / name).unlink()
    print(f"Wrote {args.release} with {sum(map(len, entries.values()))} fragments")
    return 0


if __name__ == "__main__":
    sys.exit(main())
