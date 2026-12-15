"""Exercise the release report with synthetic CI artifacts."""

import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

import release_report as rr
from check_coverage import CORE_FLOORS, PACKAGE_FLOORS

PYTHONS = ("3.10", "3.12")


def counts(statements: tuple[int, int], branches: tuple[int, int]) -> dict[str, int]:
    """The coverage.py summary fields used by the scripts."""
    return {
        "covered_lines": statements[0],
        "num_statements": statements[1],
        "covered_branches": branches[0],
        "num_branches": branches[1],
    }


def coverage(core=(100, 100, 100, 100), rest=(100, 100, 100, 100)) -> dict:
    """A report with one core file and one other file: (covered, total) for each metric."""
    core_file = counts((core[0], core[1]), (core[2], core[3]))
    rest_file = counts((rest[0], rest[1]), (rest[2], rest[3]))
    total = {key: core_file[key] + rest_file[key] for key in core_file}
    return {
        "totals": total,
        "files": {
            "kinforge/model/body.py": {"summary": core_file},
            "kinforge/exporters/sdf.py": {"summary": rest_file},
        },
    }


def junit(tests: int = 10, failures: int = 0, errors: int = 0, skipped: int = 0) -> str:
    """A JUnit file with one suite and the given counters."""
    return (
        '<testsuites><testsuite name="pytest" '
        + " ".join(
            f"{key}={str(value)!r}".replace("'", '"')
            for key, value in {
                "tests": tests,
                "failures": failures,
                "errors": errors,
                "skipped": skipped,
            }.items()
        )
        + "/></testsuites>"
    )


class ReportTests(unittest.TestCase):
    """Verdicts, missing rows and the floors at their boundaries."""

    def setUp(self) -> None:
        """Create an artifacts folder."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.artifacts = self.dir / "artifacts"
        self.artifacts.mkdir()

    def add(
        self, python: str, report: dict | None = None, xml: str | None = None
    ) -> None:
        """Write one matrix entry; ``None`` leaves that file out."""
        folder = self.artifacts / f"reports-{python}"
        folder.mkdir(exist_ok=True)
        if report is not None:
            (folder / "coverage.json").write_text(json.dumps(report))
        if xml is not None:
            (folder / "tests.xml").write_text(xml)

    def typing(
        self, text: str | None = "Success: no issues found in 63 source files\n"
    ) -> None:
        """Write (or remove, with None) the enforced strict-typing output."""
        quality = self.artifacts / "quality-reports"
        quality.mkdir(exist_ok=True)
        path = quality / "mypy-core.txt"
        if text is None:
            path.unlink(missing_ok=True)
        else:
            path.write_text(text)

    def all_good(self) -> None:
        """Every matrix entry measured, above every floor, and the enforced typing clean."""
        for python in PYTHONS:
            self.add(python, coverage(), junit())
        self.typing()

    def build(self, **kwargs) -> dict:
        """Build the report for the two-version matrix."""
        return rr.build(
            self.artifacts, PYTHONS, kwargs.get("require_conformance", False)
        )

    def row(self, report: dict, scope: str, metric: str) -> dict:
        """One coverage row."""
        return next(
            r
            for r in report["coverage"]
            if r["scope"] == scope and r["metric"] == metric
        )

    def test_everything_measured_and_above_the_floors_passes(self) -> None:
        """No failure and nothing missing among the required rows."""
        self.all_good()
        report = self.build()
        self.assertEqual(
            (report["verdict"], report["failing"], report["missing"]), ("PASS", [], [])
        )

    def at(self, scope: str, metric: str, covered: int) -> dict:
        """A report in which one scope has ``covered`` of 100 on one metric and 100 on the rest."""
        position = 0 if metric == "statements" else 2
        values = [100, 100, 100, 100]
        values[position] = covered
        if scope == "Core":
            return coverage(core=values)
        # the whole package is one file here, so the core scope has no data
        return {
            "totals": counts((values[0], values[1]), (values[2], values[3])),
            "files": {},
        }

    def test_each_floor_at_equality_just_below_and_just_above(self) -> None:
        """Floors are inclusive: the floor itself passes, one under fails, one over passes."""
        floors = {
            ("Whole package", "statements"): PACKAGE_FLOORS[0],
            ("Whole package", "branches"): PACKAGE_FLOORS[1],
            ("Core", "statements"): CORE_FLOORS[0],
            ("Core", "branches"): CORE_FLOORS[1],
        }
        for (scope, metric), floor in floors.items():
            for offset, expected in ((0, "PASS"), (-1, "FAIL"), (1, "PASS")):
                with self.subTest(scope=scope, metric=metric, offset=offset):
                    for python in PYTHONS:
                        self.add(
                            python, self.at(scope, metric, floor + offset), junit()
                        )
                    row = self.row(self.build(), scope, metric)
                    self.assertEqual(
                        (row["lowest"], row["status"]), (floor + offset, expected)
                    )

    def test_the_whole_package_floor_at_its_boundary(self) -> None:
        """94% of 100 statements passes at 94 and fails at 93."""
        for covered, expected in ((94, "PASS"), (93, "FAIL"), (95, "PASS")):
            for python in PYTHONS:
                self.add(
                    python,
                    {"totals": counts((covered, 100), (100, 100)), "files": {}},
                    junit(),
                )
            row = self.row(self.build(), "Whole package", "statements")
            self.assertEqual(row["status"], expected, covered)

    def test_the_lowest_entry_of_the_matrix_decides(self) -> None:
        """One interpreter below the floor fails the row, and names that interpreter."""
        self.add("3.10", coverage(core=(100, 100, 100, 100)), junit())
        self.add(
            "3.12", coverage(core=(96, 100, 100, 100)), junit()
        )  # core statements 96 < 97
        report = self.build()
        row = self.row(report, "Core", "statements")
        self.assertEqual(
            (row["status"], row["lowest_python"], row["lowest"]), ("FAIL", "3.12", 96.0)
        )
        self.assertEqual(report["verdict"], "FAIL")
        self.assertIn(
            "Core statements coverage below the floor of 97%", report["failing"]
        )

    def test_high_coverage_with_a_failed_test_stays_red(self) -> None:
        """The acceptance case: 100% coverage and a failing oracle is FAIL."""
        self.add("3.10", coverage(), junit())
        self.add("3.12", coverage(), junit(tests=10, failures=1))
        report = self.build()
        self.assertEqual(report["verdict"], "FAIL")
        self.assertEqual(report["failing"], ["tests on Python 3.12"])
        self.assertEqual(self.row(report, "Core", "statements")["status"], "PASS")

    def test_an_error_or_an_empty_run_is_a_failure_too(self) -> None:
        """Collection errors and zero tests are not a pass."""
        self.add("3.10", coverage(), junit(errors=1))
        self.add("3.12", coverage(), junit(tests=0))
        report = self.build()
        self.assertEqual(report["verdict"], "FAIL")
        self.assertEqual({t["status"] for t in report["tests"].values()}, {"FAIL"})

    def test_a_missing_artifact_is_missing_and_the_verdict_is_incomplete(self) -> None:
        """No tests.xml or no coverage.json for a Python in the matrix never counts as a pass."""
        self.add("3.10", coverage(), junit())
        self.add("3.12", None, None)  # an empty folder: the job did not upload
        report = self.build()
        self.assertEqual(report["verdict"], "INCOMPLETE")
        self.assertEqual(report["tests"]["3.12"], {"status": "missing"})
        self.assertIn("tests.xml of Python 3.12", report["missing"])
        self.assertIn("coverage.json of Python 3.12", report["missing"])
        self.assertEqual(
            self.row(report, "Core", "statements")["lowest_python"], "3.10"
        )

    def test_a_missing_matrix_entry_without_any_folder_is_missing(self) -> None:
        """The folder itself may be absent."""
        self.add("3.10", coverage(), junit())
        report = self.build()
        self.assertEqual(
            (report["verdict"], report["tests"]["3.12"]["status"]),
            ("INCOMPLETE", "missing"),
        )

    def test_nothing_at_all_is_incomplete_with_every_row_missing(self) -> None:
        """No artifacts: no invented numbers."""
        report = self.build()
        self.assertEqual(report["verdict"], "INCOMPLETE")
        self.assertTrue(all(r["status"] == "missing" for r in report["coverage"]))
        self.assertTrue(all(r["target_met"] is None for r in report["coverage"]))

    def test_a_failure_outranks_a_missing_artifact(self) -> None:
        """FAIL is reported even when something else is missing."""
        self.add("3.10", coverage(), junit(failures=2))
        report = self.build()
        self.assertEqual(report["verdict"], "FAIL")
        self.assertTrue(report["missing"])

    def test_targets_are_reported_separately_from_floors(self) -> None:
        """Above the floor and below the proposed target is PASS and not 'target met'."""
        for python in PYTHONS:
            self.add(
                python, coverage(core=(96, 100, 91, 100)), junit()
            )  # floors 97/92 would fail
        # 96 statements is below the 97 floor; use values above the floors, below the 95 target
        for python in PYTHONS:
            self.add(
                python, coverage(core=(100, 100, 94, 100)), junit()
            )  # branches: floor 92, target 95
        row = self.row(self.build(), "Core", "branches")
        self.assertEqual(
            (row["floor"], row["target"], row["status"], row["target_met"]),
            (92, 95, "PASS", False),
        )

    def test_mypy_results_are_read_and_the_enforced_set_decides(self) -> None:
        """Success, a count of errors, a missing file and a file without a summary line."""
        quality = self.artifacts / "quality-reports"
        quality.mkdir()
        (quality / "mypy-core.txt").write_text(
            "Success: no issues found in 63 source files\n"
        )
        (quality / "mypy-whole.txt").write_text(
            "a.py:1: error: x\nFound 39 errors in 4 files (checked 82 source files)\n"
        )
        self.all_good()
        report = self.build()
        self.assertEqual(
            report["evidence"]["mypy_core_strict"],
            {"status": "PASS", "errors": 0, "files": 63},
        )
        self.assertEqual(
            report["evidence"]["mypy_whole_strict_advisory"],
            {"status": "FAIL", "errors": 39, "files": 82},
        )
        self.assertEqual(report["verdict"], "PASS")  # the advisory run never decides
        (quality / "mypy-core.txt").write_text(
            "Found 2 errors in 1 file (checked 63 source files)\n"
        )
        self.assertEqual(self.build()["verdict"], "FAIL")
        (quality / "mypy-core.txt").write_text("Traceback: crashed\n")
        self.assertEqual(
            self.build()["evidence"]["mypy_core_strict"]["status"], "missing"
        )
        (quality / "mypy-core.txt").unlink()
        self.assertEqual(
            self.build()["evidence"]["mypy_core_strict"], {"status": "missing"}
        )

    def test_metrics_are_recorded_and_missing_when_absent(self) -> None:
        """radon's average and the line total are read from metrics.txt."""
        quality = self.artifacts / "quality-reports"
        quality.mkdir()
        (quality / "metrics.txt").write_text(
            "1 blocks\nAverage complexity: A (2.31)\n  100 a.py\n  12345 total\n"
        )
        self.all_good()
        metrics = self.build()["evidence"]["metrics"]
        self.assertEqual(
            metrics,
            {"status": "recorded", "complexity": "A (2.31)", "python_lines": 12345},
        )
        (quality / "metrics.txt").write_text("nothing useful\n")
        self.assertEqual(self.build()["evidence"]["metrics"]["status"], "missing")

    def test_conformance_missing_passed_failed_and_required(self) -> None:
        """An absent simulator is missing evidence; a failed case is red; --require makes it incomplete."""
        self.all_good()
        report = self.build()
        self.assertEqual(
            (report["evidence"]["conformance"]["status"], report["verdict"]),
            ("missing", "PASS"),
        )
        self.assertEqual(self.build(require_conformance=True)["verdict"], "INCOMPLETE")
        for target, status in (("sdf", "passed"), ("urdf", "passed")):
            folder = self.artifacts / f"conformance-{target}"
            folder.mkdir()
            (folder / f"conformance-{target}.json").write_text(
                json.dumps({"cases": {"a": {"status": status}}})
            )
        report = self.build()
        self.assertEqual(
            report["evidence"]["conformance"],
            {"status": "PASS", "targets": 2, "cases": {"passed": 2}},
        )
        (self.artifacts / "conformance-sdf" / "conformance-sdf.json").write_text(
            json.dumps({"cases": {"a": {"status": "failed"}}})
        )
        report = self.build()
        self.assertEqual(
            (report["evidence"]["conformance"]["status"], report["verdict"]),
            ("FAIL", "FAIL"),
        )
        (self.artifacts / "conformance-sdf" / "conformance-sdf.json").write_text(
            "{not json"
        )
        self.assertEqual(self.build()["evidence"]["conformance"]["status"], "FAIL")

    def test_benchmarks_are_missing_until_a_result_file_exists(self) -> None:
        """No invented numbers and no invented improvement."""
        self.all_good()
        self.assertEqual(self.build()["evidence"]["benchmarks"]["status"], "missing")

    def test_main_writes_both_files_and_returns_the_verdict_as_the_status(self) -> None:
        """Markdown and JSON are written; PASS exits 0, anything else exits 1."""
        self.all_good()
        out = self.dir / "out"
        args = [
            str(self.artifacts),
            "--out-dir",
            str(out),
            "--python",
            ",".join(PYTHONS),
        ]
        with redirect_stdout(io.StringIO()) as text:
            self.assertEqual(rr.main(args), 0)
        self.assertIn("**Verdict: PASS**", text.getvalue())
        self.assertIn(
            "| Whole package | statements |", (out / "release-report.md").read_text()
        )
        data = json.loads((out / "release-report.json").read_text())
        self.assertEqual(data["verdict"], "PASS")
        self.add("3.12", coverage(), junit(failures=1))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(rr.main(args), 1)

    def test_the_markdown_says_missing_and_keeps_floor_and_target_apart(self) -> None:
        """The columns and the missing note are in the rendered report."""
        self.add("3.10", coverage(), junit())
        text = rr.render(self.build())
        self.assertIn("| 3.12 | missing | - | - | - | - |", text)
        self.assertIn("Floor (enforced) | Target (proposed)", text)
        self.assertIn("is not a pass and is never filled in from another run", text)
        self.assertIn("| Benchmarks | missing |", text)

    def test_a_missing_enforced_typing_result_makes_the_verdict_incomplete(
        self,
    ) -> None:
        """No quality-reports artifact at all is not a pass; a failure still outranks it."""
        for python in PYTHONS:
            self.add(python, coverage(), junit())  # tests and coverage are fine
        report = self.build()
        self.assertEqual(report["verdict"], "INCOMPLETE")
        self.assertIn(
            "strict typing of the enforced set (quality-reports/mypy-core.txt)",
            report["missing"],
        )
        self.typing("Success: no issues found in 63 source files\n")
        self.assertEqual(self.build()["verdict"], "PASS")
        self.typing(None)
        self.add("3.12", coverage(), junit(failures=1))
        failing = self.build()
        self.assertEqual(
            failing["verdict"], "FAIL"
        )  # a failed test outranks the missing evidence
        self.assertTrue(failing["missing"])

    def test_the_metrics_line_total_sums_every_wc_total(self) -> None:
        """xargs may split the file list and wc then prints several totals."""
        self.all_good()
        quality = self.artifacts / "quality-reports"
        (quality / "metrics.txt").write_text("  100 total\n  50 total\n")
        self.assertEqual(self.build()["evidence"]["metrics"]["python_lines"], 150)


class MatrixTests(unittest.TestCase):
    """The expected Python versions come from the test job of ci.yml."""

    def setUp(self) -> None:
        """Create a scratch folder."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def test_the_matrix_is_read_from_the_test_job_only(self) -> None:
        """Another job's python list is not the matrix."""
        workflow = self.dir / "ci.yml"
        workflow.write_text(
            "jobs:\n  test:\n    strategy:\n      matrix:\n"
            '        python: ["3.11", "3.13"]\n  package:\n    strategy:\n      matrix:\n'
            '        python: ["3.10", "3.15"]\n'
        )
        self.assertEqual(rr.matrix_pythons(workflow), ("3.11", "3.13"))

    def test_the_repository_matrix_is_found(self) -> None:
        """ci.yml of this checkout has one, and it holds more than one version."""
        found = rr.matrix_pythons()
        self.assertGreater(len(found), 1)
        self.assertTrue(all(v.count(".") == 1 for v in found))

    def test_a_missing_or_unreadable_workflow_falls_back_to_the_folders(self) -> None:
        """No workflow: no expectation, so the versions found are the ones reported."""
        self.assertEqual(rr.matrix_pythons(self.dir / "absent.yml"), ())
        (self.dir / "ci.yml").write_text("jobs: {}\n")
        self.assertEqual(rr.matrix_pythons(self.dir / "ci.yml"), ())
        for name in ("reports-3.9", "reports-3.12", "reports-3.10", "quality-reports"):
            (self.dir / name).mkdir()
        self.assertEqual(rr.discovered_pythons(self.dir), ("3.9", "3.10", "3.12"))
