"""Exercise the Gazebo step-summary renderer on sample JUnit files."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from gazebo_summary import summarize

JUNIT = """<?xml version="1.0"?>
<testsuites><testsuite name="pytest" tests="3">
<testcase classname="t" name="test_a">
<properties>
<property name="max_drift_m" value="0.012"/>
<property name="sim_seconds" value="0.2"/>
</properties>
</testcase>
<testcase classname="t" name="test_b"><failure message="boom"/></testcase>
<testcase classname="t" name="test_c"><skipped message="no gz"/></testcase>
</testsuite></testsuites>
"""


class SummaryTests(TestCase):
    """Outcomes, measurements and missing inputs."""

    def setUp(self) -> None:
        """Create a scratch directory."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def test_rows_show_outcome_and_sorted_measurements(self) -> None:
        """A passed, failed and skipped test each get a row."""
        (self.dir / "j.xml").write_text(JUNIT)
        (self.dir / "v.txt").write_text(
            "libsdformat14 14.8.0-1\ngz-sim8-cli 8.16.0-1\n"
        )
        text = summarize(self.dir / "j.xml", self.dir / "v.txt")
        self.assertIn("| libsdformat14 | 14.8.0-1 |", text)
        self.assertIn(
            "| test_a | passed | max_drift_m = 0.012, sim_seconds = 0.2 |", text
        )
        self.assertIn("| test_b | failed | - |", text)
        self.assertIn("| test_c | skipped | - |", text)

    def test_missing_libsdformat_is_stated(self) -> None:
        """A version list without libsdformat says so."""
        (self.dir / "j.xml").write_text(JUNIT)
        (self.dir / "v.txt").write_text("gz-sim8-cli 8.16.0-1\n")
        self.assertIn(
            "| libsdformat | not reported |",
            summarize(self.dir / "j.xml", self.dir / "v.txt"),
        )

    def test_missing_or_broken_results_are_never_a_pass(self) -> None:
        """No file, bad XML and no tests all say no results."""
        self.assertIn("No test results", summarize(self.dir / "nope.xml"))
        (self.dir / "bad.xml").write_text("<testsuites")
        self.assertIn("No test results", summarize(self.dir / "bad.xml"))
        (self.dir / "empty.xml").write_text("<testsuites><testsuite/></testsuites>")
        text = summarize(self.dir / "empty.xml")
        self.assertIn("collected no tests", text)
        self.assertIn("Package versions: not reported.", text)
