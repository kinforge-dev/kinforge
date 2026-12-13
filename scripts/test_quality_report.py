"""Exercise the coverage gate and quality summary with synthetic reports."""

import json
import subprocess  # nosec B404
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from check_coverage import CoverageReport

SCRIPTS = Path(__file__).resolve().parent


def counts(
    statements: int, statement_total: int, branches: int, branch_total: int
) -> dict[str, int]:
    """Build the coverage.py summary fields used by the scripts."""
    return {
        "covered_lines": statements,
        "num_statements": statement_total,
        "covered_branches": branches,
        "num_branches": branch_total,
    }


def fixture() -> CoverageReport:
    """Build a report exactly at each floor."""
    return {
        "totals": counts(188, 200, 164, 200),
        "files": {
            "kinforge/model/body.py": {"summary": counts(10, 10, 5, 5)},
            "kinforge/compiler/build.py": {"summary": counts(8, 10, 11, 15)},
            "kinforge\\parser\\loader.py": {"summary": counts(79, 80, 76, 80)},
            "kinforge/exporters/sdf.py": {"summary": counts(91, 100, 72, 100)},
            "kinforge/model_extra.py": {"summary": counts(0, 0, 0, 0)},
        },
    }


class QualityScriptTests(unittest.TestCase):
    """Run both entry points with temporary artifacts."""

    def run_script(
        self, script: str, report: CoverageReport, junit: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        with TemporaryDirectory() as temp:
            coverage_path = Path(temp) / "coverage.json"
            coverage_path.write_text(json.dumps(report), encoding="utf-8")
            args = [sys.executable, str(SCRIPTS / script), str(coverage_path)]
            if junit is not None:
                junit_path = Path(temp) / "tests.xml"
                junit_path.write_text(junit, encoding="utf-8")
                args.append(str(junit_path))
            return subprocess.run(
                args, capture_output=True, text=True, check=False
            )  # nosec B603

    def test_floors_at_equality(self) -> None:
        result = self.run_script("check_coverage.py", fixture())
        self.assertEqual(result.returncode, 0, result.stderr)
        for measurement in (
            "Package statements: 188/200 (94.00%), minimum 94%",
            "Package branches: 164/200 (82.00%), minimum 82%",
            "Core statements: 97/100 (97.00%), minimum 97%",
            "Core branches: 92/100 (92.00%), minimum 92%",
        ):
            self.assertIn(measurement, result.stdout)

    def test_each_floor_fails_independently(self) -> None:
        for scope, metric, key in (
            ("Package", "statements", "covered_lines"),
            ("Package", "branches", "covered_branches"),
            ("Core", "statements", "covered_lines"),
            ("Core", "branches", "covered_branches"),
        ):
            with self.subTest(scope=scope, metric=metric):
                report = fixture()
                target = report["totals"]
                if scope == "Core":
                    target = report["files"]["kinforge/model/body.py"]["summary"]
                target[key] -= 1
                result = self.run_script("check_coverage.py", report)
                self.assertEqual(result.returncode, 1)
                self.assertTrue(
                    result.stderr.rstrip().endswith(f"for {scope} {metric}")
                )
                self.assertIn("Core branches", result.stdout)

    def test_missing_core_measurements_fail(self) -> None:
        report = fixture()
        report["files"] = {}
        result = self.run_script("check_coverage.py", report)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Core statements, Core branches", result.stderr)
        self.assertIn("Core branches: No data", result.stdout)

    def test_summary_counts_and_ranks_files_by_metric(self) -> None:
        xml = '<testsuite tests="4" failures="0" errors="0" skipped="1"/>'
        result = self.run_script("quality_report.py", fixture(), xml)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("**Tests PASS** · 4 total · 3 passed", result.stdout)
        self.assertIn("1 skipped", result.stdout)
        self.assertIn(
            "| Whole package | 188/200 (94.00%) | 164/200 (82.00%) |", result.stdout
        )
        self.assertIn(
            "| Core (model, compiler, parser) | 97/100 (97.00%) | 92/100 (92.00%) |",
            result.stdout,
        )
        statements, branches = result.stdout.split("### Lowest coverage by branches")
        self.assertLess(statements.index("build.py"), statements.index("sdf.py"))
        self.assertLess(branches.index("sdf.py"), branches.index("build.py"))
        self.assertNotIn("model_extra.py", result.stdout)

    def test_failures_and_errors_are_reported_even_with_high_coverage(self) -> None:
        report = fixture()
        report["totals"] = counts(200, 200, 200, 200)
        xml = (
            "<testsuites>"
            '<testsuite tests="2" failures="1"/>'
            '<testsuite tests="3" errors="1" skipped="1"/>'
            "</testsuites>"
        )
        result = self.run_script("quality_report.py", report, xml)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "**Tests FAIL** · 5 total · 2 passed · 1 failed" " · 1 errors · 1 skipped",
            result.stdout,
        )
        self.assertIn("200/200 (100.00%)", result.stdout)
