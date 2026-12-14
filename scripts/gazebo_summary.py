"""Summarize a Gazebo smoke run for the CI step summary.

Reads the JUnit file that pytest wrote (the smoke tests record startup time,
simulated seconds and drift as test properties) and prints Markdown: the tool
versions, then one row per test with its outcome and measured values.

    python scripts/gazebo_summary.py gazebo-junit.xml --versions versions.txt

``versions.txt`` holds one ``name version`` line per package, for example the
output of ``dpkg-query -W libsdformat14 gz-sim8-cli``. A missing or unparsable
JUnit file is reported as such, never as a pass.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from xml.etree import ElementTree  # nosec B405 - reads the file pytest wrote


def _outcome(case: ElementTree.Element) -> str:
    for tag, label in (
        ("failure", "failed"),
        ("error", "error"),
        ("skipped", "skipped"),
    ):
        if case.find(tag) is not None:
            return label
    return "passed"


def summarize(junit: Path, versions: Path | None = None) -> str:
    """Markdown for the step summary."""
    lines = ["### Gazebo smoke", ""]
    if versions is not None and versions.is_file():
        rows = [
            line.split(None, 1)
            for line in versions.read_text().splitlines()
            if line.strip()
        ]
        lines += ["| Package | Version |", "| --- | --- |"]
        lines += [
            f"| {row[0]} | {row[1] if len(row) > 1 else '(none)'} |" for row in rows
        ]
        if not any("sdformat" in row[0] for row in rows):
            lines.append("| libsdformat | not reported |")
        lines.append("")
    else:
        lines += ["Package versions: not reported.", ""]
    try:
        cases = ElementTree.parse(junit).getroot().iter("testcase")  # nosec B314
        cases = list(cases)
    except (OSError, ElementTree.ParseError) as exc:
        return "\n".join([*lines, f"No test results: {exc}", ""])
    if not cases:
        return "\n".join([*lines, "No test results: the run collected no tests.", ""])
    lines += ["| Test | Outcome | Measured |", "| --- | --- | --- |"]
    for case in cases:
        props = {p.get("name", ""): p.get("value", "") for p in case.iter("property")}
        measured = ", ".join(f"{k} = {v}" for k, v in sorted(props.items())) or "-"
        lines.append(f"| {case.get('name')} | {_outcome(case)} | {measured} |")
    return "\n".join([*lines, ""])


def main(argv: list[str] | None = None) -> int:
    """Print the summary; exit 0 so a missing file never hides the test result."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("junit", type=Path)
    parser.add_argument("--versions", type=Path)
    args = parser.parse_args(argv)
    print(summarize(args.junit, args.versions))
    return 0


if __name__ == "__main__":
    sys.exit(main())
