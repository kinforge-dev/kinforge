"""Check package and core coverage floors using coverage.py JSON."""

import json
import sys
from pathlib import Path, PurePosixPath
from typing import TypedDict

CORE_DIRECTORIES = {"compiler", "model", "parser"}
METRICS = (
    ("statements", "covered_lines", "num_statements"),
    ("branches", "covered_branches", "num_branches"),
)
PACKAGE_FLOORS = (94, 82)
# Rounded down from 985/1009 statements and 353/382 branches.
CORE_FLOORS = (97, 92)


class FileCoverage(TypedDict):
    """Coverage counts for one file."""

    summary: dict[str, int]


class CoverageReport(TypedDict):
    """Fields used from a coverage.py JSON report."""

    totals: dict[str, int]
    files: dict[str, FileCoverage]


def read_coverage(path: Path) -> CoverageReport:
    """Read a coverage.py JSON report."""
    return json.loads(path.read_text(encoding="utf-8"))


def core_totals(report: CoverageReport) -> dict[str, int]:
    """Sum raw counts for files inside the three core directories."""
    totals = {key: 0 for _, covered, total in METRICS for key in (covered, total)}
    for path, file in report["files"].items():
        parts = PurePosixPath(path.replace("\\", "/")).parts
        if len(parts) >= 3 and parts[0] == "kinforge" and parts[1] in CORE_DIRECTORIES:
            for key in totals:
                totals[key] += file["summary"][key]
    return totals


def coverage_text(covered: int, total: int) -> str:
    """Format coverage counts and their percentage."""
    if total <= 0:
        return "No data"
    return f"{covered}/{total} ({covered / total:.2%})"


def check_coverage(report: CoverageReport) -> list[str]:
    """Print all measurements and return metric names that fail their floor."""
    failed = []
    for scope, totals, floors in (
        ("Package", report["totals"], PACKAGE_FLOORS),
        ("Core", core_totals(report), CORE_FLOORS),
    ):
        for (metric, hits, count), floor in zip(METRICS, floors, strict=True):
            covered, total = totals[hits], totals[count]
            label = f"{scope} {metric}"
            print(f"{label}: {coverage_text(covered, total)}, minimum {floor}%")
            if total <= 0 or covered * 100 < total * floor:
                failed.append(label)
    return failed


if __name__ == "__main__":
    failures = check_coverage(read_coverage(Path(sys.argv[1])))
    if failures:
        sys.exit("Coverage below minimum or unmeasured for " + ", ".join(failures))
