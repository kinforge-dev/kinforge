"""Require a changelog fragment for a pull request that changes the package.

Reads the changes of a pull request from git (``git diff --name-status
BASE...HEAD``) and fails when a file under ``kinforge/`` changed but no
well-named fragment was added to ``changelog.d/``, ``CHANGELOG.md`` was not
edited directly (still accepted for pull requests opened before fragments) and
the pull request does not carry the ``no changelog`` label. Every added fragment is also checked for its
name, so a typo fails the pull request instead of the release.

    python scripts/check_changelog_fragment.py BASE_REF [--labels-json '["no changelog"]']
"""

from __future__ import annotations

import argparse
import json
import subprocess  # nosec B404
import sys

from collect_changelog import fragment_problem

SKIP_LABEL = "no changelog"


def problems(changes: list[tuple[str, str]], labels: list[str]) -> list[str]:
    """What is wrong with a change set, as lines for the author."""
    added = [
        path.rsplit("/", 1)[-1]
        for status, path in changes
        if status[0] in "AR"
        and path.startswith("changelog.d/")
        and path.count("/") == 1
        and path.lower() != "changelog.d/readme.md"
    ]
    found = [p for p in map(fragment_problem, added) if p]
    if found:
        return found
    touches_package = any(path.startswith("kinforge/") for _, path in changes)
    edited_directly = any(path == "CHANGELOG.md" for _, path in changes)
    if (
        touches_package
        and not added
        and not edited_directly
        and SKIP_LABEL not in labels
    ):
        return [
            "This pull request changes kinforge/ but adds no changelog fragment. "
            "Add changelog.d/<number>.<added|changed|fixed|removed|security>.md "
            "(see CONTRIBUTING.md), or have a maintainer add the "
            f"{SKIP_LABEL!r} label."
        ]
    return []


def _changes(base: str) -> list[tuple[str, str]]:
    out = subprocess.run(  # nosec B603 B607
        ["git", "diff", "--name-status", "--no-renames", f"{base}...HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [
        (status, path)
        for status, _, path in (line.partition("\t") for line in out.splitlines())
    ]


def main(argv: list[str] | None = None) -> int:
    """Check the current checkout against ``BASE``."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("base", help="the base ref, for example origin/master")
    parser.add_argument("--labels-json", default="[]", help="the pull request labels")
    args = parser.parse_args(argv)
    found = problems(_changes(args.base), json.loads(args.labels_json))
    for line in found:
        print(line)
    return int(bool(found))


if __name__ == "__main__":
    sys.exit(main())
