"""Render coverage.py JSON and pytest JUnit XML as a Markdown job summary."""

import argparse
from fractions import Fraction
from pathlib import Path
from xml.etree.ElementTree import parse  # nosec B405

from check_coverage import (
    METRICS,
    CoverageReport,
    core_totals,
    coverage_text,
    read_coverage,
)

LOWEST_FILE_COUNT = 5


def read_test_counts(path: Path) -> dict[str, int]:
    """Sum JUnit suite counters for pytest's single run."""
    root = parse(path).getroot()  # nosec B314 - locally generated pytest XML
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    return {
        key: sum(int(suite.get(key, "0")) for suite in suites)
        for key in ("tests", "failures", "errors", "skipped")
    }


def lowest_files(report: CoverageReport, hits: str, count: str) -> list[str]:
    """Rank measured files by ascending coverage and break ties by path."""
    ranked = []
    for path, file in report["files"].items():
        covered, total = file["summary"][hits], file["summary"][count]
        if total > 0:
            ranked.append((Fraction(covered, total), path, covered, total))

    return [
        f"- `{path}` — {coverage_text(covered, total)}"
        for _, path, covered, total in sorted(ranked)[:LOWEST_FILE_COUNT]
    ]


def render_report(report: CoverageReport, counts: dict[str, int]) -> str:
    """Render test results, coverage totals, and the lowest-covered files."""
    tests = counts["tests"]
    failures, errors, skipped = counts["failures"], counts["errors"], counts["skipped"]
    passed = tests - failures - errors - skipped
    status = "FAIL" if failures or errors else "PASS" if tests else "NO TESTS"
    lines = [
        "## Quality report",
        "",
        f"**Tests {status}** · {tests} total · {passed} passed · {failures} failed"
        f" · {errors} errors · {skipped} skipped",
        "",
        "| Scope | Statements | Branches |",
        "| --- | ---: | ---: |",
    ]
    for scope, totals in (
        ("Whole package", report["totals"]),
        ("Core (model, compiler, parser)", core_totals(report)),
    ):
        cells = [
            coverage_text(totals[hits], totals[count]) for _, hits, count in METRICS
        ]
        lines.append(f"| {scope} | {' | '.join(cells)} |")

    for metric, hits, count in METRICS:
        lines.extend(["", f"### Lowest coverage by {metric}", ""])
        lines.extend(lowest_files(report, hits, count) or ["No measured files."])
    return "\n".join(lines)


def main() -> None:
    """Read the two report paths and write the summary to stdout."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("coverage_json", type=Path)
    parser.add_argument("junit_xml", type=Path)
    args = parser.parse_args()
    coverage = read_coverage(args.coverage_json)
    print(render_report(coverage, read_test_counts(args.junit_xml)))


if __name__ == "__main__":
    main()
